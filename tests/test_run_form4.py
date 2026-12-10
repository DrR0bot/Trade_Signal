"""Polling, deduplication, alert delivery and EDGAR hours, with a fake EDGAR client."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from trade_signal.alerts import ntfy
from trade_signal.brokers.alpaca import AlpacaError
from trade_signal.collectors.sec_form4 import FeedEntry, SecBlocked, parse_form4
from trade_signal.run_form4 import edgar_open, poll_once
from trade_signal.storage import db

PURCHASE_XML = (Path(__file__).parent / "fixtures" / "form4_purchase.xml").read_text(
    encoding="utf-8"
)
PURCHASE = parse_form4(PURCHASE_XML)
SALE = parse_form4(PURCHASE_XML.replace("<transactionCode>P<", "<transactionCode>S<"))


def entry(number: int, form: str = "4") -> FeedEntry:
    accession = f"0000000001-26-{number:06d}"
    return FeedEntry(
        accession=accession,
        form=form,
        accepted_at=f"2026-12-09T13:{number:02d}:00-05:00",
        index_url=f"https://www.sec.gov/Archives/edgar/data/1/x/{accession}-index.htm",
    )


class FakeClient:
    def __init__(self, pages, filings):
        self.pages = pages
        self.filings = filings
        self.fetched = []

    def feed_page(self, start=0):
        index = start // 100
        return self.pages[index] if index < len(self.pages) else []

    def form4(self, feed_entry):
        self.fetched.append(feed_entry.accession)
        result = self.filings[feed_entry.accession]
        if isinstance(result, Exception):
            raise result
        return result


class Outbox:
    """Collects delivered alerts as (text, url)."""

    def __init__(self):
        self.sent = []

    def __call__(self, text, url):
        self.sent.append((text, url))


def ignore(_text, _url):
    return None


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


def test_alerts_once_and_never_repeats(conn, tmp_path):
    buy, sale, amended = entry(3), entry(2), entry(1, form="4/A")
    client = FakeClient(
        [[buy, sale, amended]], {buy.accession: PURCHASE, sale.accession: SALE}
    )
    outbox = Outbox()
    alerts_path = tmp_path / "alerts.txt"

    stats = poll_once(client, conn, outbox, alerts_path=alerts_path)
    assert stats == {"alert": 1, "no_purchase": 1, "skipped_form": 1, "alert_sent": 1}
    ((text, url),) = outbox.sent
    assert text.startswith("INSIDER BUY: MEXICO FUND INC (MXF)\n")
    assert url == buy.index_url
    assert amended.accession not in client.fetched  # amendments are not downloaded

    stats = poll_once(client, conn, outbox, alerts_path=alerts_path)
    assert stats == {} and len(outbox.sent) == 1
    assert len(client.fetched) == 2  # nothing fetched again
    assert alerts_path.read_text(encoding="utf-8") == text + "\n\n"  # recorded once


def test_full_filing_is_kept_for_every_purchase_but_not_for_other_filings(conn):
    sale, small_buy, buy = entry(1), entry(2), entry(3)
    filings = {sale.accession: SALE, small_buy.accession: PURCHASE, buy.accession: PURCHASE}
    # The same $389K purchase is "small" under a $400K threshold and an alert under $250K.
    poll_once(FakeClient([[small_buy, sale]], filings), conn, ignore, min_usd=400_000)
    poll_once(FakeClient([[buy, small_buy, sale]], filings), conn, ignore)

    stored = dict(conn.execute("SELECT status, ownership_xml FROM filings"))
    assert stored["no_purchase"] is None
    for status in ("alert", "below_threshold"):
        assert parse_form4(stored[status]).ticker == "MXF"


def test_older_database_gets_the_new_column(tmp_path):
    path = tmp_path / "old.sqlite"
    import sqlite3

    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE filings (accession TEXT PRIMARY KEY, form TEXT NOT NULL,"
        " accepted_at TEXT, index_url TEXT, issuer_name TEXT, ticker TEXT,"
        " status TEXT NOT NULL, purchase_value REAL, alert_text TEXT, alerted_at TEXT,"
        " first_seen_at TEXT NOT NULL)"
    )
    old.execute(
        "INSERT INTO filings (accession, form, status, first_seen_at)"
        " VALUES ('a-1', '4', 'no_purchase', '2026-12-09')"
    )
    old.commit()
    old.close()

    upgraded = db.connect(path)
    db.record(
        upgraded,
        accession="a-2",
        form="4",
        accepted_at="",
        index_url="",
        status="alert",
        ownership_xml="<ownershipDocument/>",
    )
    rows = dict(upgraded.execute("SELECT accession, ownership_xml FROM filings"))
    upgraded.close()
    assert rows == {"a-1": None, "a-2": "<ownershipDocument/>"}


def test_failed_delivery_is_retried_but_recorded_in_the_file_once(conn, tmp_path):
    buy = entry(1)
    client = FakeClient([[buy]], {buy.accession: PURCHASE})
    alerts_path = tmp_path / "alerts.txt"

    def broken(_text, _url):
        raise ntfy.NtfyError("ntfy returned HTTP 500")

    assert poll_once(client, conn, broken, alerts_path=alerts_path)["alert_failed"] == 1
    outbox = Outbox()
    assert poll_once(client, conn, outbox, alerts_path=alerts_path) == {"alert_sent": 1}
    assert len(outbox.sent) == 1
    assert alerts_path.read_text(encoding="utf-8").count("INSIDER BUY") == 1


def test_fetch_error_is_retried_but_parse_error_is_not(conn):
    flaky, broken = entry(2), entry(1)
    client = FakeClient(
        [[flaky, broken]],
        {
            flaky.accession: requests.ConnectionError("network down"),
            broken.accession: ValueError("no ownershipDocument found"),
        },
    )
    assert poll_once(client, conn, ignore) == {"fetch_error": 1, "unparsed": 1}

    client.filings[flaky.accession] = SALE
    assert poll_once(client, conn, ignore) == {"no_purchase": 1}
    assert client.fetched.count(broken.accession) == 1


def test_failed_download_is_retried_after_the_filing_has_left_the_feed(conn, tmp_path):
    old, lost, new = entry(1), entry(2), entry(3)
    filings = {
        old.accession: SALE,
        lost.accession: requests.ConnectionError("gateway time-out"),
        new.accession: SALE,
    }
    poll_once(FakeClient([[old]], filings), conn, ignore)
    client = FakeClient([[lost, old]], filings)
    assert poll_once(client, conn, ignore) == {"fetch_error": 1}
    assert client.fetched == [lost.accession]  # not tried twice in the same poll

    # The feed has moved on and no longer lists the failed filing. It was a purchase.
    filings[lost.accession] = PURCHASE
    outbox = Outbox()
    alerts_path = tmp_path / "alerts.txt"
    client = FakeClient([[new, old]], filings)
    assert poll_once(client, conn, outbox, alerts_path=alerts_path) == {
        "no_purchase": 1, "alert": 1, "alert_sent": 1,
    }
    assert outbox.sent[0][1] == lost.index_url
    status, xml = conn.execute(
        "SELECT status, ownership_xml FROM filings WHERE accession = ?", (lost.accession,)
    ).fetchone()
    assert status == "alert" and parse_form4(xml).ticker == "MXF"

    assert poll_once(client, conn, outbox) == {}  # read once, alerted once
    assert len(outbox.sent) == 1


def test_failed_download_is_given_up_after_a_day(conn):
    old, lost = entry(1), entry(2)
    filings = {old.accession: SALE, lost.accession: requests.ConnectionError("gateway time-out")}
    poll_once(FakeClient([[old]], filings), conn, ignore)
    poll_once(FakeClient([[lost, old]], filings), conn, ignore)

    client = FakeClient([[old]], filings)
    soon = datetime.now(timezone.utc) + timedelta(hours=23)
    assert poll_once(client, conn, ignore, now=soon) == {"fetch_error": 1}
    later = datetime.now(timezone.utc) + timedelta(hours=25)
    assert poll_once(client, conn, ignore, now=later) == {}
    assert client.fetched == [lost.accession]


def test_a_stored_filing_is_never_overwritten_unless_its_download_had_failed(conn):
    base = dict(accession="a-1", form="4", accepted_at="", index_url="")
    db.record(conn, status="alert", alert_text="first", **base)
    db.record(conn, status="no_purchase", **base)
    assert conn.execute("SELECT status, alert_text FROM filings").fetchall() == [("alert", "first")]


def test_the_same_purchase_filed_by_a_related_filer_alerts_once(conn):
    """A fund and its manager each file a Form 4 with identical purchase lines."""
    fund, manager, colleague = entry(1), entry(2), entry(3)
    by_manager = parse_form4(PURCHASE_XML.replace("Saba Capital Management, L.P.", "Weinstein Boaz"))
    # Another insider who bought the same number of shares owns a different total afterwards.
    by_colleague = parse_form4(
        PURCHASE_XML.replace("Saba Capital Management, L.P.", "Someone Else").replace("2367934", "5000")
    )
    assert by_manager.owners != PURCHASE.owners
    filings = {fund.accession: PURCHASE, manager.accession: by_manager, colleague.accession: by_colleague}
    outbox = Outbox()

    client = FakeClient([[fund, manager, colleague]], filings)  # handled in this order
    stats = poll_once(client, conn, outbox)

    assert stats == {"alert": 2, "duplicate": 1, "alert_sent": 2}
    stored = dict(conn.execute("SELECT accession, status FROM filings"))
    assert stored[manager.accession] == "duplicate" and stored[colleague.accession] == "alert"
    kept = conn.execute("SELECT ownership_xml FROM filings WHERE status = 'duplicate'").fetchone()[0]
    assert "Weinstein Boaz" in kept  # still stored as research data


def test_reads_older_pages_until_it_reaches_known_filings(conn):
    old, straddler, mid, new = entry(1), entry(2), entry(3), entry(4)
    filings = {e.accession: SALE for e in (old, straddler, mid, new)}
    poll_once(FakeClient([[old]], filings), conn, ignore)

    # The same filing can appear on two pages; that must not stop paging early.
    client = FakeClient([[new, straddler], [straddler, mid], [old]], filings)
    assert poll_once(client, conn, ignore) == {"no_purchase": 3}
    assert client.fetched == [new.accession, straddler.accession, mid.accession]


def test_first_run_reads_only_the_latest_page(conn):
    first, second = entry(2), entry(1)
    client = FakeClient(
        [[first], [second]], {first.accession: SALE, second.accession: SALE}
    )
    poll_once(client, conn, ignore)
    assert client.fetched == [first.accession]


def test_blocked_by_edgar_stops_the_poll(conn):
    a, b = entry(2), entry(1)
    client = FakeClient([[a, b]], {a.accession: SecBlocked("HTTP 403"), b.accession: SALE})
    with pytest.raises(SecBlocked):
        poll_once(client, conn, ignore)
    assert client.fetched == [a.accession]


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeNtfy:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.posts = []

    def post(self, url, json, timeout):
        self.posts.append((url, json))
        return FakeResponse(self.status_code)


def test_ntfy_send_uses_first_line_as_title_and_link_as_tap_action():
    http = FakeNtfy()
    ntfy.send("https://ntfy.sh", "my-topic", "Headline\nLine 2\nLine 3", "https://x.test/f", http)
    assert http.posts == [
        (
            "https://ntfy.sh/",
            {
                "topic": "my-topic",
                "title": "Headline",
                "message": "Line 2\nLine 3",
                "click": "https://x.test/f",
            },
        )
    ]


def test_ntfy_errors_never_contain_the_topic():
    with pytest.raises(ntfy.NtfyError, match="HTTP 429") as error:
        ntfy.send("https://ntfy.sh", "SECRET-TOPIC", "Headline\nBody", session=FakeNtfy(429))
    assert "SECRET-TOPIC" not in str(error.value)

    class Refusing:
        def post(self, url, json, timeout):
            raise requests.ConnectionError(f"failed sending {json}")

    with pytest.raises(ntfy.NtfyError) as error:
        ntfy.send("https://ntfy.sh", "SECRET-TOPIC", "Headline\nBody", session=Refusing())
    assert "SECRET-TOPIC" not in str(error.value)


@pytest.mark.parametrize(
    "when, expected",
    [
        ("2026-12-09T05:59", False),  # Wednesday, before opening
        ("2026-12-09T06:00", True),
        ("2026-12-09T21:59", True),
        ("2026-12-09T22:00", False),
        ("2026-12-12T12:00", False),  # Saturday
    ],
)
def test_edgar_hours(when, expected):
    eastern = datetime.fromisoformat(when).replace(tzinfo=ZoneInfo("America/New_York"))
    assert edgar_open(eastern) is expected


def test_edgar_hours_convert_from_other_time_zones():
    utc_noon = datetime.fromisoformat("2026-12-09T12:00+00:00")  # 07:00 Eastern
    assert edgar_open(utc_noon) is True


def test_reported_price_is_checked_against_the_market(conn):
    """The fixture reports purchases at about $19.98 with the last one on 2 October 2026."""
    asked = []

    def market_price_of(price):
        def lookup(ticker, day):
            asked.append((ticker, day.isoformat()))
            if isinstance(price, Exception):
                raise price
            return price

        return lookup

    cases = [  # (market price, outcome)
        (20.50, "alert"),
        (1_000.0, "price_mismatch"),  # for example preferred shares reported under the same ticker
        (2.0, "price_mismatch"),
        (None, "alert"),  # no market price known: not treated as wrong
        (AlpacaError("Alpaca returned HTTP 400", status=400), "alert"),  # the check itself failed
    ]
    for number, (price, outcome) in enumerate(cases, start=1):
        filing = entry(number)
        # A different holding after each purchase, so the cases are not duplicates of each other.
        purchase = parse_form4(PURCHASE_XML.replace("2367934", str(2367934 + number)))
        client = FakeClient([[filing]], {filing.accession: purchase})
        outbox = Outbox()
        stats = poll_once(client, conn, outbox, max_pages=1, market_price=market_price_of(price))
        assert stats[outcome] == 1, (price, stats)
        assert len(outbox.sent) == (1 if outcome == "alert" else 0)

    assert asked[0] == ("MXF", "2026-10-02")
    kept = conn.execute("SELECT COUNT(*) FROM filings WHERE status = 'price_mismatch' AND ownership_xml IS NOT NULL")
    assert kept.fetchone()[0] == 2  # still stored as research data

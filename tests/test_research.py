"""Alpaca client, signal features, price cache and rule replay."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError, Bar
from trade_signal.collectors.sec_form4 import parse_form4
from trade_signal.research.features import load_signals, signal_from
from trade_signal.research.prices import price_path
from trade_signal.research.replay import Rule, replay
from trade_signal.storage import db

ET = ZoneInfo("America/New_York")
PURCHASE_XML = (Path(__file__).parent / "fixtures" / "form4_purchase.xml").read_text(
    encoding="utf-8"
)
NO_COST = dict(cost_pct_per_side=0.0)


def at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET)


def bar(day: str, clock: str, open_, high, low, close) -> Bar:
    return Bar(at(day, clock), open_, high, low, close, 100)


# --- Alpaca client -----------------------------------------------------------------


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.text = str(body)

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.sent = []

    def request(self, method, url, headers, params, json, timeout):
        self.calls.append((url, dict(params or {})))
        self.sent.append((method, json))
        return self.responses.pop(0)


def raw_bar(ts: str, price: float) -> dict:
    return {"t": ts, "o": price, "h": price, "l": price, "c": price, "v": 10}


def test_client_refuses_missing_and_live_keys():
    with pytest.raises(AlpacaError, match="must be set"):
        AlpacaClient("", "")
    with pytest.raises(AlpacaError, match="paper keys"):
        AlpacaClient("AKLIVEKEY", "secret")


def test_bars_follow_pages_and_never_ask_for_data_newer_than_16_minutes():
    session = FakeSession(
        [
            FakeResponse({"bars": [raw_bar("2026-12-09T15:00:00Z", 10)], "next_page_token": "p2"}),
            FakeResponse({"bars": [raw_bar("2026-12-09T15:01:00Z", 11)], "next_page_token": None}),
        ]
    )
    client = AlpacaClient("PKTEST", "secret", session=session)
    now = datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc)
    bars = client.bars("LKFN", now - timedelta(hours=5), now + timedelta(days=30), now=now)

    assert [b.close for b in bars] == [10, 11]
    assert bars[0].time == datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
    first, second = (params for _url, params in session.calls)
    assert first["end"] == "2026-12-09T18:44:00Z" and first["feed"] == "sip"
    assert second["page_token"] == "p2"

    assert client.bars("LKFN", now, now + timedelta(days=1), now=now) == []
    assert len(session.calls) == 2  # nothing requested for a period that is too recent


def test_client_errors_do_not_contain_the_keys():
    session = FakeSession([FakeResponse({"message": "forbidden"}, status_code=403)])
    client = AlpacaClient("PKTEST", "TOP-SECRET", session=session)
    with pytest.raises(AlpacaError, match="HTTP 403") as error:
        client.account()
    assert "TOP-SECRET" not in str(error.value) and "PKTEST" not in str(error.value)


def test_latest_quote_reads_bid_ask_and_nanosecond_time():
    quote = {"bp": 55.14, "ap": 55.38, "t": "2026-12-09T19:36:48.123456789Z"}
    client = AlpacaClient("PKTEST", "s", session=FakeSession([FakeResponse({"quote": quote})]))
    result = client.latest_quote("LKFN")
    assert (result.bid, result.ask) == (55.14, 55.38)
    assert result.time.tzinfo is not None

    empty = AlpacaClient("PKTEST", "s", session=FakeSession([FakeResponse({"quote": {}})]))
    assert empty.latest_quote("LKFN") is None


# --- Signal features ---------------------------------------------------------------


def test_signal_features_from_a_real_filing():
    signal = signal_from(
        parse_form4(PURCHASE_XML), "0001-26-000001", "2026-10-05T16:45:10-04:00", "alert"
    )
    assert (signal.ticker, signal.role, signal.n_owners) == ("MXF", "ten_percent_owner", 1)
    assert signal.shares == 19494
    assert signal.value == pytest.approx(389_471.02)
    assert signal.filing_delay_days == 3  # last purchase 2 October, published 5 October
    assert signal.stake_increase_pct == pytest.approx(100 * 19494 / (2_367_934 - 19494))
    assert signal.in_market_hours is False  # published 16:45 Eastern, after the close
    assert signal.is_10b5_1 is False


def test_signal_role_prefers_officer_and_no_purchase_gives_no_signal():
    officer = PURCHASE_XML.replace("<isOfficer>0<", "<isOfficer>1<")
    signal = signal_from(parse_form4(officer), "a", "2026-10-05T10:00:00-04:00", "alert")
    assert signal.role == "officer" and signal.in_market_hours is True

    sale = PURCHASE_XML.replace("<transactionCode>P<", "<transactionCode>S<")
    assert signal_from(parse_form4(sale), "a", "2026-10-05T10:00:00-04:00", "x") is None


def test_load_signals_reads_stored_filings():
    conn = db.connect(":memory:")
    common = dict(form="4", accepted_at="2026-10-05T16:45:10-04:00", index_url="")
    db.record(conn, accession="a-1", status="alert", ownership_xml=PURCHASE_XML, **common)
    db.record(conn, accession="a-2", status="no_purchase", **common)
    assert [s.accession for s in load_signals(conn)] == ["a-1"]
    conn.close()


# --- Price cache -------------------------------------------------------------------


class FakeBars:
    """Stands in for AlpacaClient.bars: one bar per requested hour, and a call log."""

    def __init__(self):
        self.calls = []

    def bars(self, symbol, start, end, now=None):
        self.calls.append((start, end))
        result, moment = [], start
        while moment < end:
            result.append(Bar(moment, 1, 1, 1, 1, 1))
            moment += timedelta(hours=1)
        return result


def test_price_path_fetches_each_period_only_once():
    conn = db.connect(":memory:")
    client = FakeBars()
    start = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    now = datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc)

    first = price_path(conn, client, "LKFN", start, start + timedelta(hours=3), now)
    again = price_path(conn, client, "LKFN", start, start + timedelta(hours=3), now)
    assert len(first) == 3 and again == first
    assert len(client.calls) == 1

    longer = price_path(conn, client, "LKFN", start, start + timedelta(hours=5), now)
    assert len(longer) == 5
    assert client.calls[1] == (start + timedelta(hours=3), start + timedelta(hours=5))

    # A request reaching into the last 16 minutes is cut back, not refused.
    recent = price_path(conn, client, "LKFN", now - timedelta(hours=2), now + timedelta(days=1), now)
    assert recent[-1].time <= now - timedelta(minutes=16)
    conn.close()


# --- Rule replay -------------------------------------------------------------------

DAY = "2026-12-09"  # a Wednesday
NEXT_DAY = "2026-12-10"


def test_entry_is_the_first_regular_hours_bar_after_the_signal():
    bars = [
        bar(DAY, "08:00", 90, 90, 90, 90),  # pre-market: ignored
        bar(DAY, "09:30", 100, 100, 100, 100),  # starts before the signal: ignored
        bar(DAY, "09:31", 101, 102, 101, 102),
    ]
    outcome = replay(bars, at(DAY, "09:30:20"), Rule(trail_pct=None, **NO_COST))
    assert (outcome.entry_time, outcome.entry_price) == (at(DAY, "09:31"), 101)

    delayed = replay(bars, at(DAY, "07:00"), Rule(trail_pct=None, entry_delay_minutes=151, **NO_COST))
    assert delayed.entry_time == at(DAY, "09:31")
    assert replay(bars[:1], at(DAY, "07:00"), Rule()) is None  # nothing to buy


def test_trailing_stop_follows_the_high_and_sells_at_the_stop():
    bars = [
        bar(DAY, "10:01", 100, 101, 100, 101),
        bar(DAY, "10:02", 101, 110, 101, 110),
        bar(DAY, "10:03", 110, 110, 104, 105),  # stop is 110 less 5% = 104.5
    ]
    outcome = replay(bars, at(DAY, "10:00"), Rule(trail_pct=5, **NO_COST))
    assert (outcome.reason, outcome.exit_price, outcome.complete) == ("trailing_stop", 104.5, True)
    assert outcome.return_pct == pytest.approx(4.5)
    assert outcome.exit_time == at(DAY, "10:03")


def test_a_gap_below_the_stop_sells_at_the_open():
    bars = [bar(DAY, "15:59", 100, 100, 100, 100), bar(NEXT_DAY, "09:30", 90, 91, 89, 90)]
    outcome = replay(bars, at(DAY, "15:00"), Rule(trail_pct=5, **NO_COST))
    assert (outcome.reason, outcome.exit_price, outcome.sessions_held) == ("trailing_stop", 90, 2)


def test_stop_uses_the_high_before_the_bar():
    bars = [
        bar(DAY, "10:01", 100, 100, 100, 100),
        bar(DAY, "10:02", 100, 120, 96, 118),  # low 96 is above the old stop of 95
        bar(DAY, "10:03", 118, 118, 113.9, 114),  # new stop is 120 less 5% = 114
    ]
    outcome = replay(bars, at(DAY, "10:00"), Rule(trail_pct=5, **NO_COST))
    assert (outcome.exit_time, outcome.exit_price) == (at(DAY, "10:03"), 114)


def test_time_limit_sells_at_the_close_of_the_last_allowed_session():
    bars = [
        bar(DAY, "10:01", 100, 100, 100, 100),
        bar(DAY, "15:58", 103, 103, 103, 103),
        bar(NEXT_DAY, "09:30", 99, 99, 99, 99),
        bar(NEXT_DAY, "15:59", 108, 108, 108, 108),
    ]
    same_day = replay(bars, at(DAY, "10:00"), Rule(trail_pct=None, max_hold_sessions=1, **NO_COST))
    assert (same_day.reason, same_day.exit_price, same_day.sessions_held) == ("time_limit", 103, 1)

    # The second session only counts as closed once the data is known to cover its close.
    rule = Rule(trail_pct=None, max_hold_sessions=2, **NO_COST)
    still_open = replay(bars, at(DAY, "10:00"), rule)
    assert (still_open.reason, still_open.complete) == ("open", False)
    closed = replay(bars, at(DAY, "10:00"), rule, complete_through=at(NEXT_DAY, "16:05"))
    assert (closed.reason, closed.exit_price) == ("time_limit", 108)


def test_report_summary_counts_open_positions_at_their_last_price():
    from trade_signal.research.report import summarise

    bars = [bar(DAY, "10:01", 100, 100, 100, 100), bar(DAY, "10:02", 100, 100, 90, 90)]
    stopped = replay(bars, at(DAY, "10:00"), Rule(trail_pct=5, **NO_COST))  # sold at 95
    rising = [bar(DAY, "10:01", 100, 100, 100, 100), bar(DAY, "10:02", 100, 115, 100, 115)]
    still_open = replay(rising, at(DAY, "10:00"), Rule(trail_pct=5, **NO_COST))  # at 115

    summary = summarise([stopped, still_open])
    assert (summary["entered"], summary["closed"], summary["wins"]) == (2, 1, 1)
    assert summary["mean"] == pytest.approx(5.0)  # average of -5% and +15%


def test_costs_are_charged_on_both_sides():
    bars = [bar(DAY, "10:01", 100, 100, 100, 100), bar(NEXT_DAY, "09:30", 100, 100, 100, 100)]
    outcome = replay(bars, at(DAY, "10:00"), Rule(trail_pct=None, max_hold_sessions=1))
    assert outcome.return_pct == pytest.approx(100 * (0.998 / 1.002 - 1))

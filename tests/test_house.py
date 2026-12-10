"""Tests for the House collector: the index, report parsing, the alert and the poll."""

import io
import sqlite3
import zipfile
from datetime import date
from pathlib import Path

import pytest
import requests

from trade_signal import run_house
from trade_signal.alerts.house_message import format_house_alert
from trade_signal.collectors import house_ptr
from trade_signal.collectors.house_ptr import IndexEntry, Report, Trade
from trade_signal.scoring.house_filter import purchases
from trade_signal.storage import house

FIXTURES = Path(__file__).parent / "fixtures"
SMALL_CAPS = "\x00\x00\x00"  # labels are set in small capitals, which extract as NULs


# --- Index ---------------------------------------------------------------------------


def index_zip(*rows: str) -> bytes:
    text = "Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID\r\n" + "\r\n".join(rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("2026FD.txt", "\ufeff" + text)
        archive.writestr("2026FD.xml", "<FinancialDisclosure />")
    return buffer.getvalue()


def test_the_index_lists_transaction_reports_only():
    entries = house_ptr.parse_index(
        index_zip(
            "Hon.\tYakym\tRudy C.\tIII\tP\tIN02\t2026\t10/20/2026\t20035691",
            "\tAaron\tRichard\t\tW\tMI04\t2026\t4/15/2026\t8068",  # another kind of filing
            "\tAli\tMussab\t\tP\tNJ08\t2026\t\t",  # no date, no document
        )
    )
    assert entries == [
        IndexEntry(doc_id="20035691", name="Hon. Rudy C. Yakym III", state_district="IN02", filing_date="2026-10-20", year=2026)
    ]
    assert entries[0].url == "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2026/20035691.pdf"


# --- Report --------------------------------------------------------------------------


def report_text(*rows: str) -> str:
    return "\n".join(
        [
            "Filing ID #20030001",
            "Name: Hon. Jane Doe",
            "Status: Member",
            "State/District: CA01",
            "ID Owner Asset Transaction Date Notification Amount Cap.",
            "Type Date Gains >",
            "$200?",
            *rows,
            "* For the complete list of asset type abbreviations, please visit https://fd.house.gov.",
            f"I{SMALL_CAPS} P{SMALL_CAPS} O{SMALL_CAPS}",
            "Yes No",
        ]
    )


FILING_STATUS = f"F{SMALL_CAPS} S{SMALL_CAPS}: New"


def test_a_report_row_gives_owner_asset_kind_dates_and_range():
    report = house_ptr.parse_report(
        report_text(
            "SP Micron Technology, Inc. - Common P 11/12/2026 12/04/2026 $1,001 - $15,000",
            "Stock (MU) [ST]",
            FILING_STATUS,
            f"D{SMALL_CAPS}: Sold P 11/12/2026 12/04/2026 $1,001 - $15,000",  # a comment, not a row
            "wrapped comment text (XYZ) [ST]",
            "Walt Disney Company (DIS) [ST] S (partial) 12/30/2025 1/2/2026 $1,000,001 -",
            "$5,000,000",
            FILING_STATUS,
        ),
        "20030001",
    )
    assert (report.name, report.status, report.state_district) == ("Hon. Jane Doe", "Member", "CA01")
    assert report.trades == (
        Trade("SP", "Micron Technology, Inc. - Common Stock (MU) [ST]", "MU", "ST", "P",
              "2026-11-12", "2026-12-04", 1001, 15000),
        Trade("", "Walt Disney Company (DIS) [ST]", "DIS", "ST", "S (partial)",
              "2025-12-30", "2026-01-02", 1_000_001, 5_000_000),
    )
    assert report.unread_rows == 0


def test_a_row_split_by_a_page_break_and_open_or_exact_amounts_are_read():
    report = house_ptr.parse_report(
        report_text(
            "JT Tempus AI, Inc. - Class A Common P 01/16/2026 01/16/2026 $50,001 -",
            "ID Owner Asset Transaction Date Notification Amount Cap.",
            "Type Date Gains >",
            "$200?",
            "Stock (TEM) [ST] $100,000",
            FILING_STATUS,
            "DC US Treasury Bill [GS] P 02/01/2026 02/02/2026 Over $50,000,000",
            FILING_STATUS,
            "Ichor Holdings - Ordinary Shares S 06/17/2026 07/14/2026 $2,722.50",
            "(ICHR) [ST]",
            FILING_STATUS,
            "Some Fund P 03/01/2026 03/02/2026 $15,001 -",  # the upper end never comes
            FILING_STATUS,
        )
    )
    tempus, bill, ichor = report.trades
    assert (tempus.owner, tempus.ticker, tempus.amount) == ("JT", "TEM", "$50,001 to $100,000")
    assert tempus.asset == "Tempus AI, Inc. - Class A Common Stock (TEM) [ST]"
    assert (bill.owner, bill.ticker, bill.asset_type, bill.amount) == ("DC", "", "GS", "over $50,000,000")
    assert (ichor.amount_low, ichor.amount_high, ichor.amount) == (2722, 2722, "$2,722")
    assert report.unread_rows == 1


def test_a_real_report_is_read_from_its_pdf():
    text = house_ptr.pdf_text((FIXTURES / "house_20033725.pdf").read_bytes())
    report = house_ptr.parse_report(text, "20033725")
    assert (report.name, report.state_district) == ("Hon. Nancy Pelosi", "CA11")
    assert len(report.trades) == 18 and report.unread_rows == 0
    # Every trade in the form has one 'Filing Status' line: an independent count.
    assert sum(line.startswith("F\x00") and ": New" in line for line in text.splitlines()) == 18
    bought = purchases(report)
    assert [(t.ticker, t.asset_type, t.amount_low) for t in bought] == [
        ("GOOGL", "ST", 500_001), ("GOOGL", "OP", 250_001), ("AMZN", "OP", 100_001), ("AMZN", "ST", 500_001),
        ("AAPL", "OP", 250_001), ("NVDA", "OP", 100_001), ("NVDA", "ST", 250_001), ("TEM", "ST", 50_001),
        ("VST", "ST", 100_001),
    ]
    assert {t.owner for t in report.trades} == {"SP"}


def test_a_scanned_report_has_no_text():
    with pytest.raises(house_ptr.Scanned):
        house_ptr.pdf_text((FIXTURES / "house_scanned_9116425.pdf").read_bytes())


# --- Filter and alert ----------------------------------------------------------------


def trade(ticker="NVDA", kind="P", low=15_001, high=50_000, asset_type="ST", owner="", day="2026-11-12") -> Trade:
    return Trade(owner, f"{ticker} stock", ticker, asset_type, kind, day, day, low, high)


def a_report(*trades: Trade, unread_rows: int = 0) -> Report:
    return Report("20030001", "Hon. Jane Doe", "Member", "CA01", tuple(trades), unread_rows)


ENTRY = IndexEntry("20030001", "Hon. Jane Doe", "CA01", "2026-12-08", 2026)


def test_only_purchases_of_stocks_and_options_at_or_above_the_minimum_qualify():
    report = a_report(
        trade("NVDA"), trade("SMALL", low=1_001, high=15_000), trade("SOLD", kind="S"),
        trade("", asset_type="GS", low=250_001, high=500_000), trade("BOND", asset_type="CS"),
        trade("AAPL", asset_type="OP"),
    )
    assert [t.ticker for t in purchases(report)] == ["NVDA", "AAPL"]
    assert [t.ticker for t in purchases(report, min_usd=1_001)] == ["NVDA", "SMALL", "AAPL"]


def test_the_alert_adds_up_purchases_of_one_stock_and_states_the_delay():
    report = a_report(
        trade("NVDA", owner="SP", day="2026-11-12"), trade("NVDA", owner="JT", low=50_001, high=100_000, day="2026-11-20"),
        trade("AAPL", asset_type="OP", low=250_001, high=500_000, owner="SP"), trade("SOLD", kind="S"),
        unread_rows=1,
    )
    text = format_house_alert(ENTRY, report, purchases(report))
    assert text.splitlines() == [
        "HOUSE BUY: Hon. Jane Doe (CA01)",
        "Bought: AAPL options $250,001 to $500,000; NVDA $65,002 to $150,000",
        "Account of: joint, spouse; 1 other trades in the report, 1 rows not read",
        "Traded: 2026-11-12 to 2026-11-20, filed 2026-12-08 (18 to 26 days later)",
        "Report: https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2026/20030001.pdf",
    ]

    single = a_report(trade("MSFT", low=50_000_000, high=None, day="2026-12-01"))
    lines = format_house_alert(ENTRY, single, purchases(single)).splitlines()
    assert lines[1] == "Bought: MSFT over $50,000,000"
    assert lines[2] == "Account of: member; no other trades in the report"
    assert lines[3] == "Traded: 2026-12-01, filed 2026-12-08 (7 days later)"


# --- Poll ----------------------------------------------------------------------------


class FakeClerk:
    """Serves an index and report texts; the 'PDF' is the text itself."""

    def __init__(self, entries, texts):
        self.entries, self.texts = entries, texts
        self.fetched: list[str] = []
        self.unchanged = False

    def index(self, year):
        return None if self.unchanged else [e for e in self.entries if e.year == year]

    def report_pdf(self, entry):
        self.fetched.append(entry.doc_id)
        content = self.texts[entry.doc_id]
        if isinstance(content, Exception):
            raise content
        return content


@pytest.fixture
def conn(monkeypatch):
    def fake_pdf_text(content: bytes) -> str:
        if not content:
            raise house_ptr.Scanned("no text")
        return content.decode()

    monkeypatch.setattr(run_house, "pdf_text", fake_pdf_text)
    connection = sqlite3.connect(":memory:")
    house.ensure_tables(connection)
    return connection


def entry(doc_id: str, filed: str) -> IndexEntry:
    return IndexEntry(doc_id, "Hon. Jane Doe", "CA01", filed, int(filed[:4]))


BUY = report_text("NVIDIA Corporation (NVDA) [ST] P 11/20/2026 12/01/2026 $15,001 - $50,000", FILING_STATUS).encode()
SALE = report_text("NVIDIA Corporation (NVDA) [ST] S 11/20/2026 12/01/2026 $15,001 - $50,000", FILING_STATUS).encode()
TODAY = date(2026, 12, 10)


def poll(clerk, conn, sent, **options):
    return run_house.poll_once(
        clerk, conn, lambda text, url: sent.append((text.splitlines()[0], url)),
        today=TODAY, pause=lambda seconds: None, **options,
    )


def test_a_poll_alerts_once_on_recent_purchases_and_stores_every_trade(conn, tmp_path):
    clerk = FakeClerk(
        [entry("3", "2026-12-08"), entry("1", "2026-06-01"), entry("2", "2026-12-07"), entry("4", "2026-12-09")],
        {"1": BUY, "2": SALE, "3": BUY, "4": b""},
    )
    sent: list = []
    stats = poll(clerk, conn, sent, alerts_path=tmp_path / "alerts.txt")

    assert clerk.fetched == ["1", "2", "3", "4"]  # oldest first
    assert dict(stats) == {"old_purchase": 1, "no_purchase": 1, "alert": 1, "scanned": 1, "alert_sent": 1}
    assert sent == [("HOUSE BUY: Hon. Jane Doe (CA01)", entry("3", "2026-12-08").url)]
    assert "HOUSE BUY" in (tmp_path / "alerts.txt").read_text()
    assert conn.execute("SELECT COUNT(*), SUM(kind = 'P') FROM house_trades").fetchone() == (3, 2)

    # A second poll downloads and sends nothing, whether or not the index changed.
    assert dict(poll(clerk, conn, sent)) == {}
    clerk.unchanged = True
    assert dict(poll(clerk, conn, sent)) == {}
    assert len(clerk.fetched) == 4 and len(sent) == 1


def test_a_failed_download_is_retried_and_an_undelivered_alert_is_kept(conn):
    clerk = FakeClerk([entry("7", "2026-12-09")], {"7": requests.ConnectionError("down")})
    sent: list = []
    assert dict(poll(clerk, conn, sent)) == {"fetch_error": 1}

    clerk.texts["7"] = BUY

    def refuse(text, url):
        raise RuntimeError("ntfy is down")

    stats = run_house.poll_once(clerk, conn, refuse, today=TODAY, pause=lambda seconds: None)
    assert dict(stats) == {"alert": 1, "alert_failed": 1}

    assert dict(poll(clerk, conn, sent)) == {"alert_sent": 1}
    assert len(sent) == 1 and clerk.fetched == ["7", "7"]


def test_downloaded_reports_are_kept_on_disk_and_reused(conn, tmp_path):
    clerk = FakeClerk([entry("9", "2026-12-09")], {"9": SALE})
    poll(clerk, conn, [], pdf_dir=tmp_path)
    assert (tmp_path / "2026" / "9.pdf").read_bytes() == SALE

    conn.execute("DELETE FROM house_reports")
    clerk.texts["9"] = requests.ConnectionError("must not be asked again")
    assert dict(poll(clerk, conn, [], pdf_dir=tmp_path)) == {"no_purchase": 1}


def test_january_also_reads_last_years_index():
    assert run_house.index_years(date(2027, 1, 15)) == [2026, 2027]
    assert run_house.index_years(date(2026, 12, 10)) == [2026]

"""Tests for fetching SEC acceptance times."""

import sqlite3
from datetime import datetime, timezone

import pytest

from trade_signal.research import filing_times
from trade_signal.research.filing_times import (
    SecBlocked,
    fetch_time,
    filing_url,
    filings_to_fetch,
    parse_acceptance,
)

HEADER = (
    "<SEC-DOCUMENT>0001437749-16-027744.txt : 20160315\n"
    "<SEC-HEADER>0001437749-16-027744.hdr.sgml : 20160315\n"
    "<ACCEPTANCE-DATETIME>20160315190318\n"
)


class FakeResponse:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.content = text.encode()


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        return self.responses.pop(0)


class NoWait:
    def wait(self):
        pass


def test_acceptance_time_is_read_as_eastern_and_stored_as_utc():
    # 19:03:18 in New York on 15 March 2016 (daylight time) is 23:03:18 UTC.
    assert parse_acceptance(HEADER) == datetime(2016, 3, 15, 23, 3, 18, tzinfo=timezone.utc)
    # In winter New York is five hours behind UTC.
    winter = "<ACCEPTANCE-DATETIME>20160115093000"
    assert parse_acceptance(winter) == datetime(2016, 1, 15, 14, 30, tzinfo=timezone.utc)
    assert parse_acceptance("no header here") is None


def test_filing_url_uses_the_issuer_number_without_leading_zeros():
    assert filing_url("0001421517", "0001437749-16-027744") == (
        "https://www.sec.gov/Archives/edgar/data/1421517/000143774916027744/0001437749-16-027744.txt"
    )


def test_fetch_time_reads_only_the_start_of_the_file():
    session = FakeSession([FakeResponse(206, HEADER)])
    moment = fetch_time(session, NoWait(), "0001421517", "0001437749-16-027744")
    assert moment == datetime(2016, 3, 15, 23, 3, 18, tzinfo=timezone.utc)
    assert session.calls[0][1] == {"Range": "bytes=0-599"}


def test_fetch_time_gives_none_for_a_missing_file_and_stops_when_blocked():
    assert fetch_time(FakeSession([FakeResponse(404)]), NoWait(), "1", "0-0-0") is None
    with pytest.raises(SecBlocked):
        fetch_time(FakeSession([FakeResponse(429)]), NoWait(), "1", "0-0-0")


def test_fetch_time_retries_after_a_server_fault(monkeypatch):
    monkeypatch.setattr(filing_times.time, "sleep", lambda seconds: None)
    session = FakeSession([FakeResponse(503), FakeResponse(206, HEADER)])
    assert fetch_time(session, NoWait(), "1", "0-0-0") is not None
    assert len(session.calls) == 2


def test_filings_to_fetch_are_large_unplanned_purchases_without_a_time_yet():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE purchase_filings (accession TEXT, filing_date TEXT, issuer_cik TEXT,"
        " value REAL, is_10b5_1 INTEGER)"
    )
    conn.executemany(
        "INSERT INTO purchase_filings VALUES (?, ?, ?, ?, ?)",
        [
            ("wanted", "2020-05-01", "0000000001", 300_000, 0),
            ("done", "2020-05-01", "0000000001", 300_000, 0),
            ("small", "2020-05-01", "0000000001", 100_000, 0),
            ("planned", "2020-05-01", "0000000001", 300_000, 1),
            ("old", "2015-05-01", "0000000001", 300_000, 0),
        ],
    )
    filings_to_fetch(conn)  # creates the table of times
    conn.execute("INSERT INTO filing_times VALUES ('done', '2020-05-01T14:00:00+00:00')")
    assert filings_to_fetch(conn) == [("wanted", "0000000001")]

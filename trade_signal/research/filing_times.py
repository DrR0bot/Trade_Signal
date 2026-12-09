"""Fetch the exact time the SEC accepted past insider filings.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.filing_times

The SEC data sets give the day of a filing only. The time is in the first lines of
each filing's text file on EDGAR (<ACCEPTANCE-DATETIME>, US Eastern time), so this
reads just the start of that file. Times are stored in table filing_times of
data/db/history.sqlite, as UTC. Stopping and starting again is safe.

Fetched: purchase filings since 2016 that pass the alert filter on their own
($250,000 or more, not a pre-arranged plan).
"""

from __future__ import annotations

import re
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from trade_signal.config import load_settings
from trade_signal.research.history import HISTORY_DB
from trade_signal.scoring.insider_filter import DEFAULT_MIN_USD

EASTERN = ZoneInfo("America/New_York")
FIRST_DAY = "2016-01-01"
REQUESTS_PER_SECOND = 7  # the SEC allows 10
_ACCEPTED = re.compile(r"<ACCEPTANCE-DATETIME>(\d{14})")
_SCHEMA = "CREATE TABLE IF NOT EXISTS filing_times (accession TEXT PRIMARY KEY, accepted_at TEXT)"


class SecBlocked(RuntimeError):
    """The SEC refused a request; carrying on would extend the block."""


def filing_url(issuer_cik: str, accession: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(issuer_cik)}/"
        f"{accession.replace('-', '')}/{accession}.txt"
    )


def parse_acceptance(header: str) -> datetime | None:
    """The acceptance time in a filing's header, as UTC. None if the header has none."""
    match = _ACCEPTED.search(header)
    if not match:
        return None
    local = datetime.strptime(match.group(1), "%Y%m%d%H%M%S").replace(tzinfo=EASTERN)
    return local.astimezone(timezone.utc)


def filings_to_fetch(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(accession, issuer_cik) of filings that pass the filter and have no time stored yet."""
    conn.execute(_SCHEMA)
    return conn.execute(
        "SELECT accession, issuer_cik FROM purchase_filings"
        " WHERE filing_date >= ? AND value >= ? AND is_10b5_1 = 0"
        " AND accession NOT IN (SELECT accession FROM filing_times)"
        " ORDER BY filing_date",
        (FIRST_DAY, DEFAULT_MIN_USD),
    ).fetchall()


class Throttle:
    """Spaces requests from several threads evenly."""

    def __init__(self, per_second: float) -> None:
        self._gap = 1 / per_second
        self._next = time.monotonic()
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            self._next = max(self._next + self._gap, time.monotonic())
            delay = self._next - time.monotonic()
        if delay > 0:
            time.sleep(delay)


def fetch_time(session, throttle: Throttle, issuer_cik: str, accession: str) -> datetime | None:
    """The acceptance time of one filing. None if EDGAR has no such file or no time in it."""
    for attempt in range(4):
        throttle.wait()
        try:
            response = session.get(
                filing_url(issuer_cik, accession), headers={"Range": "bytes=0-599"}, timeout=30
            )
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if response.status_code in (403, 429):
            raise SecBlocked(f"EDGAR returned HTTP {response.status_code}")
        if response.status_code == 404:
            return None
        if response.status_code < 500:
            return parse_acceptance(response.content[:2000].decode("latin-1"))
        time.sleep(5 * (attempt + 1))
    return None


def download(conn: sqlite3.Connection, user_agent: str, workers: int = 6, batch: int = 500) -> int:
    """Fetch and store every missing time. Returns how many filings were looked up."""
    todo = filings_to_fetch(conn)
    print(f"{len(todo):,} filings to look up", flush=True)
    throttle = Throttle(REQUESTS_PER_SECOND)
    local = threading.local()

    def one(item: tuple[str, str]) -> tuple[str, str | None]:
        if not hasattr(local, "session"):
            local.session = requests.Session()
            local.session.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        accession, issuer_cik = item
        moment = fetch_time(local.session, throttle, issuer_cik, accession)
        return accession, moment.isoformat(timespec="seconds") if moment else None

    with ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(todo), batch):
            rows = list(pool.map(one, todo[start : start + batch]))
            conn.executemany("INSERT OR REPLACE INTO filing_times VALUES (?, ?)", rows)
            conn.commit()
            missing = sum(1 for _accession, moment in rows if moment is None)
            print(f"{start + len(rows):>7,} of {len(todo):,} ({missing} without a time)", flush=True)
    return len(todo)


def main() -> int:
    settings = load_settings()
    problem = settings.sec_user_agent_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    conn = sqlite3.connect(HISTORY_DB)
    try:
        download(conn, settings.sec_user_agent)
    except SecBlocked as exc:
        print(f"Stopped: {exc}. Wait ten minutes, then run again.", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

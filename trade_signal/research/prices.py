"""Price paths: minute bars from Alpaca, cached in the local database.

Alpaca serves minute bars back to 2016, so paths are fetched when a study needs
them rather than recorded live.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from trade_signal.brokers.alpaca import SIP_DELAY, Bar

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS bars (symbol TEXT NOT NULL, ts TEXT NOT NULL, open REAL,"
    " high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY (symbol, ts))",
    # One fetched interval per symbol. A quiet stock has minutes with no bar,
    # so missing bars alone cannot tell whether a period was already fetched.
    "CREATE TABLE IF NOT EXISTS bar_coverage (symbol TEXT PRIMARY KEY, start_ts TEXT NOT NULL,"
    " end_ts TEXT NOT NULL)",
)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _store(conn: sqlite3.Connection, symbol: str, bars: list[Bar]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(symbol, _iso(b.time), b.open, b.high, b.low, b.close, b.volume) for b in bars],
    )


def price_path(
    conn: sqlite3.Connection,
    client,
    symbol: str,
    start: datetime,
    end: datetime,
    now: datetime | None = None,
) -> list[Bar]:
    """Minute bars for symbol from start to end, fetching only what is not cached yet."""
    for statement in _SCHEMA:
        conn.execute(statement)
    end = min(end, (now or datetime.now(timezone.utc)) - SIP_DELAY)
    if end > start:
        row = conn.execute(
            "SELECT start_ts, end_ts FROM bar_coverage WHERE symbol = ?", (symbol,)
        ).fetchone()
        if row is None:
            _store(conn, symbol, client.bars(symbol, start, end, now=now))
            covered_start, covered_end = start, end
        else:
            covered_start = datetime.fromisoformat(row[0])
            covered_end = datetime.fromisoformat(row[1])
            if start < covered_start:
                _store(conn, symbol, client.bars(symbol, start, covered_start, now=now))
                covered_start = start
            if end > covered_end:
                _store(conn, symbol, client.bars(symbol, covered_end, end, now=now))
                covered_end = end
        conn.execute(
            "INSERT OR REPLACE INTO bar_coverage VALUES (?, ?, ?)",
            (symbol, _iso(covered_start), _iso(covered_end)),
        )
        conn.commit()

    rows = conn.execute(
        "SELECT ts, open, high, low, close, volume FROM bars"
        " WHERE symbol = ? AND ts >= ? AND ts <= ? ORDER BY ts",
        (symbol, _iso(start), _iso(end)),
    )
    return [Bar(datetime.fromisoformat(r[0]), r[1], r[2], r[3], r[4], r[5]) for r in rows]

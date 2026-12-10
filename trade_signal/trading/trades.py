"""SQLite record of what the paper account did with each alert: one row per filing."""

from __future__ import annotations

import sqlite3

from trade_signal.storage.db import utc_now

# A trade moves through these states:
#   waiting  -> not bought yet for a reason that may pass (wide spread, budget used)
#   buying   -> buy order placed
#   holding  -> shares bought, trailing stop in place
#   exiting  -> holding time is up: stop being cancelled so the shares can be sold
#   selling  -> market sell placed
#   closed   -> shares sold; reason says how (trailing_stop or time_limit)
#   skipped  -> never bought; reason says why
WAITING, BUYING, HOLDING, EXITING, SELLING, CLOSED, SKIPPED = (
    "waiting",
    "buying",
    "holding",
    "exiting",
    "selling",
    "closed",
    "skipped",
)
ACTIVE = (BUYING, HOLDING, EXITING, SELLING)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    accession         TEXT PRIMARY KEY,
    symbol            TEXT NOT NULL,
    state             TEXT NOT NULL,
    reason            TEXT,
    trail_pct         REAL,
    max_hold_sessions INTEGER,
    qty               INTEGER,
    limit_price       REAL,
    bid               REAL,
    ask               REAL,
    buy_submitted_at  TEXT,
    entry_price       REAL,
    entry_time        TEXT,
    stop_order_id     TEXT,
    sell_order_id     TEXT,
    exit_price        REAL,
    exit_time         TEXT,
    updated_at        TEXT NOT NULL,
    sold_qty          INTEGER,
    sold_value        REAL
)
"""

# Columns added after the first version: name -> type. Older databases get them here.
# sold_qty and sold_value count shares sold by orders that ended partly filled.
_ADDED_COLUMNS = {"sold_qty": "INTEGER", "sold_value": "REAL"}


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(_SCHEMA)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(trades)")}
    for name, kind in _ADDED_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE trades ADD COLUMN {name} {kind}")
    conn.commit()


def save(conn: sqlite3.Connection, accession: str, **fields) -> None:
    """Create the trade row or change the given fields. A new row needs symbol and state."""
    fields["updated_at"] = utc_now()
    if get(conn, accession) is None:
        names = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        conn.execute(
            f"INSERT INTO trades (accession, {names}) VALUES (?, {marks})",
            (accession, *fields.values()),
        )
    else:
        changes = ", ".join(f"{name} = ?" for name in fields)
        conn.execute(
            f"UPDATE trades SET {changes} WHERE accession = ?", (*fields.values(), accession)
        )
    conn.commit()


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(sql, params).fetchall()


def get(conn: sqlite3.Connection, accession: str) -> sqlite3.Row | None:
    rows = _rows(conn, "SELECT * FROM trades WHERE accession = ?", (accession,))
    return rows[0] if rows else None


def in_states(conn: sqlite3.Connection, states: tuple[str, ...]) -> list[sqlite3.Row]:
    marks = ",".join("?" * len(states))
    return _rows(
        conn, f"SELECT * FROM trades WHERE state IN ({marks}) ORDER BY accession", states
    )


def everything(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return _rows(conn, "SELECT * FROM trades ORDER BY COALESCE(buy_submitted_at, updated_at)")


def alerts_to_consider(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Alerts with no decision yet: never looked at, or still waiting. Oldest first."""
    return _rows(
        conn,
        "SELECT f.accession, f.ticker, f.accepted_at, t.reason AS waiting_reason"
        " FROM filings f LEFT JOIN trades t ON t.accession = f.accession"
        " WHERE f.status = 'alert' AND (t.state IS NULL OR t.state = ?)"
        " ORDER BY f.accepted_at, f.accession",
        (WAITING,),
    )

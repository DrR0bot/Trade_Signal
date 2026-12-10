"""Tables for House transaction reports and their trades, in the same database as the filings."""

from __future__ import annotations

import sqlite3

from trade_signal.collectors.house_ptr import IndexEntry, Report
from trade_signal.storage.db import FETCH_ERROR, utc_now

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS house_reports (
        doc_id         TEXT PRIMARY KEY,
        name           TEXT,
        state_district TEXT,
        filing_date    TEXT,
        url            TEXT,
        status         TEXT NOT NULL,
        n_trades       INTEGER,
        unread_rows    INTEGER,
        alert_text     TEXT,
        alerted_at     TEXT,
        first_seen_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS house_trades (
        doc_id        TEXT NOT NULL,
        row           INTEGER NOT NULL,
        owner         TEXT,
        asset         TEXT,
        ticker        TEXT,
        asset_type    TEXT,
        kind          TEXT,
        trade_date    TEXT,
        notified_date TEXT,
        amount_low    INTEGER,
        amount_high   INTEGER,
        PRIMARY KEY (doc_id, row)
    )
    """,
)


def ensure_tables(conn: sqlite3.Connection) -> None:
    for statement in _SCHEMA:
        conn.execute(statement)
    conn.commit()


def handled(conn: sqlite3.Connection, retry_since: str) -> set[str]:
    """Reports that need no further work: read already, or failing to download since before `retry_since`."""
    rows = conn.execute(
        "SELECT doc_id FROM house_reports WHERE status != ? OR first_seen_at < ?", (FETCH_ERROR, retry_since)
    )
    return {row[0] for row in rows}


def record(
    conn: sqlite3.Connection,
    entry: IndexEntry,
    status: str,
    report: Report | None = None,
    alert_text: str | None = None,
) -> None:
    """Store a report once, with its trades. Only a failed download is replaced by a later reading."""
    conn.execute(
        "INSERT INTO house_reports (doc_id, name, state_district, filing_date, url, status,"
        " n_trades, unread_rows, alert_text, first_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(doc_id) DO UPDATE SET status = excluded.status, n_trades = excluded.n_trades,"
        " unread_rows = excluded.unread_rows, alert_text = excluded.alert_text"
        f" WHERE house_reports.status = '{FETCH_ERROR}'",
        (
            entry.doc_id, entry.name, entry.state_district, entry.filing_date, entry.url, status,
            len(report.trades) if report else None, report.unread_rows if report else None,
            alert_text, utc_now(),
        ),
    )
    if report:
        conn.executemany(
            "INSERT OR IGNORE INTO house_trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (entry.doc_id, row, t.owner, t.asset, t.ticker, t.asset_type, t.kind,
                 t.trade_date, t.notified_date, t.amount_low, t.amount_high)
                for row, t in enumerate(report.trades)
            ],
        )
    conn.commit()


def pending_alerts(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Alerts stored but not yet delivered, oldest first: (doc_id, text, report URL)."""
    rows = conn.execute(
        "SELECT doc_id, alert_text, url FROM house_reports"
        " WHERE alert_text IS NOT NULL AND alerted_at IS NULL ORDER BY filing_date, doc_id"
    )
    return [tuple(row) for row in rows]


def mark_alerted(conn: sqlite3.Connection, doc_id: str) -> None:
    conn.execute("UPDATE house_reports SET alerted_at = ? WHERE doc_id = ?", (utc_now(), doc_id))
    conn.commit()

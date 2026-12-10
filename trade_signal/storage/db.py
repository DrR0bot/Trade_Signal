"""SQLite store of filings already seen, so nothing is fetched or alerted twice."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS filings (
    accession      TEXT PRIMARY KEY,
    form           TEXT NOT NULL,
    accepted_at    TEXT,
    index_url      TEXT,
    issuer_name    TEXT,
    ticker         TEXT,
    status         TEXT NOT NULL,
    purchase_value REAL,
    alert_text     TEXT,
    alerted_at     TEXT,
    first_seen_at  TEXT NOT NULL,
    ownership_xml  TEXT
)
"""

FETCH_ERROR = "fetch_error"  # the filing could not be downloaded yet; it is tried again

# Columns added after the first version: name -> type. Older databases get them on connect.
_ADDED_COLUMNS = {"ownership_xml": "TEXT"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(_SCHEMA)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(filings)")}
    for name, kind in _ADDED_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE filings ADD COLUMN {name} {kind}")
    conn.commit()
    return conn


def count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM filings").fetchone()[0]


def seen(conn: sqlite3.Connection, accessions: list[str]) -> set[str]:
    """Return which of the given accession numbers are already stored."""
    if not accessions:
        return set()
    marks = ",".join("?" * len(accessions))
    rows = conn.execute(
        f"SELECT accession FROM filings WHERE accession IN ({marks})", accessions
    )
    return {row[0] for row in rows}


def record(
    conn: sqlite3.Connection,
    *,
    accession: str,
    form: str,
    accepted_at: str,
    index_url: str,
    status: str,
    issuer_name: str | None = None,
    ticker: str | None = None,
    purchase_value: float | None = None,
    alert_text: str | None = None,
    ownership_xml: str | None = None,
) -> None:
    """Store a filing once. Only a filing stored as a failed download is replaced by a later reading."""
    conn.execute(
        "INSERT INTO filings (accession, form, accepted_at, index_url, issuer_name,"
        " ticker, status, purchase_value, alert_text, first_seen_at, ownership_xml)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(accession) DO UPDATE SET issuer_name = excluded.issuer_name,"
        " ticker = excluded.ticker, status = excluded.status,"
        " purchase_value = excluded.purchase_value, alert_text = excluded.alert_text,"
        " ownership_xml = excluded.ownership_xml"
        f" WHERE filings.status = '{FETCH_ERROR}'",
        (
            accession,
            form,
            accepted_at,
            index_url,
            issuer_name,
            ticker,
            status,
            purchase_value,
            alert_text,
            utc_now(),
            ownership_xml,
        ),
    )
    conn.commit()


def failed_fetches(conn: sqlite3.Connection, since: str) -> list[tuple[str, str, str, str]]:
    """Filings first seen at or after `since` whose download failed, oldest first:
    (accession, form, accepted_at, index_url)."""
    rows = conn.execute(
        "SELECT accession, form, accepted_at, index_url FROM filings"
        " WHERE status = ? AND first_seen_at >= ? ORDER BY accepted_at, accession",
        (FETCH_ERROR, since),
    )
    return [tuple(row) for row in rows]


def alerted_filings(conn: sqlite3.Connection, since: str) -> list[str]:
    """The stored filings (as XML) of alerts first seen at or after `since`."""
    rows = conn.execute(
        "SELECT ownership_xml FROM filings WHERE status = 'alert'"
        " AND ownership_xml IS NOT NULL AND first_seen_at >= ?",
        (since,),
    )
    return [row[0] for row in rows]


def pending_alerts(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Alerts stored but not yet delivered, oldest first: (accession, text, filing URL)."""
    rows = conn.execute(
        "SELECT accession, alert_text, index_url FROM filings"
        " WHERE alert_text IS NOT NULL AND alerted_at IS NULL"
        " ORDER BY accepted_at, accession"
    )
    return [(row[0], row[1], row[2]) for row in rows]


def mark_alerted(conn: sqlite3.Connection, accession: str) -> None:
    conn.execute(
        "UPDATE filings SET alerted_at = ? WHERE accession = ?", (utc_now(), accession)
    )
    conn.commit()

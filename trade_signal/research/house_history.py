"""Download and read every electronic House transaction report filed since 2016.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.house_history            (download, then read)
    python -m trade_signal.research.house_history --read     (read what is on disk)

PDFs go to data/raw/house/ptr/{year}/{doc_id}.pdf, the same place the live collector uses,
and are not downloaded twice. Scanned (paper) reports, whose document numbers have 7
digits, are not downloaded: they hold no text. Writes to history.sqlite:
    house_history_reports  doc_id, name, state_district, filing_date, status, n_trades, unread_rows
    house_history_trades   doc_id, row, owner, asset, ticker, asset_type, kind, trade_date,
                           notified_date, amount_low, amount_high
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import requests

from trade_signal.collectors.house_ptr import HouseClient, IndexEntry, Scanned, parse_report, pdf_text
from trade_signal.research.history import HISTORY_DB
from trade_signal.run_house import PDF_DIR

FIRST_YEAR, LAST_YEAR = 2016, 2026
LAST_FILING = "2026-10-31"
ELECTRONIC_DIGITS = 8
PAUSE_SECONDS = 0.5


def report_entries(client: HouseClient) -> list[IndexEntry]:
    entries = []
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        entries += [
            e for e in client.index(year) or []
            if len(e.doc_id) == ELECTRONIC_DIGITS and e.filing_date <= LAST_FILING
        ]
    return entries


def pdf_path(entry: IndexEntry, folder: Path = PDF_DIR) -> Path:
    return folder / str(entry.year) / f"{entry.doc_id}.pdf"


def download(client: HouseClient, entries: list[IndexEntry], folder: Path = PDF_DIR, pause=time.sleep) -> None:
    todo = [e for e in entries if not pdf_path(e, folder).exists()]
    print(f"{len(entries) - len(todo):,} reports on disk, {len(todo):,} to fetch", flush=True)
    failed = 0
    for n, entry in enumerate(todo, 1):
        try:
            content = client.report_pdf(entry)
        except requests.RequestException:
            failed += 1
            pause(PAUSE_SECONDS * 4)
            continue
        path = pdf_path(entry, folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        pause(PAUSE_SECONDS)
        if n % 100 == 0:
            print(f"{n:,} of {len(todo):,} fetched ({failed} failed)", flush=True)
    print(f"done: {len(todo) - failed:,} fetched, {failed} failed (run again to retry)", flush=True)


def read(entries: list[IndexEntry], folder: Path = PDF_DIR) -> tuple[pd.DataFrame, pd.DataFrame]:
    reports, trades = [], []
    for n, entry in enumerate(entries, 1):
        path = pdf_path(entry, folder)
        row = {"doc_id": entry.doc_id, "name": entry.name, "state_district": entry.state_district,
               "filing_date": entry.filing_date, "status": "missing", "n_trades": 0, "unread_rows": 0}
        if path.exists():
            try:
                report = parse_report(pdf_text(path.read_bytes()), entry.doc_id)
            except Scanned:
                row["status"] = "scanned"
            except Exception:  # a damaged or unusual PDF is counted, not fatal
                row["status"] = "unreadable"
            else:
                row.update(status=report.status or "read", n_trades=len(report.trades), unread_rows=report.unread_rows)
                trades += [{"doc_id": entry.doc_id, "row": i, **asdict(t)} for i, t in enumerate(report.trades)]
        reports.append(row)
        if n % 500 == 0:
            print(f"{n:,} of {len(entries):,} read", flush=True)
    return pd.DataFrame(reports), pd.DataFrame(trades)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--read", action="store_true", help="only read the PDFs already on disk")
    args = parser.parse_args(argv)
    client = HouseClient()
    entries = report_entries(client)
    if not args.read:
        download(client, entries)
    reports, trades = read(entries)
    conn = sqlite3.connect(HISTORY_DB)
    reports.to_sql("house_history_reports", conn, if_exists="replace", index=False)
    trades.to_sql("house_history_trades", conn, if_exists="replace", index=False)
    conn.close()
    print(f"{len(reports):,} reports, {len(trades):,} trades written; status counts: {reports['status'].value_counts().to_dict()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

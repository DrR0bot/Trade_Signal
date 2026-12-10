"""Watch the House Clerk's index for new transaction reports and alert on stock purchases.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.run_house --once --dry-run   one poll, print alerts
    python -m trade_signal.run_house --once             one poll, push alerts
    python -m trade_signal.run_house                    poll every hour

The first poll reads every report of the year (about 500) and stores its trades; only
reports filed in the last 7 days alert. Every alert is also appended to data/alerts.txt.
Reports filed on paper are scanned images: they are counted, not read. Nothing here trades.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Callable

import requests

from trade_signal.alerts import alert_file, ntfy
from trade_signal.alerts.house_message import format_house_alert
from trade_signal.collectors.house_ptr import HouseClient, IndexEntry, Scanned, parse_report, pdf_text
from trade_signal.config import ALERTS_FILE, DB_PATH, LOG_DIR, ROOT, load_settings
from trade_signal.run_form4 import EASTERN
from trade_signal.scoring.house_filter import DEFAULT_MIN_USD, purchases
from trade_signal.storage import db, house

LOG = logging.getLogger("trade_signal.house")
PDF_DIR = ROOT / "data" / "raw" / "house" / "ptr"
MAX_AGE = timedelta(days=7)  # an older report is stored but does not alert (first run, or after a long stop)
RETRY_FOR = timedelta(days=3)  # how long a report that failed to download is tried again
PAUSE_SECONDS = 1.0  # between downloads from the Clerk's site

ALERT = "alert"
OLD = "old_purchase"  # qualifies, but was filed more than 7 days ago
NO_PURCHASE = "no_purchase"
SCANNED = "scanned"
UNPARSED = "unparsed"

Deliver = Callable[[str, str], None]  # (alert text, report URL)


def index_years(today: date) -> list[int]:
    """The index is per filing year. In January, late December reports are still in last year's."""
    return [today.year - 1, today.year] if today.month == 1 else [today.year]


def _pdf(client, entry: IndexEntry, pdf_dir: Path | None, pause) -> bytes:
    """The report's PDF, from disk if it was downloaded before."""
    path = pdf_dir / str(entry.year) / f"{entry.doc_id}.pdf" if pdf_dir else None
    if path and path.exists():
        return path.read_bytes()
    content = client.report_pdf(entry)
    pause(PAUSE_SECONDS)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return content


def _process(client, conn, entry: IndexEntry, min_usd: int, today: date, alerts_path, pdf_dir, pause) -> str:
    """Handle one new report and return its outcome."""
    try:
        content = _pdf(client, entry, pdf_dir, pause)
    except requests.RequestException as exc:
        LOG.warning("Download failed for report %s, will retry next poll: %s", entry.doc_id, exc)
        house.record(conn, entry, db.FETCH_ERROR)
        return db.FETCH_ERROR
    try:
        report = parse_report(pdf_text(content), entry.doc_id)
    except Scanned:
        house.record(conn, entry, SCANNED)
        return SCANNED
    except Exception as exc:  # a damaged PDF: the library raises many kinds of error
        LOG.warning("Could not read report %s: %s", entry.doc_id, exc)
        house.record(conn, entry, UNPARSED)
        return UNPARSED
    if report.unread_rows:
        LOG.warning("Report %s: %s rows could not be read", entry.doc_id, report.unread_rows)
    if not report.trades:
        house.record(conn, entry, UNPARSED, report)
        return UNPARSED

    bought = purchases(report, min_usd)
    status = NO_PURCHASE
    if bought:
        status = ALERT if today - date.fromisoformat(entry.filing_date) <= MAX_AGE else OLD
    alert_text = format_house_alert(entry, report, bought) if status == ALERT else None
    house.record(conn, entry, status, report, alert_text)
    if alert_text and alerts_path:
        alert_file.append(alerts_path, alert_text)
    return status


def poll_once(
    client,
    conn,
    deliver: Deliver,
    *,
    min_usd: int = DEFAULT_MIN_USD,
    today: date | None = None,
    alerts_path: Path | None = None,
    pdf_dir: Path | None = None,
    pause=time.sleep,
) -> Counter:
    """Read the index, handle reports not seen before, then deliver alerts."""
    today = today or datetime.now(EASTERN).date()
    stats: Counter = Counter()
    retry_since = (datetime.now(timezone.utc) - RETRY_FOR).isoformat(timespec="seconds")
    for year in index_years(today):
        entries = client.index(year)
        if entries is None:  # unchanged since the last poll
            continue
        done = house.handled(conn, retry_since)
        for entry in sorted(entries, key=lambda e: (e.filing_date, e.doc_id)):
            if entry.doc_id not in done:
                stats[_process(client, conn, entry, min_usd, today, alerts_path, pdf_dir, pause)] += 1

    for doc_id, text, url in house.pending_alerts(conn):
        try:
            deliver(text, url)
        except Exception as exc:  # keep the alert pending and retry next poll
            LOG.warning("Alert for report %s not delivered, will retry: %s", doc_id, exc)
            stats["alert_failed"] += 1
            break
        house.mark_alerted(conn, doc_id)
        stats["alert_sent"] += 1
    return stats


def _run_cycle(client, conn, deliver: Deliver, min_usd: int) -> None:
    try:
        stats = poll_once(client, conn, deliver, min_usd=min_usd, alerts_path=ALERTS_FILE, pdf_dir=PDF_DIR)
    except requests.RequestException as exc:
        LOG.error("Poll failed: %s", exc)
        return
    summary = ", ".join(f"{key}={value}" for key, value in sorted(stats.items()))
    LOG.info("Poll done: %s", summary or "nothing new")


def _print_alert(text: str, _url: str) -> None:
    print(f"\n{text}\n")


def _setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_DIR / "house.log", encoding="utf-8")],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print alerts instead of pushing them; printed alerts are not pushed later",
    )
    parser.add_argument("--interval", type=int, default=3600, help="seconds between polls")
    parser.add_argument(
        "--min-usd", type=int, default=DEFAULT_MIN_USD,
        help="lower end of the smallest purchase range that alerts",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")

    settings = load_settings()
    if not args.dry_run and not settings.ntfy_topic:
        print("NTFY_TOPIC is not set in .env. Add it, or use --dry-run to print alerts.", file=sys.stderr)
        return 2
    deliver = _print_alert if args.dry_run else partial(ntfy.send, settings.ntfy_server, settings.ntfy_topic)

    _setup_logging()
    logging.getLogger("pdfminer").setLevel(logging.ERROR)  # it warns about harmless PDF details
    conn = db.connect(DB_PATH)
    house.ensure_tables(conn)
    client = HouseClient()

    if args.once:
        _run_cycle(client, conn, deliver, args.min_usd)
        return 0

    LOG.info("Polling every %s seconds. Press Ctrl+C to stop.", args.interval)
    try:
        while True:
            _run_cycle(client, conn, deliver, args.min_usd)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        LOG.info("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

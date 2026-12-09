"""Poll EDGAR for new Form 4 filings and alert on large open-market insider purchases.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.run_form4 --once --dry-run   one poll, print alerts
    python -m trade_signal.run_form4 --test-alert       send a test push to your phone
    python -m trade_signal.run_form4 --once             one poll, push alerts
    python -m trade_signal.run_form4                    poll every 5 minutes

Every alert is also appended to data/alerts.txt.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import requests

from trade_signal.alerts import alert_file, ntfy
from trade_signal.alerts.message import format_alert
from trade_signal.collectors.sec_form4 import FEED_PAGE_SIZE, FeedEntry, SecBlocked, SecClient
from trade_signal.config import ALERTS_FILE, DB_PATH, LOG_DIR, load_settings
from trade_signal.scoring.insider_filter import (
    ALERT,
    DEFAULT_MIN_USD,
    PURCHASE_REASONS,
    evaluate,
)
from trade_signal.storage import db

LOG = logging.getLogger("trade_signal.form4")
EASTERN = ZoneInfo("America/New_York")

Deliver = Callable[[str, str], None]  # (alert text, filing URL)


def edgar_open(now: datetime) -> bool:
    """EDGAR publishes 06:00 to 22:00 Eastern, Monday to Friday."""
    eastern = now.astimezone(EASTERN)
    return eastern.weekday() < 5 and 6 <= eastern.hour < 22


def _process(client, conn, entry: FeedEntry, min_usd: float, alerts_path: Path | None) -> str:
    """Handle one new filing and return its outcome."""
    base = dict(
        accession=entry.accession,
        form=entry.form,
        accepted_at=entry.accepted_at,
        index_url=entry.index_url,
    )
    if entry.form != "4":  # amendments (4/A) restate filings that were already alerted
        db.record(conn, status="skipped_form", **base)
        return "skipped_form"
    try:
        form4 = client.form4(entry)
    except SecBlocked:
        raise
    except requests.RequestException as exc:
        LOG.warning("Fetch failed for %s, will retry next poll: %s", entry.accession, exc)
        return "fetch_error"
    except ValueError as exc:
        LOG.warning("Could not parse %s: %s", entry.accession, exc)
        db.record(conn, status="unparsed", **base)
        return "unparsed"

    decision = evaluate(form4, min_usd)
    alert_text = None
    if decision.reason == ALERT:
        alert_text = format_alert(form4, decision.purchase, entry.index_url, entry.accepted_at)
    db.record(
        conn,
        status=decision.reason,
        issuer_name=form4.issuer_name,
        ticker=form4.ticker,
        purchase_value=decision.purchase.value if decision.purchase else None,
        alert_text=alert_text,
        # Keep the full filing for every purchase, alerted or not, as research data.
        ownership_xml=form4.source_xml if decision.reason in PURCHASE_REASONS else None,
        **base,
    )
    if alert_text and alerts_path:
        alert_file.append(alerts_path, alert_text)
    return decision.reason


def poll_once(
    client,
    conn,
    deliver: Deliver,
    *,
    min_usd: float = DEFAULT_MIN_USD,
    max_pages: int = 5,
    alerts_path: Path | None = None,
) -> Counter:
    """Read the feed until it reaches filings from an earlier poll, then deliver alerts."""
    stats: Counter = Counter()
    handled: set[str] = set()
    pages = max_pages if db.count(conn) else 1  # first run: latest page only
    for page in range(pages):
        entries = client.feed_page(start=page * FEED_PAGE_SIZE)
        if not entries:
            break
        known = db.seen(conn, [e.accession for e in entries])
        for entry in entries:
            if entry.accession in known or entry.accession in handled:
                continue
            handled.add(entry.accession)
            stats[_process(client, conn, entry, min_usd, alerts_path)] += 1
        if known - handled:  # reached filings stored by an earlier poll
            break

    for accession, text, url in db.pending_alerts(conn):
        try:
            deliver(text, url)
        except Exception as exc:  # keep the alert pending and retry next poll
            LOG.warning("Alert for %s not delivered, will retry: %s", accession, exc)
            stats["alert_failed"] += 1
            break
        db.mark_alerted(conn, accession)
        stats["alert_sent"] += 1
    return stats


def _run_cycle(client, conn, deliver: Deliver, min_usd: float) -> None:
    try:
        stats = poll_once(client, conn, deliver, min_usd=min_usd, alerts_path=ALERTS_FILE)
    except SecBlocked as exc:
        LOG.error("%s. Check SEC_USER_AGENT and the request rate.", exc)
        return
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
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(LOG_DIR / "form4.log", encoding="utf-8"),
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print alerts instead of pushing them; printed alerts are not pushed later",
    )
    parser.add_argument(
        "--test-alert", action="store_true", help="send a test push notification and exit"
    )
    parser.add_argument("--interval", type=int, default=300, help="seconds between polls")
    parser.add_argument(
        "--min-usd", type=float, default=DEFAULT_MIN_USD, help="minimum purchase value"
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")

    settings = load_settings()
    if (args.test_alert or not args.dry_run) and not settings.ntfy_topic:
        print(
            "NTFY_TOPIC is not set in .env. Add it, or use --dry-run to print alerts.",
            file=sys.stderr,
        )
        return 2
    push = partial(ntfy.send, settings.ntfy_server, settings.ntfy_topic)

    if args.test_alert:
        try:
            push("Trade Signal test\nIf you can read this, phone alerts work.", None)
        except ntfy.NtfyError as exc:
            print(f"Test alert failed: {exc}", file=sys.stderr)
            return 1
        print("Test alert sent.")
        return 0

    problem = settings.sec_user_agent_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2

    _setup_logging()
    conn = db.connect(DB_PATH)
    client = SecClient(settings.sec_user_agent)
    deliver = _print_alert if args.dry_run else push

    if args.once:
        _run_cycle(client, conn, deliver, args.min_usd)
        return 0

    LOG.info("Polling every %s seconds during EDGAR hours. Press Ctrl+C to stop.", args.interval)
    try:
        while True:
            if edgar_open(datetime.now(EASTERN)):
                _run_cycle(client, conn, deliver, args.min_usd)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        LOG.info("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

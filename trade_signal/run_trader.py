"""Trade insider-purchase alerts on the Alpaca paper account.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.run_trader --status          show every trade so far
    python -m trade_signal.run_trader --once --dry-run  show what would be bought, place nothing
    python -m trade_signal.run_trader --once            one pass: follow up trades, buy new alerts
    python -m trade_signal.run_trader                   one pass every minute

Alerts come from run_form4, which must be running as well. To stop new purchases,
create an empty file named STOP in the data folder; open positions keep their stops.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError
from trade_signal.config import DB_PATH, LOG_DIR, STOP_FILE, load_settings
from trade_signal.storage import db
from trade_signal.trading import trades
from trade_signal.trading.executor import TradeSettings, run_cycle

LOG = logging.getLogger("trade_signal.trader")


def print_status(conn) -> None:
    rows = trades.everything(conn)
    if not rows:
        print("No trades yet.")
        return
    print(f"{'stock':<7}{'state':<9}{'shares':>7}{'bought at':>11}{'sold at':>10}{'change':>9}  note")
    for row in rows:
        entry, exit_ = row["entry_price"], row["exit_price"]
        change = f"{100 * (exit_ / entry - 1):+.2f}%" if entry and exit_ else ""
        print(
            f"{row['symbol']:<7}{row['state']:<9}{row['qty'] or '':>7}"
            f"{entry or '':>11}{exit_ or '':>10}{change:>9}  {row['reason'] or ''}"
        )


def _one_pass(conn, client, settings: TradeSettings, dry_run: bool) -> None:
    try:
        stats = run_cycle(conn, client, settings, stop_file=STOP_FILE, dry_run=dry_run)
    except AlpacaError as exc:
        LOG.error("Pass failed: %s", exc)
        return
    quiet = {"market_closed", "holding", "buy_pending", "waiting"}
    if set(stats) - quiet:
        LOG.info("Pass done: %s", ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))


def main(argv: list[str] | None = None) -> int:
    defaults = TradeSettings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one pass and exit")
    parser.add_argument("--dry-run", action="store_true", help="place no orders, record nothing")
    parser.add_argument("--status", action="store_true", help="show all trades and exit")
    parser.add_argument("--interval", type=int, default=60, help="seconds between passes")
    parser.add_argument(
        "--max-entry-delay",
        type=int,
        default=defaults.max_entry_delay_minutes,
        help="buy only within this many minutes of the filing",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")

    conn = db.connect(DB_PATH)
    trades.ensure_table(conn)
    if args.status:
        print_status(conn)
        return 0

    env = load_settings()
    try:
        client = AlpacaClient(env.alpaca_api_key, env.alpaca_secret_key)
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2
    settings = replace(defaults, max_entry_delay_minutes=args.max_entry_delay)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(LOG_DIR / "trader.log", encoding="utf-8"),
        ],
    )
    if STOP_FILE.exists():
        LOG.warning("STOP file present (%s): nothing new will be bought.", STOP_FILE)

    if args.once:
        _one_pass(conn, client, settings, args.dry_run)
        return 0
    LOG.info("Paper trading: one pass every %s seconds. Press Ctrl+C to stop.", args.interval)
    try:
        while True:
            _one_pass(conn, client, settings, args.dry_run)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        LOG.info("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

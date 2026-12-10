"""What trading really cost on the paper account, against the 0.4% the studies assume.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.trading.costs

The studies buy at the price trading at that minute and sell at the stop price or the
day's close, then subtract 0.2% each way for the gap between bid and ask. This report
measures that gap on real paper orders:
- Purchase: the price paid against the open of the first minute after the order was placed.
- Sale by the stop: the price received against the stop price (or that minute's open,
  if the stock had already fallen through the stop).
- Sale at the time limit: the price received against that day's closing price.
It also counts the alerts that were never bought, and why.

Alpaca's regulatory fees on sales (about 1 cent on $110) are not included.
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import datetime, timedelta

from trade_signal.brokers.alpaca import EASTERN, AlpacaClient, AlpacaError
from trade_signal.config import DB_PATH, load_settings
from trade_signal.research.replay import in_regular_hours
from trade_signal.storage import db
from trade_signal.trading import trades
from trade_signal.trading.trades import CLOSED, SKIPPED, WAITING

ASSUMED_ROUND_TRIP_PCT = 0.4
LOOK_AHEAD = timedelta(minutes=30)  # how far to look for the first trade after an order
MIN_TRADES = 30  # a rule of thumb, not a statistical test

# Why an alert was not bought, from the reason stored with it.
QUOTES, TOO_LATE, BUDGET, NOT_TRADABLE, OTHER, NOT_SEEN = (
    "quotes too wide or missing", "not looked at in time", "budget or cash",
    "not tradable at Alpaca", "other", "trader has not looked yet",
)


def _first_minute_open(client, symbol: str, moment: datetime) -> float | None:
    """The open of the first regular-hours minute starting at or after `moment`, unadjusted."""
    bars = client.bars(symbol, moment, moment + LOOK_AHEAD, adjustment="raw")
    return next((bar.open for bar in bars if bar.time >= moment and in_regular_hours(bar.time)), None)


def entry_cost_pct(client, trade) -> float | None:
    """How far above the market the purchase was filled, in %. None if not known yet."""
    if not trade["entry_price"] or not trade["buy_submitted_at"]:
        return None
    reference = _first_minute_open(client, trade["symbol"], datetime.fromisoformat(trade["buy_submitted_at"]))
    return 100 * (trade["entry_price"] / reference - 1) if reference else None


def exit_cost_pct(client, trade) -> float | None:
    """How far below the study's sale price the sale was filled, in %. None if not known yet."""
    if trade["state"] != CLOSED or not trade["exit_price"] or not trade["exit_time"]:
        return None
    sold_at = datetime.fromisoformat(trade["exit_time"])
    if trade["reason"] == "trailing_stop":
        stop_price = float(client.order(trade["stop_order_id"]).get("stop_price") or 0)
        minute_open = _first_minute_open(client, trade["symbol"], sold_at.replace(second=0, microsecond=0))
        known = [price for price in (stop_price, minute_open) if price]
        reference = min(known) if known else None
    else:
        day = sold_at.astimezone(EASTERN).date()
        bars = client.daily_bars([trade["symbol"]], day, day, "raw").get(trade["symbol"])
        reference = bars[-1]["c"] if bars else None
    return 100 * (1 - trade["exit_price"] / reference) if reference else None


def trade_costs(conn, client) -> list[dict]:
    """One row per purchase: the quoted gap when it was ordered, and the cost of each side."""
    rows = []
    for trade in trades.everything(conn):
        if not trade["entry_price"]:
            continue
        row = {"symbol": trade["symbol"], "state": trade["state"], "sold_by": trade["reason"] or "",
               "quoted_gap": None, "entry": None, "exit": None}
        if trade["bid"] and trade["ask"]:
            row["quoted_gap"] = 100 * (trade["ask"] - trade["bid"]) / ((trade["ask"] + trade["bid"]) / 2)
        try:
            row["entry"] = entry_cost_pct(client, trade)
            row["exit"] = exit_cost_pct(client, trade)
        except AlpacaError as exc:  # for example: prices of the last 15 minutes are not served
            row["problem"] = str(exc)
        rows.append(row)
    return rows


def why_not_bought(reason: str | None) -> str:
    reason = reason or ""
    if "bid and ask" in reason:  # also as the last obstacle of a purchase that ran out of time
        return QUOTES
    if "not bought within" in reason:
        return TOO_LATE
    if any(text in reason for text in ("budget", "cash")):
        return BUDGET
    if "not tradable" in reason:
        return NOT_TRADABLE
    return OTHER


def alert_outcomes(conn) -> Counter:
    """What happened to every alert: bought, or the reason it was not."""
    counts: Counter = Counter()
    rows = conn.execute(
        "SELECT t.state, t.reason FROM filings f LEFT JOIN trades t ON t.accession = f.accession"
        " WHERE f.status = 'alert'"
    )
    for state, reason in rows:
        if state is None:
            counts[NOT_SEEN] += 1
        elif state in (SKIPPED, WAITING):
            counts[why_not_bought(reason)] += 1
        else:
            counts["bought"] += 1
    return counts


def _mean(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def _show(value: float | None, unit: str = "") -> str:
    return f"{value:+.2f}{unit}" if value is not None else "n/a"


def print_report(rows: list[dict], outcomes: Counter) -> None:
    total = sum(outcomes.values())
    print(f"Alerts so far: {total}")
    for label, count in outcomes.most_common():
        print(f"  {count:>4}  {label}")

    print("\nCost of each purchase and sale, % (plus = worse than the study assumes before its 0.2% a side)")
    print(f"  {'stock':<7}{'state':<9}{'quoted gap':>11}{'purchase':>10}{'sale':>8}  sold by")
    for row in rows:
        print(f"  {row['symbol']:<7}{row['state']:<9}{_show(row['quoted_gap']):>11}{_show(row['entry']):>10}"
              f"{_show(row['exit']):>8}  {row['sold_by']}{'  ! ' + row['problem'] if row.get('problem') else ''}")

    entry, exit_ = _mean([row["entry"] for row in rows]), _mean([row["exit"] for row in rows])
    complete = [row["entry"] + row["exit"] for row in rows if row["entry"] is not None and row["exit"] is not None]
    print(f"\nAverage purchase cost: {_show(entry, '%')} over {sum(row['entry'] is not None for row in rows)} purchases")
    print(f"Average sale cost:     {_show(exit_, '%')} over {sum(row['exit'] is not None for row in rows)} sales")
    print(f"Average round trip:    {_show(_mean(complete), '%')} over {len(complete)} completed trades"
          f" (the studies assume {ASSUMED_ROUND_TRIP_PCT}%)")
    if len(complete) < MIN_TRADES:
        print(f"Too few completed trades to judge the assumed cost; this report waits for {MIN_TRADES}.")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    settings = load_settings()
    try:
        client = AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2
    conn = db.connect(DB_PATH)
    trades.ensure_table(conn)
    print_report(trade_costs(conn, client), alert_outcomes(conn))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Replay a grid of rules over every stored purchase and print how each rule did.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.report
    python -m trade_signal.research.report --alerts-only
    python -m trade_signal.research.report --cost-pct 0     no trading cost at all

Alpaca charges no commission on shares. The cost here stands for the gap between
bid and ask: a purchase pays the higher price and a sale receives the lower one.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from datetime import datetime, timedelta, timezone

from trade_signal.brokers.alpaca import SIP_DELAY, AlpacaClient, AlpacaError
from trade_signal.config import DB_PATH, load_settings
from trade_signal.research.features import Signal, load_signals
from trade_signal.research.prices import price_path
from trade_signal.research.replay import Outcome, Rule, replay
from trade_signal.storage import db

HORIZON = timedelta(days=30)
TRAILS = (None, 1.0, 2.0, 3.0, 5.0, 8.0)
HOLDS = (1, 5, 20)
DEFAULT_COST_PCT = 0.2


def rule_grid(cost_pct_per_side: float = DEFAULT_COST_PCT) -> list[Rule]:
    return [
        Rule(trail_pct=t, max_hold_sessions=h, cost_pct_per_side=cost_pct_per_side)
        for h in HOLDS
        for t in TRAILS
    ]


def summarise(outcomes: list[Outcome]) -> dict:
    """Summary of one rule over every position entered.

    Positions still open are valued at their last price. Averaging closed positions
    alone would mislead: under a stop, the first ones to close are the losers.
    """
    returns = [o.return_pct for o in outcomes]
    return {
        "entered": len(outcomes),
        "closed": sum(o.complete for o in outcomes),
        "mean": statistics.fmean(returns) if returns else None,
        "median": statistics.median(returns) if returns else None,
        "wins": sum(r > 0 for r in returns),
    }


def _pct(value: float | None) -> str:
    return "     -" if value is None else f"{value:+6.2f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--alerts-only", action="store_true", help="only purchases that passed the alert filter"
    )
    parser.add_argument(
        "--cost-pct",
        type=float,
        default=DEFAULT_COST_PCT,
        help="assumed cost of each purchase and each sale, as a percentage of the price",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    try:
        client = AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2

    conn = db.connect(DB_PATH)
    signals: list[Signal] = load_signals(conn)
    if args.alerts_only:
        signals = [s for s in signals if s.status == "alert"]

    now = datetime.now(timezone.utc)
    complete_through = now - SIP_DELAY
    paths = {}
    for signal in signals:
        try:
            paths[signal.accession] = price_path(
                conn, client, signal.ticker, signal.accepted_at, signal.accepted_at + HORIZON, now
            )
        except AlpacaError as exc:
            print(f"No prices for {signal.ticker}: {exc}", file=sys.stderr)

    print(f"{len(signals)} purchases, data to {complete_through:%Y-%m-%d %H:%M} UTC")
    print("'entered' counts purchases with a trade in regular hours after the filing.")
    print(f"Returns are percentages after an assumed {args.cost_pct:g}% cost each way (bid-ask gap).")
    print("Positions still open are valued at their last price.\n")
    print(f"{'rule':<34}{'entered':>8}{'closed':>8}{'mean':>8}{'median':>8}{'wins':>6}")
    for rule in rule_grid(args.cost_pct):
        outcomes = [
            outcome
            for signal in signals
            if signal.accession in paths
            and (
                outcome := replay(paths[signal.accession], signal.accepted_at, rule, complete_through)
            )
        ]
        s = summarise(outcomes)
        print(
            f"{rule.label():<34}{s['entered']:>8}{s['closed']:>8}"
            f"{_pct(s['mean']):>8}{_pct(s['median']):>8}{s['wins']:>6}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

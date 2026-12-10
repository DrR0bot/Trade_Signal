"""Does buying after hours, on the evening of an insider filing, pay after costs?

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.evening_study

Needs the filing times and the after-hours minute prices first:
    python -m trade_signal.research.filing_times
    python -m trade_signal.research.minute_prices --evening

The pass rule was agreed before any after-hours price was downloaded and is recorded in
feasibility_evaluation.md, section 11. In short:
- Filings: the checks of the within-minutes rule; accepted between 16:00 and 19:30 Eastern
  on a trading day with a full session; the earliest per stock and day.
- Purchase at the open of the first after-hours minute that starts 5 or more minutes after
  acceptance and before 20:00 that evening. No such trade: not bought.
- Sale at the close of session 5; the next trading day is session 1.
- Result: the stock's return minus the return of small companies (IWM) from the minute of
  purchase to the same close, minus 0.7% for the round trip.
- Pass: the 2022 onwards mean is above zero with t of 2 or more, and the 2016 to 2021
  mean is above zero. Everything else this module reports is exploratory.
"""

from __future__ import annotations

import sqlite3
import sys

import numpy as np
import pandas as pd

from trade_signal.research.event_study import BENCHMARK, load_prices
from trade_signal.research.filing_times import filings_to_fetch
from trade_signal.research.history import HISTORY_DB
from trade_signal.research.intraday_study import ENTRY_DELAY_MINUTES, Benchmark, entry_index, passes, summarise
from trade_signal.research.minute_prices import EVENING_DIR, MINUTE_DIR, load_bars, load_benchmark, load_evening_events

COST_PCT = 0.7  # assumed round trip: 0.5% for the evening purchase, 0.2% for the sale
NEXT_OPEN_COST_PCT = 0.4  # a purchase at the next open, as in the within-minutes study
OTHER_COSTS = (0.0, 0.4, 1.0)  # exploratory
PRIMARY = "evening_hold_5"
BENCHMARK_WAIT = np.timedelta64(30, "m")  # the fund trades in about half the minutes of an evening


def filing_outcome(event, bars: dict[str, np.ndarray], benchmark: Benchmark, daily_close: pd.DataFrame) -> dict:
    """The evening purchase of one filing, in % above the benchmark before costs. Empty if never bought."""
    accepted = event.accepted.tz_localize(None).to_datetime64()
    times = bars["ts"]
    start = entry_index(times, accepted, ENTRY_DELAY_MINUTES)
    if start is None:
        return {}
    entry = float(bars["open"][start])
    fund = benchmark.open_from(times[start], within=BENCHMARK_WAIT)
    if np.isnan(fund):  # the fund did not trade for the rest of the evening: its last price before
        fund = benchmark.close_at(times[start])
    stock = daily_close.at[event.exit_day, event.symbol] / entry
    market = daily_close.at[event.exit_day, BENCHMARK] / fund
    return {
        "entry_time": pd.Timestamp(times[start], tz="UTC"),
        "entry_price": entry,
        "wait_minutes": float((times[start] - accepted) / np.timedelta64(1, "m")),
        "before_costs": 100 * (stock - market),
    }


def next_open(events: pd.DataFrame, prices: dict[str, pd.DataFrame]) -> np.ndarray:
    """The same filings bought at the next open instead: % above the benchmark after costs."""
    opens, closes = prices["open"], prices["close"].ffill()
    entry_row = opens.index.get_indexer(events["entry_day"])
    exit_row = opens.index.get_indexer(events["exit_day"])
    col = opens.columns.get_indexer(events["symbol"])
    bench = opens.columns.get_loc(BENCHMARK)
    stock = closes.to_numpy()[exit_row, col] / opens.to_numpy()[entry_row, col]
    market = closes.to_numpy()[exit_row, bench] / opens.to_numpy()[entry_row, bench]
    return 100 * (stock - market) - NEXT_OPEN_COST_PCT


def outcomes(events: pd.DataFrame, bars: pd.DataFrame, benchmark: Benchmark, prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per evening filing: the evening purchase where there was a trade, and the next open."""
    daily_close = prices["close"].ffill()
    bars = bars.sort_values(["accession", "ts"])
    bars = bars.assign(ts=bars["ts"].dt.tz_localize(None))
    by_filing = {
        accession: {"ts": group["ts"].to_numpy(), "open": group["open"].to_numpy(dtype=float)}
        for accession, group in bars.groupby("accession", sort=False)
    }
    rows = []
    for event in events.itertuples(index=False):
        found = by_filing.get(event.accession)
        result = filing_outcome(event, found, benchmark, daily_close) if found else {}
        rows.append({"accession": event.accession, "symbol": event.symbol, "accepted": event.accepted,
                     "value": event.value, "bought": bool(result), **result})
    columns = ["accession", "symbol", "accepted", "value", "bought", "entry_time", "entry_price", "wait_minutes", "before_costs"]
    table = pd.DataFrame(rows, columns=columns).assign(next_open=next_open(events, prices))
    table[PRIMARY] = table["before_costs"] - COST_PCT
    return table


# --- Report --------------------------------------------------------------------------


def print_report(table: pd.DataFrame) -> None:
    bought, missed = table[table["bought"]], table[~table["bought"]]
    print(f"{len(table):,} filings accepted between 16:00 and 19:30 Eastern on a full trading day;"
          f" {len(bought):,} ({100 * len(bought) / len(table):.1f}%) had an after-hours trade to buy at")
    print(f"Median wait from acceptance to the purchase: {bought['wait_minutes'].median():.0f} minutes")

    print("\nReturn above small companies (IWM), %, after costs. early = 2016 to 2021, late = 2022 onwards.")
    print(f"  {'measure':<62}{'period':<7}{'filings':>8}{'mean':>8}{'median':>8}{'% up':>7}{'t':>6}")
    tables = [(f"Bought that evening, {COST_PCT:g}% costs (the pass rule)", bought[PRIMARY], bought)]
    tables += [
        (f"  the same at {cost:g}% costs", bought["before_costs"] - cost, bought) for cost in OTHER_COSTS
    ]
    tables += [
        (f"The same filings at the next open, {NEXT_OPEN_COST_PCT:g}% costs", bought["next_open"], bought),
        ("No evening trade: bought at the next open", missed["next_open"], missed),
        ("All evening filings at the next open", table["next_open"], table),
    ]
    for label, values, source in tables:
        for period, row in summarise(values, source["accepted"]).items():
            print(f"  {label[:61]:<62}{period:<7}{row['filings']:>8,}{row['mean']:>8.2f}{row['median']:>8.2f}"
                  f"{row['pct_up']:>7.1f}{row['t']:>6.1f}")

    verdict = "PASS" if passes(summarise(bought[PRIMARY], bought["accepted"])) else "FAIL"
    print(f"\nPass rule (first measure only): {verdict}")


def missing_data(conn: sqlite3.Connection, events: pd.DataFrame) -> str | None:
    """Why the study cannot run yet, or None. A partial run would show results too early."""
    command = "python -m trade_signal.research.minute_prices --evening"
    without_time = len(filings_to_fetch(conn))
    if without_time:
        return f"{without_time:,} filings have no time yet. Run: python -m trade_signal.research.filing_times"
    if not (EVENING_DIR / "benchmark.pkl.gz").exists():
        return f"No after-hours benchmark minutes yet. Run: {command}"
    done_file = EVENING_DIR / "done_filings.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    without_prices = (~events["accession"].isin(done)).sum()
    if without_prices:
        return f"{without_prices:,} filings have no after-hours prices yet. Run: {command}"
    return None


def main() -> int:
    calendar = MINUTE_DIR / "calendar.pkl"
    if not calendar.exists():
        print("No trading calendar found. Run: python -m trade_signal.research.minute_prices --evening", file=sys.stderr)
        return 1
    prices = load_prices()
    conn = sqlite3.connect(HISTORY_DB)
    events = load_evening_events(conn, pd.read_pickle(calendar), prices)
    problem = missing_data(conn, events)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    table = outcomes(events, load_bars(EVENING_DIR), Benchmark(load_benchmark(EVENING_DIR)), prices)
    table.assign(accepted=table["accepted"].astype(str), entry_time=table["entry_time"].astype(str)).to_sql(
        "evening_outcomes", conn, if_exists="replace", index=False
    )
    conn.close()
    print_report(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())

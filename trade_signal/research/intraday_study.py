"""Does buying within minutes of an insider filing pay after costs?

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.intraday_study

Needs the filing times and the minute prices first:
    python -m trade_signal.research.filing_times
    python -m trade_signal.research.minute_prices

The pass rule was agreed before any result was computed and is recorded in
feasibility_evaluation.md, section 10. In short:
- Filings: $250,000 or more, not pre-planned, no offering mention, reported price within
  30% of the market, stock at $2 or more; accepted on a trading day between 09:30 and
  15:30 Eastern; the earliest per stock and day.
- Purchase at the open of the first minute that starts 5 or more minutes after acceptance.
- Sale at the close of session 5; the purchase day is session 1.
- Result: the stock's return minus the return of small companies (IWM) over the same
  minutes, minus 0.4% for the round trip.
- Pass: the 2022 onwards mean is above zero with t of 2 or more, and the 2016 to 2021
  mean is above zero. Everything else this module reports is exploratory.
"""

from __future__ import annotations

import sqlite3
import sys

import numpy as np
import pandas as pd

from trade_signal.research.event_study import BENCHMARK, LATE_FROM, load_prices
from trade_signal.research.filing_times import filings_to_fetch
from trade_signal.research.history import HISTORY_DB
from trade_signal.research.minute_prices import (
    MARKET,
    MINUTE_DIR,
    load_bars,
    load_benchmark,
    load_events,
)

COST_PCT = 0.4  # assumed cost of a round trip, in % of the amount traded
ENTRY_DELAY_MINUTES = 5  # the bot polls every 5 minutes
FAST_DELAY_MINUTES = 1
TRAILS = (3.0, 5.0, 8.0)
PRIMARY = "hold_5"
MIN_T = 2.0

# The "elevator" exit, exploratory, with settings fixed before it was run (2026-12-10):
# a hard stop below the purchase price; otherwise sell when the price drops from its high,
# but only at a profit. The first set is in %, the second in multiples of the stock's
# typical daily move (average absolute daily change over the 20 trading days before).
ELEVATOR = {"drop": 1.5, "min_profit": 0.5, "hard_stop": 2.0}
ELEVATOR_SCALED = {"drop": 0.5, "min_profit": 0.25, "hard_stop": 2.0}
TYPICAL_MOVE_DAYS = 20
SESSIONS = 5

MEASURES = {
    PRIMARY: "Buy after 5 min, sell at close of session 5 (the pass rule)",
    "same_day": "Buy after 5 min, sell at that day's close",
    "fast_hold_5": "Buy after 1 min, sell at close of session 5",
    **{f"trail_{trail:g}": f"Buy after 5 min, {trail:g}% trailing stop, else close of session 5" for trail in TRAILS},
    "elevator": "Elevator: 2% stop, sell 1.5% off the high if 0.5% up",
    "elevator_scaled": "Elevator scaled to the stock's typical daily move",
}


# --- One filing ----------------------------------------------------------------------


def entry_index(times: np.ndarray, accepted: np.datetime64, delay_minutes: int) -> int | None:
    """Position of the first bar that starts `delay_minutes` or more after acceptance."""
    position = int(np.searchsorted(times, accepted + np.timedelta64(delay_minutes, "m")))
    return position if position < len(times) else None


def trailing_exit(opens, highs, lows, start: int, trail_pct: float) -> tuple[int, float] | None:
    """Where a trailing stop placed at the purchase would have sold: (bar, price), or None.

    The stop sits `trail_pct` below the highest price since the purchase. Within one
    minute the order of high and low is unknown, so each bar is judged against the
    high reached before it. A stock that opens below its stop sells at that open.
    """
    peak = np.maximum.accumulate(np.concatenate(([opens[start]], highs[start:])))[:-1]
    stops = peak * (1 - trail_pct / 100)
    hit = lows[start:] <= stops
    if not hit.any():
        return None
    first = int(np.argmax(hit))
    return start + first, float(min(stops[first], opens[start + first]))


def elevator_exit(
    opens, highs, lows, start: int, drop_pct: float, min_profit_pct: float, hard_stop_pct: float
) -> tuple[int, float, str] | None:
    """Where the elevator exit would have sold: (bar, price, reason), or None.

    hard_stop: the price fell `hard_stop_pct` below the purchase price.
    elevator: the price fell `drop_pct` below its high since the purchase, and selling
    there still leaves `min_profit_pct` or more. A drop that would sell for less is ignored.
    As with the trailing stop, each bar is judged against the high reached before it,
    and a stock that opens below a trigger sells at that open. The hard stop goes first.
    """
    entry = opens[start]
    bar_opens, bar_lows = opens[start:], lows[start:]
    peak = np.maximum.accumulate(np.concatenate(([entry], highs[start:])))[:-1]
    stop = entry * (1 - hard_stop_pct / 100)
    trigger = peak * (1 - drop_pct / 100)
    sale = np.minimum(trigger, bar_opens)
    stopped = bar_lows <= stop
    lifted = (bar_lows <= trigger) & (sale >= entry * (1 + min_profit_pct / 100))
    hit = stopped | lifted
    if not hit.any():
        return None
    first = int(np.argmax(hit))
    if stopped[first]:
        return start + first, float(min(stop, bar_opens[first])), "hard_stop"
    return start + first, float(sale[first]), "elevator"


def typical_move_pct(daily_close: pd.DataFrame, symbol: str, day: str, days: int = TYPICAL_MOVE_DAYS) -> float:
    """Average absolute daily change, in %, over the `days` trading days before `day`. NaN if too short."""
    row = daily_close.index.get_loc(day)
    if row < days + 1:
        return np.nan
    closes = daily_close[symbol].iloc[row - days - 1 : row]
    return float(100 * closes.pct_change().abs().mean())


class Benchmark:
    """Minute prices of the benchmark fund, looked up by time."""

    def __init__(self, bars: pd.DataFrame) -> None:
        self._times = bars["ts"].dt.tz_localize(None).to_numpy()
        self._opens = bars["open"].to_numpy(dtype=float)
        self._closes = bars["close"].to_numpy(dtype=float)

    def open_from(self, moment: np.datetime64, within: np.timedelta64 | None = None) -> float:
        """The open of the first minute at or after `moment`; NaN if that is more than `within` later."""
        position = int(np.searchsorted(self._times, moment))
        if position == len(self._times):
            return np.nan
        if within is not None and self._times[position] - moment > within:
            return np.nan
        return self._opens[position]

    def close_at(self, moment: np.datetime64) -> float:
        """The close of the last minute at or before `moment`."""
        position = int(np.searchsorted(self._times, moment, side="right")) - 1
        return self._closes[position] if position >= 0 else np.nan


def _excess(exit_price, entry_price, bench_exit, bench_entry) -> float:
    return 100 * (exit_price / entry_price - bench_exit / bench_entry) - COST_PCT


def filing_outcome(event, bars: dict[str, np.ndarray], benchmark: Benchmark, daily_close: pd.DataFrame) -> dict:
    """Every measure for one filing, in % above the benchmark after costs. Empty if never bought."""
    accepted = event.accepted.tz_localize(None).to_datetime64()
    times, opens = bars["ts"], bars["open"]
    start = entry_index(times, accepted, ENTRY_DELAY_MINUTES)
    if start is None:
        return {}

    def sold_at_close(day: str, first: int) -> float:
        stock, bench = daily_close.at[day, event.symbol], daily_close.at[day, BENCHMARK]
        return _excess(stock, opens[first], bench, benchmark.open_from(times[first]))

    result = {
        "entry_time": pd.Timestamp(times[start], tz="UTC"),
        "entry_price": float(opens[start]),
        "wait_minutes": float((times[start] - accepted) / np.timedelta64(1, "m")),
        PRIMARY: sold_at_close(event.exit_day, start),
        "same_day": sold_at_close(event.entry_day, start),
    }
    fast = entry_index(times, accepted, FAST_DELAY_MINUTES)
    result["fast_hold_5"] = sold_at_close(event.exit_day, fast)

    bench_entry = benchmark.open_from(times[start])
    for trail in TRAILS:
        sale = trailing_exit(opens, bars["high"], bars["low"], start, trail)
        if sale is None:
            result[f"trail_{trail:g}"] = result[PRIMARY]
        else:
            bar, price = sale
            result[f"trail_{trail:g}"] = _excess(price, opens[start], benchmark.close_at(times[bar]), bench_entry)
        result[f"stopped_{trail:g}"] = sale is not None

    move = typical_move_pct(daily_close, event.symbol, event.entry_day)
    scaled = {name: multiple * move for name, multiple in ELEVATOR_SCALED.items()}
    scaled["drop"] = min(max(scaled["drop"], 0.1), 5.0)  # the limits of the original
    for name, settings in (("elevator", ELEVATOR), ("elevator_scaled", scaled)):
        if np.isnan(settings["hard_stop"]):  # too little price history to scale by
            continue
        sale = elevator_exit(
            opens, bars["high"], bars["low"], start,
            settings["drop"], settings["min_profit"], settings["hard_stop"],
        )
        if sale is None:
            result[name], result[f"{name}_sold_by"], result[f"{name}_sessions"] = result[PRIMARY], "time_limit", SESSIONS
        else:
            bar, price, reason = sale
            result[name] = _excess(price, opens[start], benchmark.close_at(times[bar]), bench_entry)
            result[f"{name}_sold_by"] = reason
            result[f"{name}_sessions"] = len(np.unique(times[start : bar + 1].astype("datetime64[D]")))
    return result


# --- All filings ---------------------------------------------------------------------


def outcomes(events: pd.DataFrame, bars: pd.DataFrame, benchmark: Benchmark, daily_close: pd.DataFrame) -> pd.DataFrame:
    """One row per filing in the pass rule's window, with every measure."""
    bars = bars.sort_values(["accession", "ts"])
    bars = bars.assign(ts=bars["ts"].dt.tz_localize(None))
    by_filing = {
        accession: {"ts": group["ts"].to_numpy(), **{name: group[name].to_numpy(dtype=float) for name in ("open", "high", "low")}}
        for accession, group in bars.groupby("accession", sort=False)
    }
    rows = []
    for event in events[events["window"] == MARKET].itertuples(index=False):
        found = by_filing.get(event.accession)
        result = filing_outcome(event, found, benchmark, daily_close) if found else {}
        rows.append({"accession": event.accession, "symbol": event.symbol, "accepted": event.accepted,
                     "value": event.value, "bought": bool(result), **result})
    return pd.DataFrame(rows)


def next_open_outcomes(events: pd.DataFrame, prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Filings accepted outside the window: bought at the next open, sold at the close of session 5.

    Uses daily prices only. One row per stock and purchase day.
    """
    outside = events[events["window"] != MARKET].drop_duplicates(["symbol", "entry_day"])
    opens, closes = prices["open"], prices["close"].ffill()
    entry_row = opens.index.get_indexer(outside["entry_day"])
    exit_row = opens.index.get_indexer(outside["exit_day"])
    col = opens.columns.get_indexer(outside["symbol"])
    bench = opens.columns.get_loc(BENCHMARK)
    stock = closes.to_numpy()[exit_row, col] / opens.to_numpy()[entry_row, col]
    market = closes.to_numpy()[exit_row, bench] / opens.to_numpy()[entry_row, bench]
    result = outside[["accession", "accepted"]].reset_index(drop=True)
    return result.assign(next_open=100 * (stock - market) - COST_PCT)


# --- Report --------------------------------------------------------------------------


def summarise(values: pd.Series, accepted: pd.Series) -> dict:
    """Average of one measure. Extremes are capped at the 1st and 99th percentile of all
    filings; t tests the mean against zero using monthly averages, because filings in
    the same month move together."""
    values = values.dropna()
    low, high = values.quantile([0.01, 0.99])
    capped = values.clip(low, high)
    late = (accepted.loc[values.index].dt.strftime("%Y-%m-%d") >= LATE_FROM).to_numpy()
    month = accepted.loc[values.index].dt.strftime("%Y-%m")
    rows = {}
    for period, mask in (("early", ~late), ("late", late)):
        part = capped[mask]
        monthly = part.groupby(month[mask]).mean()
        spread = monthly.std(ddof=1)
        rows[period] = {
            "filings": len(part),
            "mean": part.mean(),
            "median": values[mask].median(),
            "pct_up": 100 * (values[mask] > 0).mean() if len(part) else np.nan,
            "t": monthly.mean() / (spread / np.sqrt(len(monthly))) if len(monthly) > 2 and spread > 0 else np.nan,
        }
    return rows


def passes(summary: dict) -> bool:
    """The pass rule, applied to the summary of the primary measure."""
    early, late = summary["early"], summary["late"]
    return bool(late["mean"] > 0 and late["t"] >= MIN_T and early["mean"] > 0)


def print_report(market: pd.DataFrame, outside: pd.DataFrame) -> None:
    bought = market[market["bought"]]
    print(f"{len(market):,} filings accepted between 09:30 and 15:30 Eastern; {len(bought):,} had a trade to buy at")
    late_trade = (bought["wait_minutes"] > ENTRY_DELAY_MINUTES + 30).mean()
    print(f"First trade more than 30 minutes after the 5-minute mark: {100 * late_trade:.1f}% of them")
    for trail in TRAILS:
        print(f"Sold by the {trail:g}% trailing stop: {100 * bought[f'stopped_{trail:g}'].astype(float).mean():.1f}%")
    for name in ("elevator", "elevator_scaled"):
        sold_by = bought[f"{name}_sold_by"].value_counts(normalize=True)
        shares = ", ".join(f"{reason} {100 * share:.1f}%" for reason, share in sold_by.items())
        print(f"{MEASURES[name]}: {shares}; held {bought[f'{name}_sessions'].mean():.1f} sessions on average")

    print("\nReturn above small companies (IWM), %, after 0.4% costs. early = 2016 to 2021, late = 2022 onwards.")
    print(f"  {'measure':<62}{'period':<7}{'filings':>8}{'mean':>8}{'median':>8}{'% up':>7}{'t':>6}")
    tables = [(label, bought[name], bought["accepted"]) for name, label in MEASURES.items()]
    tables.append(("Accepted outside the window: buy at next open, sell at close of session 5",
                   outside["next_open"], outside["accepted"]))
    for label, values, accepted in tables:
        for period, row in summarise(values, accepted).items():
            print(f"  {label[:61]:<62}{period:<7}{row['filings']:>8,}{row['mean']:>8.2f}{row['median']:>8.2f}"
                  f"{row['pct_up']:>7.1f}{row['t']:>6.1f}")

    verdict = "PASS" if passes(summarise(bought[PRIMARY], bought["accepted"])) else "FAIL"
    print(f"\nPass rule (first measure only): {verdict}")


def missing_data(conn: sqlite3.Connection, events: pd.DataFrame) -> str | None:
    """Why the study cannot run yet, or None. A partial run would show results too early."""
    without_time = len(filings_to_fetch(conn))
    if without_time:
        return f"{without_time:,} filings have no time yet. Run: python -m trade_signal.research.filing_times"
    done_file = MINUTE_DIR / "done_filings.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    without_prices = (~events.loc[events["window"] == MARKET, "accession"].isin(done)).sum()
    if without_prices:
        return f"{without_prices:,} filings have no minute prices yet. Run: python -m trade_signal.research.minute_prices"
    return None


def main() -> int:
    calendar = MINUTE_DIR / "calendar.pkl"
    if not calendar.exists():
        print("No minute prices found. Run: python -m trade_signal.research.minute_prices", file=sys.stderr)
        return 1
    prices = load_prices()
    conn = sqlite3.connect(HISTORY_DB)
    events = load_events(conn, pd.read_pickle(calendar), prices)
    problem = missing_data(conn, events)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    market = outcomes(events, load_bars(), Benchmark(load_benchmark()), prices["close"].ffill())
    outside = next_open_outcomes(events, prices)
    market.assign(accepted=market["accepted"].astype(str), entry_time=market["entry_time"].astype(str)).to_sql(
        "intraday_outcomes", conn, if_exists="replace", index=False
    )
    conn.close()
    print_report(market, outside)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Measure what happened to a stock after insiders reported buying it, 2016 onwards.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.event_study

Method
- One event per stock and filing day: all purchase filings for that stock that day.
- Purchase at the open of the first trading day after the filing day. (The SEC history
  gives the day of a filing, not the time, so a same-day purchase cannot be tested.)
- Sale at the close 1, 5, 20 and 60 trading days later; the purchase day counts as day 1.
- Result: the stock's return minus the return of small US companies (IWM) over the
  same days, before trading costs.
- Features are judged on two periods: early (2016 to 2021) and late (2022 onwards).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from trade_signal.research.daily_prices import BARS_DIR, clean_symbol
from trade_signal.research.history import HISTORY_DB
from trade_signal.scoring.insider_filter import PRICE_TOLERANCE

HORIZONS = (1, 5, 20, 60)
BENCHMARK = "IWM"
LATE_FROM = "2022-01-01"
CLUSTER_DAYS = 30
MIN_PRICE = 2.0  # cheaper stocks are left out: their bid-ask gaps are too wide to trade
ROLE_ORDER = ["officer", "director", "ten_percent_only", "other"]


# --- Features of a filing ------------------------------------------------------------


def role_of(is_officer, is_director, is_ten_percent) -> str:
    if is_officer:
        return "officer"
    if is_director:
        return "director"
    return "ten_percent_only" if is_ten_percent else "other"


def trader_type(months_by_year: dict[int, set[int]], year: int) -> str:
    """Routine or opportunistic, as in Cohen, Malloy and Pomorski.

    An insider who traded in each of the three previous years is 'routine' if one
    calendar month had a trade in all three, and 'opportunistic' otherwise. Anyone
    without three years of trading is 'unclassified'.
    """
    past = [months_by_year.get(year - back, set()) for back in (1, 2, 3)]
    if not all(past):
        return "unclassified"
    return "routine" if past[0] & past[1] & past[2] else "opportunistic"


def filing_trader_type(owner_ciks: str, year: int, history: dict[str, dict[int, set[int]]]) -> str:
    kinds = {trader_type(history.get(cik, {}), year) for cik in owner_ciks.split(",") if cik}
    for kind in ("opportunistic", "routine"):
        if kind in kinds:
            return kind
    return "unclassified"


def owner_history(owner_months: pd.DataFrame) -> dict[str, dict[int, set[int]]]:
    history: dict[str, dict[int, set[int]]] = {}
    for cik, year, month in owner_months.itertuples(index=False):
        history.setdefault(cik, {}).setdefault(int(year), set()).add(int(month))
    return history


def buyers_in_window(filings: pd.DataFrame, days: int = CLUSTER_DAYS) -> pd.Series:
    """For each filing: distinct insiders who reported buying that stock in the last `days` days."""
    counts = pd.Series(1, index=filings.index)
    for _symbol, group in filings.groupby("symbol", sort=False):
        group = group.sort_values("filing_day")
        dates = group["filing_day"].to_numpy()
        owners = [set(text.split(",")) for text in group["owner_ciks"].fillna("")]
        start = 0
        for position in range(len(group)):
            while dates[position] - dates[start] > np.timedelta64(days, "D"):
                start += 1
            seen = set().union(*owners[start : position + 1]) - {""}
            counts.loc[group.index[position]] = max(len(seen), 1)
    return counts


# --- Prices --------------------------------------------------------------------------


def load_prices(folder: Path = BARS_DIR) -> dict[str, pd.DataFrame]:
    """Tables of open, close and raw_close: one row per trading day, one column per stock."""
    wide: dict[str, list[pd.DataFrame]] = {"open": [], "close": [], "raw_close": []}
    for path in sorted(folder.glob("bars_*.pkl.gz")):
        frame = pd.read_pickle(path)
        for field in wide:
            wide[field].append(frame.pivot(index="date", columns="symbol", values=field))
    if not wide["open"]:
        raise SystemExit("No prices found. Run: python -m trade_signal.research.daily_prices")
    tables = {field: pd.concat(parts, axis=1).sort_index() for field, parts in wide.items()}
    days = tables["close"][BENCHMARK].dropna().index  # trading days
    return {field: table.reindex(days) for field, table in tables.items()}


def forward_returns(events: pd.DataFrame, prices: dict[str, pd.DataFrame], benchmark: str = BENCHMARK) -> pd.DataFrame:
    """Add entry_price and, for each horizon, the return above the benchmark (in %)."""
    days = prices["open"].index.to_numpy()
    columns = {symbol: number for number, symbol in enumerate(prices["open"].columns)}
    opens = prices["open"].to_numpy()
    closes = prices["close"].ffill().to_numpy()  # a stock with no trade keeps its last price
    bench = columns[benchmark]

    entry_row = np.searchsorted(days, events["filing_date"].to_numpy(), side="right")
    column = events["symbol"].map(columns).to_numpy()
    usable = entry_row < len(days)
    entry = np.full(len(events), np.nan)
    bench_entry = np.full(len(events), np.nan)
    entry[usable] = opens[entry_row[usable], column[usable]]
    bench_entry[usable] = opens[entry_row[usable], bench]

    result = events.copy()
    result["entry_price"] = entry
    for horizon in HORIZONS:
        exit_row = entry_row + horizon - 1
        known = exit_row < len(days)
        stock = np.full(len(events), np.nan)
        market = np.full(len(events), np.nan)
        stock[known] = closes[exit_row[known], column[known]] / entry[known] - 1
        market[known] = closes[exit_row[known], bench] / bench_entry[known] - 1
        result[f"excess_{horizon}"] = 100 * (stock - market)
    return result


# --- Events --------------------------------------------------------------------------


def reported_price_matches(filings: pd.DataFrame, raw_close: pd.DataFrame) -> np.ndarray:
    """True where the reported price is within 30% of the market close on the trade day.

    This removes preferred shares, typing errors, private deals, and tickers later
    reused by another company. Filings need columns symbol, last_trade_date, avg_price.
    """
    row = raw_close.index.get_indexer(filings["last_trade_date"])
    col = raw_close.columns.get_indexer(filings["symbol"])
    market = np.where(row >= 0, raw_close.to_numpy()[np.maximum(row, 0), col], np.nan)
    ratio = filings["avg_price"].to_numpy() / market
    return (ratio > 1 - PRICE_TOLERANCE) & (ratio < 1 + PRICE_TOLERANCE)


def build_events(filings: pd.DataFrame, owner_months: pd.DataFrame, prices: dict[str, pd.DataFrame]):
    """Clean the filings, add features, and merge them into one event per stock and day.

    Returns the events and a list of (step, filings left) describing the cleaning.
    """
    steps = [("purchase filings since 2016", len(filings))]
    filings = filings.assign(symbol=filings["ticker"].map(clean_symbol))
    filings = filings[filings["symbol"].isin(prices["close"].columns)].copy()
    steps.append(("with a ticker that has prices", len(filings)))

    filings = filings[reported_price_matches(filings, prices["raw_close"])].copy()
    steps.append(("reported price within 30% of the market close", len(filings)))

    history = owner_history(owner_months)
    filings["filing_day"] = pd.to_datetime(filings["filing_date"])
    filings["role"] = [
        role_of(o, d, t) for o, d, t in zip(filings["is_officer"], filings["is_director"], filings["is_ten_percent"])
    ]
    filings["role_rank"] = filings["role"].map(ROLE_ORDER.index)
    filings["trader"] = [
        filing_trader_type(ciks or "", day.year, history)
        for ciks, day in zip(filings["owner_ciks"], filings["filing_day"])
    ]
    filings["opportunistic"] = filings["trader"] == "opportunistic"
    filings["routine"] = filings["trader"] == "routine"
    filings["delay_days"] = (filings["filing_day"] - pd.to_datetime(filings["last_trade_date"])).dt.days
    before = filings["owned_after"] - filings["shares"]
    filings["stake_increase_pct"] = np.where(before > 0, 100 * filings["shares"] / before, np.nan)
    filings["buyers_30d"] = buyers_in_window(filings)

    events = (
        filings.groupby(["symbol", "filing_date"])
        .agg(
            issuer_name=("issuer_name", "first"),
            value=("value", "sum"),
            n_filings=("accession", "size"),
            buyers_30d=("buyers_30d", "max"),
            role_rank=("role_rank", "min"),
            is_10b5_1=("is_10b5_1", "max"),
            mentions_offering=("mentions_offering", "max"),
            opportunistic=("opportunistic", "any"),
            routine=("routine", "any"),
            delay_days=("delay_days", "min"),
            stake_increase_pct=("stake_increase_pct", "max"),
        )
        .reset_index()
    )
    events["role"] = events["role_rank"].map(lambda rank: ROLE_ORDER[rank])
    events["trader"] = np.select(
        [events["opportunistic"], events["routine"]], ["opportunistic", "routine"], "unclassified"
    )
    steps.append(("events (one per stock and filing day)", len(events)))

    events = forward_returns(events, prices)
    events = events[events["entry_price"] >= MIN_PRICE]
    steps.append((f"with a purchase price of ${MIN_PRICE:g} or more the next day", len(events)))
    return events.drop(columns=["role_rank", "opportunistic", "routine"]), steps


# --- Report --------------------------------------------------------------------------


def summarise(events: pd.DataFrame) -> dict:
    """Average result of a group of events.

    Means cap each return at the 1st and 99th percentile of all events, so a few
    extreme stocks do not decide the answer. 't' tests the 20-day mean against zero
    using monthly averages, because events in the same month move together.
    """
    row: dict = {"events": len(events)}
    for horizon in HORIZONS:
        row[f"mean_{horizon}"] = events[f"capped_{horizon}"].mean()
    row["median_20"] = events["excess_20"].median()
    row["win_20"] = 100 * (events["excess_20"] > 0).mean()
    monthly = events.groupby(events["filing_date"].str[:7])["capped_20"].mean().dropna()
    spread = monthly.std(ddof=1)
    row["t_20"] = monthly.mean() / (spread / np.sqrt(len(monthly))) if len(monthly) > 2 and spread > 0 else np.nan
    return row


def add_capped(events: pd.DataFrame) -> pd.DataFrame:
    events = events.copy()
    for horizon in HORIZONS:
        low, high = events[f"excess_{horizon}"].quantile([0.01, 0.99])
        events[f"capped_{horizon}"] = events[f"excess_{horizon}"].clip(low, high)
    return events


def groupings(events: pd.DataFrame) -> dict[str, pd.Series]:
    """The ways of splitting events that the study compares."""
    stake = events["stake_increase_pct"]
    return {
        "All purchases": pd.Series("all", index=events.index),
        "Filter from the post ($250K or more, not pre-planned)": np.where(
            (events["value"] >= 250_000) & (events["is_10b5_1"] == 0), "passes", "fails"
        ),
        "Role of the buyer": events["role"],
        "Insiders buying that stock within 30 days": pd.cut(
            events["buyers_30d"], [0, 1, 2, np.inf], labels=["1", "2", "3 or more"]
        ),
        "Trader type": events["trader"],
        "Size of purchase": pd.cut(
            events["value"],
            [0, 25_000, 100_000, 250_000, 1_000_000, np.inf],
            labels=["under $25K", "$25K to $100K", "$100K to $250K", "$250K to $1M", "$1M or more"],
            right=False,
        ),
        "Increase in the buyer's stake": pd.cut(
            stake, [0, 1, 10, 50, np.inf], labels=["under 1%", "1% to 10%", "10% to 50%", "50% or more"], right=False
        ).astype(object).where(stake.notna(), "unknown"),
        "Days from trade to filing": pd.cut(
            events["delay_days"], [-np.inf, 2, 4, np.inf], labels=["0 to 2", "3 to 4", "5 or more"]
        ),
        "Footnote mentions an offering": np.where(events["mentions_offering"] == 1, "yes", "no"),
    }


def report(events: pd.DataFrame) -> pd.DataFrame:
    events = add_capped(events)
    late = events["filing_date"] >= LATE_FROM
    rows = []
    for title, labels in groupings(events).items():
        labels = pd.Series(labels, index=events.index)
        for label in pd.unique(labels.dropna()):
            chosen = labels == label
            for period, mask in (("early", ~late), ("late", late)):
                rows.append({"grouping": title, "group": str(label), "period": period, **summarise(events[chosen & mask])})
    return pd.DataFrame(rows)


def print_report(table: pd.DataFrame) -> None:
    print(
        "Return above small-company index (IWM), %, before costs. early = 2016 to 2021, late = 2022 onwards.\n"
        "mean = average with extremes capped; t = strength of the 20-day mean (above 2 is unlikely to be chance)."
    )
    for title, part in table.groupby("grouping", sort=False):
        print(f"\n{title}")
        print(f"  {'group':<16}{'period':<7}{'events':>8}{'1 day':>8}{'5 days':>8}{'20 days':>8}{'60 days':>8}{'median 20':>10}{'% up 20':>8}{'t':>6}")
        for row in part.sort_values(["group", "period"]).itertuples():
            print(
                f"  {row.group:<16}{row.period:<7}{row.events:>8,}{row.mean_1:>8.2f}{row.mean_5:>8.2f}"
                f"{row.mean_20:>8.2f}{row.mean_60:>8.2f}{row.median_20:>10.2f}{row.win_20:>8.1f}{row.t_20:>6.1f}"
            )


def main() -> int:
    conn = sqlite3.connect(HISTORY_DB)
    filings = pd.read_sql("SELECT * FROM purchase_filings WHERE filing_date >= '2015-12-01'", conn)
    owner_months = pd.read_sql("SELECT owner_cik, year, month FROM owner_months", conn)
    prices = load_prices()
    events, steps = build_events(filings, owner_months, prices)
    events = events[events["filing_date"] >= "2016-01-01"]
    for step, count in steps:
        print(f"{count:>9,}  {step}")
    print(f"{len(events):>9,}  events from 2016 used in the study\n")
    events.to_sql("events", conn, if_exists="replace", index=False)
    conn.close()
    print_report(report(events))
    return 0


if __name__ == "__main__":
    sys.exit(main())

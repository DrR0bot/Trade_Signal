"""Do House members' stock purchases rise after the report is public? Pass rule agreed 2026-12-10.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.house_history   (once: reports since 2016)
    python -m trade_signal.research.house_study

The rule, fixed before any return was computed:
- Reports: electronic transaction reports filed from 2016 to October 2026.
- Trades: purchases of a stock with a ticker whose range starts at $15,001 or more. A stock
  is asset type ST in any letter case or, in older reports that give no type, a ticker with
  no option words (call, put, option) in the description. Options are left out.
- Events: one per report and stock. Bought at the open of the first trading day after the
  report's filing date.
- Measure: the 20-day return above SPY minus 0.2% for the round trip. Means cap returns at
  the 1st and 99th percentile; t comes from monthly means.
- Pass: the 2022 to 2026 mean is above zero with t >= 2, and the 2016 to 2021 mean is also
  above zero. Anything else is a fail. Everything after the verdict is exploratory.
"""

from __future__ import annotations

import re
import sqlite3
import sys

import numpy as np
import pandas as pd

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError
from trade_signal.config import load_settings
from trade_signal.research import daily_prices
from trade_signal.research.daily_prices import clean_symbol
from trade_signal.research.event_study import LATE_FROM, add_capped, forward_returns, load_prices, summarise
from trade_signal.research.history import HISTORY_DB
from trade_signal.scoring.house_filter import DEFAULT_MIN_USD

FIRST_FILING, LAST_FILING = "2016-01-01", "2026-10-31"
BENCHMARK = "SPY"
COST_PCT = 0.2
OTHER_COST_PCT = 0.4
LATE_REPORT_DAYS = 45
RECORD_KNOWN_AFTER_DAYS = 35
MIN_RECORD = 2
AMOUNT_BANDS = [15_001, 50_001, 100_001, 250_001]
_CODE = re.compile(r"\[([A-Za-z]{2})\]")
_OPTION_WORDS = re.compile(r"\b(?:call|put|option)s?\b", re.IGNORECASE)
_CALL = re.compile(r"\bcalls?\b", re.IGNORECASE)


def asset_code(asset_type: str, asset: str) -> str:
    """The Clerk's asset code, also when written in odd letter case inside the description."""
    if asset_type:
        return asset_type.upper()
    found = _CODE.search(asset or "")
    return found.group(1).upper() if found else ""


def is_stock(asset_type: str, asset: str) -> bool:
    code = asset_code(asset_type, asset)
    if code:
        return code == "ST"
    return not _OPTION_WORDS.search(asset or "")


def is_call(asset_type: str, asset: str) -> bool:
    code = asset_code(asset_type, asset)
    return (code == "OP" or (not code and bool(_OPTION_WORDS.search(asset or "")))) and bool(_CALL.search(asset or ""))


def qualifying(trades: pd.DataFrame, chooser=is_stock) -> pd.DataFrame:
    """Purchases with a usable ticker, $15,001 or more, filed in the study's dates, chosen by asset."""
    chosen = trades[
        (trades["kind"] == "P")
        & (trades["amount_low"] >= DEFAULT_MIN_USD)
        & trades["filing_date"].between(FIRST_FILING, LAST_FILING)
    ].copy()
    chosen = chosen[[chooser(t or "", a or "") for t, a in zip(chosen["asset_type"], chosen["asset"])]]
    chosen["symbol"] = chosen["ticker"].map(clean_symbol)
    return chosen[chosen["symbol"].notna()]


def to_events(trades: pd.DataFrame) -> pd.DataFrame:
    """One event per report and stock."""
    return (
        trades.groupby(["doc_id", "symbol"])
        .agg(name=("name", "first"), filing_date=("filing_date", "first"), trade_date=("trade_date", "min"),
             amount_low=("amount_low", "sum"), n_trades=("row", "size"))
        .reset_index()
    )


def with_returns(events: pd.DataFrame, prices: dict, benchmark: str = BENCHMARK, entry_column: str = "filing_date") -> pd.DataFrame:
    """Returns from the open after `entry_column`; events without an entry price are dropped."""
    timed = events.assign(filing_date=events[entry_column])
    timed = timed[timed["symbol"].isin(prices["open"].columns) & timed["filing_date"].notna()]
    result = forward_returns(timed, prices, benchmark).dropna(subset=["entry_price", "excess_20"])
    result["filing_date"] = events.loc[result.index, "filing_date"]  # periods and months follow the report
    return add_capped(result)


def after_costs(events: pd.DataFrame, cost: float = COST_PCT) -> pd.DataFrame:
    return events.assign(**{c: events[c] - cost for c in ("capped_5", "capped_20", "capped_60", "excess_20")})


def record_groups(events: pd.DataFrame) -> pd.Series:
    """The member's earlier events filed 35 or more days before: 'gained', 'lost' or 'fewer than 2 known'."""
    labels = pd.Series("fewer than 2 known", index=events.index)
    for _name, group in events.sort_values("filing_date").groupby("name"):
        days = pd.to_datetime(group["filing_date"]).to_numpy()
        results = group["capped_20"].to_numpy()
        for i, idx in enumerate(group.index):
            known = days <= days[i] - np.timedelta64(RECORD_KNOWN_AFTER_DAYS, "D")
            if known.sum() >= MIN_RECORD:
                labels[idx] = "gained" if results[known].mean() > 0 else "lost"
    return labels


def periods(events: pd.DataFrame) -> list[tuple[str, pd.DataFrame]]:
    late = events["filing_date"] >= LATE_FROM
    return [("2016 to 2021", events[~late]), ("2022 to 2026", events[late])]


def print_row(label: str, row: dict) -> None:
    print(f"  {label:<38}{row['events']:>7,}{row['mean_20']:>9.2f}{row['median_20']:>8.2f}{row['win_20']:>7.1f}{row['t_20']:>6.1f}{row['mean_5']:>8.2f}{row['mean_60']:>9.2f}")


def print_split(title: str, events: pd.DataFrame, column: str | None = None) -> None:
    print(f"\n{title}")
    print(f"  {'group':<38}{'events':>7}{'mean 20':>9}{'median':>8}{'% up':>7}{'t':>6}{'mean 5':>8}{'mean 60':>9}")
    for period, part in periods(events):
        if column is None:
            print_row(period, summarise(part))
            continue
        for label in sorted(part[column].dropna().unique()):
            print_row(f"{period}: {label}", summarise(part[part[column] == label]))


def ensure_prices(symbols: set[str]) -> None:
    done_file = daily_prices.BARS_DIR / "done_symbols.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    missing = sorted(symbols - done)
    if not missing:
        return
    settings = load_settings()
    try:
        client = AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)
    except AlpacaError as exc:
        raise SystemExit(str(exc))
    daily_prices.download(client, missing)


def main() -> int:
    conn = sqlite3.connect(HISTORY_DB)
    trades = pd.read_sql(
        "SELECT t.*, r.name, r.filing_date FROM house_history_trades t JOIN house_history_reports r USING (doc_id)", conn
    )
    conn.close()
    stocks = qualifying(trades)
    calls = qualifying(trades, is_call)
    ensure_prices(set(stocks["symbol"]) | set(calls["symbol"]))
    prices = load_prices()

    events = to_events(stocks)
    measured = with_returns(events, prices)
    costed = after_costs(measured)
    print(f"Qualifying stock purchases: {len(stocks):,} rows in {events['doc_id'].nunique():,} reports; "
          f"{len(events):,} events, {len(measured):,} with prices.")
    print("Return above large companies (SPY), %, after 0.2% costs. Bought at the open after the filing date.")

    print("\n=== Pass rule ===")
    print_split("All qualifying purchases", costed)
    early, late = (summarise(part) for _, part in periods(costed))
    conditions = {
        "2022 to 2026 mean above zero": late["mean_20"] > 0,
        "2022 to 2026 t of 2 or more": bool(late["t_20"] >= 2),
        "2016 to 2021 mean above zero": early["mean_20"] > 0,
    }
    for name, met in conditions.items():
        print(f"    {name}: {'met' if met else 'not met'}")
    print(f"  Result: {'PASS' if all(conditions.values()) else 'FAIL'}")

    print("\n--- Exploratory: cannot change the verdict ---")
    at_trade = after_costs(with_returns(events, prices, entry_column="trade_date"))
    print_split("Bought the day after the trade (not possible in practice: shows whether members have an edge at all)", at_trade)
    print_split("Above small companies (IWM) instead of SPY", after_costs(with_returns(events, prices, benchmark="IWM")))
    print_split(f"At {OTHER_COST_PCT}% costs", after_costs(measured, OTHER_COST_PCT))

    costed = costed.assign(
        band=pd.cut(costed["amount_low"], AMOUNT_BANDS + [np.inf], right=False,
                    labels=["$15K-50K", "$50K-100K", "$100K-250K", "$250K or more"]).astype(str),
        report=np.where(
            (pd.to_datetime(costed["filing_date"]) - pd.to_datetime(costed["trade_date"], errors="coerce")).dt.days > LATE_REPORT_DAYS,
            "filed after 45 days", "filed within 45 days"),
    )
    costed["record"] = record_groups(costed)
    print_split("By the lower end of the amount (summed per event)", costed, "band")
    print_split("Reports filed after the 45-day limit", costed, "report")
    print_split("Member's earlier record (events filed 35 or more days before)", costed, "record")
    call_events = after_costs(with_returns(to_events(calls), prices))
    print_split(f"Call option purchases, measured on the stock ({len(calls):,} rows)", call_events)
    delay = (pd.to_datetime(measured["filing_date"]) - pd.to_datetime(measured["trade_date"], errors="coerce")).dt.days
    print(f"\nDays from trade to filing: median {delay.median():.0f}, 75th percentile {delay.quantile(0.75):.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

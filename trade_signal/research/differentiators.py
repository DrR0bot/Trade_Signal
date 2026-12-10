"""Four differentiators from published work, tested on the daily event study. Exploratory.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.differentiators

Same events and method as trade_signal.research.event_study: buy at the open after the
filing day, return above small companies (IWM), before costs. The definitions below were
fixed on 2026-12-10, before the first run:

1. Past record: the buyer's earlier purchases, one per stock and calendar month, filed 35
   or more days before (so their 20-day result was known). 'gained' if there are two or
   more and their average 20-day result is above zero, 'lost' if two or more and not.
2. Price fall: the stock's change over the 60 trading days up to the filing day, in three
   bands; and whether it closed within 10% of its lowest close of the last 250 trading days.
3. Title: chief executive, finance chief, other officer, or not an officer.
4. Silence: the buyer's previous purchase filing for the same company (records from 2012)
   was more than 365 days before, within 365 days, or there is none.

A differentiator 'holds' if its group's 20-day mean is above zero and above the mean of
all other events, in both periods. With this many groups some will hold by chance, and
the late period has been looked at before, so a group that holds is a candidate only.
"""

from __future__ import annotations

import re
import sqlite3
import sys

import numpy as np
import pandas as pd

from trade_signal.research.daily_prices import clean_symbol
from trade_signal.research.event_study import (
    LATE_FROM,
    add_capped,
    build_events,
    load_prices,
    reported_price_matches,
    summarise,
)
from trade_signal.research.history import HISTORY_DB
from trade_signal.scoring.insider_filter import DEFAULT_MIN_USD

RECORD_KNOWN_AFTER_DAYS = 35  # calendar days until a 20-trading-day result is known
MIN_RECORD = 2
FALL_DAYS = 60
BIG_FALL_PCT = -20.0
LOW_DAYS = 250
NEAR_LOW = 1.10
SILENCE_DAYS = 365

CHIEF_EXECUTIVE = re.compile(r"chief exec|\bceo\b|c\.e\.o|principal executive")
FINANCE_CHIEF = re.compile(r"chief financial|\bcfo\b|c\.f\.o|principal financial|chief finance")
TITLE_ORDER = ["chief executive", "finance chief", "other officer", "not an officer"]
SILENCE_ORDER = ["after a silence", "first on record", "bought within a year"]


def title_group(title: str | None, is_officer) -> str:
    """Someone holding both titles counts as chief executive."""
    text = title.lower() if isinstance(title, str) else ""  # a missing title arrives as None or NaN
    if CHIEF_EXECUTIVE.search(text):
        return "chief executive"
    if FINANCE_CHIEF.search(text):
        return "finance chief"
    return "other officer" if is_officer else "not an officer"


def by_owner(filings: pd.DataFrame) -> pd.DataFrame:
    """One row per filing and reporting owner."""
    owners = filings.assign(owner=filings["owner_ciks"].fillna("").str.split(",")).explode("owner")
    return owners[owners["owner"] != ""]


def silence_groups(filings: pd.DataFrame, all_purchases: pd.DataFrame) -> pd.Series:
    """For each filing: how long since one of its owners last reported buying that company.

    `all_purchases` is every purchase filing on record (owner_ciks, issuer_cik, filing_date).
    Filings of the same day do not count as earlier ones.
    """
    past = by_owner(all_purchases)[["owner", "issuer_cik", "filing_date"]].drop_duplicates()
    past = past.assign(day=pd.to_datetime(past["filing_date"])).sort_values("day")
    days_by_pair = {pair: group["day"].to_numpy() for pair, group in past.groupby(["owner", "issuer_cik"])}

    rows = by_owner(filings)
    gaps = []
    for owner, issuer, day in zip(rows["owner"], rows["issuer_cik"], pd.to_datetime(rows["filing_date"]).to_numpy()):
        days = days_by_pair.get((owner, issuer), np.array([], dtype="datetime64[ns]"))
        earlier = int(np.searchsorted(days, day))  # filings strictly before this day
        gaps.append((day - days[earlier - 1]) / np.timedelta64(1, "D") if earlier else np.inf)
    gap = pd.Series(gaps, index=rows.index, dtype=float)
    label = np.select([np.isinf(gap), gap > SILENCE_DAYS], ["first on record", "after a silence"], "bought within a year")
    rank = pd.Series(label, index=rows.index).map(SILENCE_ORDER.index)
    best = rank.groupby(level=0).min().reindex(filings.index)
    return best.map(lambda r: SILENCE_ORDER[int(r)] if pd.notna(r) else "first on record")


def record_groups(filings: pd.DataFrame, results: pd.DataFrame) -> pd.DataFrame:
    """For each filing: the number and the average 20-day result of its owners' earlier purchases.

    `results` has one row per earlier purchase: owner, symbol, filing_day, result. Only one
    purchase per owner, stock and calendar month counts, and only those filed 35 or more
    days before, so that nothing is used that was not known at the time.
    """
    results = results.sort_values("filing_day")
    month = results["filing_day"].dt.strftime("%Y-%m")
    results = results[~results.assign(month=month).duplicated(["owner", "symbol", "month"])]
    past = {
        owner: (group["filing_day"].to_numpy(), np.cumsum(group["result"].to_numpy()))
        for owner, group in results.groupby("owner")
    }
    rows = by_owner(filings).drop_duplicates(["symbol", "filing_date", "owner"])
    counts, totals = [], []
    known_by = pd.to_datetime(rows["filing_date"]).to_numpy() - np.timedelta64(RECORD_KNOWN_AFTER_DAYS, "D")
    for owner, limit in zip(rows["owner"], known_by):
        days, running = past.get(owner, (np.array([], dtype="datetime64[ns]"), np.array([])))
        known = int(np.searchsorted(days, limit, side="right"))
        counts.append(known)
        totals.append(running[known - 1] if known else 0.0)
    rows = rows.assign(record_n=counts, record_total=totals)
    return rows.groupby(["symbol", "filing_date"])[["record_n", "record_total"]].sum().reset_index()


def price_position(events: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """The stock's change over 60 trading days, and whether it is near its 250-day low,
    both measured at the close of the filing day (the last close before the purchase)."""
    days = close.index.to_numpy()
    table = close.ffill()
    lows = table.rolling(LOW_DAYS, min_periods=LOW_DAYS).min().to_numpy()
    prices = table.to_numpy()
    row = np.searchsorted(days, events["filing_date"].to_numpy(), side="right") - 1
    col = table.columns.get_indexer(events["symbol"])
    known = row >= 0  # a filing before the first price day has no close to measure from
    row = np.maximum(row, 0)
    now = np.where(known, prices[row, col], np.nan)
    before = np.where(row >= FALL_DAYS, prices[np.maximum(row - FALL_DAYS, 0), col], np.nan)
    change = 100 * (now / before - 1)
    low = np.where(known, lows[row, col], np.nan)
    return pd.DataFrame(
        {
            "change_60": change,
            "fall": np.select(
                [np.isnan(change), change <= BIG_FALL_PCT, change < 0],
                ["unknown", "fell 20% or more", "fell less than 20%"],
                "rose",
            ),
            "near_low": np.select([np.isnan(low), now <= NEAR_LOW * low], ["unknown", "within 10% of low"], "higher"),
        },
        index=events.index,
    )


def add_differentiators(
    events: pd.DataFrame, filings: pd.DataFrame, all_purchases: pd.DataFrame, prices: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    """Add record, fall, near_low, title and silence to the events of the daily study.

    `events` need capped_20; `filings` are the cleaned purchase filings behind them.
    """
    key = ["symbol", "filing_date"]
    filings = filings.assign(
        title_rank=[TITLE_ORDER.index(title_group(t, o)) for t, o in zip(filings["officer_title"], filings["is_officer"])],
        silence_rank=silence_groups(filings, all_purchases).map(SILENCE_ORDER.index),
    )
    per_event = filings.groupby(key).agg(title_rank=("title_rank", "min"), silence_rank=("silence_rank", "min")).reset_index()

    results = by_owner(filings.merge(events[key + ["capped_20"]], on=key))
    results = results.assign(filing_day=pd.to_datetime(results["filing_date"]), result=results["capped_20"])
    record = record_groups(filings, results.dropna(subset=["result"])[["owner", "symbol", "filing_day", "result"]])

    events = events.merge(per_event, on=key, how="left").merge(record, on=key, how="left")
    events["title"] = events["title_rank"].map(lambda r: TITLE_ORDER[int(r)])
    events["silence"] = events["silence_rank"].map(lambda r: SILENCE_ORDER[int(r)])
    enough = events["record_n"] >= MIN_RECORD
    average = events["record_total"] / events["record_n"].where(enough)
    events["record"] = np.select([~enough, average > 0], ["fewer than 2 known", "gained"], "lost")
    return pd.concat([events, price_position(events, prices["close"])], axis=1)


# --- Report --------------------------------------------------------------------------

GROUPINGS = {
    "Buyer's earlier purchases": "record",
    "Stock's change over the 60 trading days before": "fall",
    "Close against the lowest of the last 250 trading days": "near_low",
    "Title of the buyer": "title",
    "Buyer's last purchase of this stock": "silence",
}


def report(events: pd.DataFrame) -> pd.DataFrame:
    """One row per group and period: the group's results, the 20-day mean of all other events, and whether it holds."""
    late = events["filing_date"] >= LATE_FROM
    rows = []
    for title, column in GROUPINGS.items():
        for label in sorted(events[column].unique()):
            chosen = events[column] == label
            holds = True
            for period, mask in (("early", ~late), ("late", late)):
                row = summarise(events[chosen & mask])
                rest = events.loc[~chosen & mask, "capped_20"].mean()
                holds = holds and row["mean_20"] > 0 and row["mean_20"] > rest
                rows.append({"grouping": title, "group": label, "period": period, "rest_20": rest, **row})
            for row in rows[-2:]:
                row["holds"] = holds
    return pd.DataFrame(rows)


def print_report(table: pd.DataFrame, heading: str) -> None:
    print(f"\n=== {heading} ===")
    for title, part in table.groupby("grouping", sort=False):
        print(f"\n{title}")
        print(f"  {'group':<22}{'period':<7}{'events':>8}{'5 days':>8}{'20 days':>8}{'others 20':>10}{'median 20':>10}{'% up 20':>8}{'t':>6}  holds")
        for row in part.itertuples():
            print(
                f"  {row.group:<22}{row.period:<7}{row.events:>8,}{row.mean_5:>8.2f}{row.mean_20:>8.2f}{row.rest_20:>10.2f}"
                f"{row.median_20:>10.2f}{row.win_20:>8.1f}{row.t_20:>6.1f}  {'yes' if row.holds else 'no'}"
            )


def clean_filings(filings: pd.DataFrame, prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The filings behind the study's events: a ticker with prices and a believable reported price."""
    filings = filings.assign(symbol=filings["ticker"].map(clean_symbol))
    filings = filings[filings["symbol"].isin(prices["close"].columns)]
    return filings[reported_price_matches(filings, prices["raw_close"])].reset_index(drop=True)


def main() -> int:
    conn = sqlite3.connect(HISTORY_DB)
    all_purchases = pd.read_sql("SELECT * FROM purchase_filings", conn)
    owner_months = pd.read_sql("SELECT owner_cik, year, month FROM owner_months", conn)
    prices = load_prices()
    filings = all_purchases[all_purchases["filing_date"] >= "2015-12-01"]
    events, _steps = build_events(filings, owner_months, prices)
    events = add_capped(events[events["filing_date"] >= "2016-01-01"])
    events = add_differentiators(events, clean_filings(filings, prices), all_purchases, prices)
    columns = ["symbol", "filing_date", *GROUPINGS.values(), "change_60", "record_n"]
    events[columns].to_sql("event_differentiators", conn, if_exists="replace", index=False)
    conn.close()

    print("Return above small companies (IWM), %, before costs. early = 2016 to 2021, late = 2022 onwards.")
    print("'holds' = the 20-day mean is above zero and above all other events, in both periods. Exploratory.")
    print_report(report(events), f"All purchases ({len(events):,} events)")
    live = events[(events["value"] >= DEFAULT_MIN_USD) & (events["is_10b5_1"] == 0) & (events["mentions_offering"] == 0)]
    print_report(report(live), f"Purchases that pass the live filter ({len(live):,} events)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

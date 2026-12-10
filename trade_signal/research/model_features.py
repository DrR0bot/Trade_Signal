"""Inputs of the combined model (section 13 of feasibility_evaluation.md), one row per event.

Every input uses only what was public by the end of the filing day; the purchase is at the
next open. Needs the tables built by history, company_filings, company_shares and
insider_activity, the daily prices, and the daily volume.
"""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from trade_signal.research import barred_window as bw
from trade_signal.research.daily_volume import load_volume
from trade_signal.research.differentiators import add_differentiators, by_owner, clean_filings
from trade_signal.research.event_study import add_capped, build_events, load_prices

NEW_INSIDER_DAYS = 180
SELLER_DAYS = 365
OTHERS_SELLING_DAYS = 90
SAME_PRICE_TOLERANCE = 0.001
VOL_DAYS = 60
CHANGE_DAYS = 5
DOLLAR_VOLUME_DAYS = 20
NEWS_BEFORE_DAYS = 30
OFFICER_CHANGE, AGREEMENT = "5.02", "1.01"

CATEGORIES = ["role", "title", "trader", "silence", "window", "sic2"]
NUMBERS = [
    "log_value", "buyers_30d", "n_filings", "stake_increase_pct", "delay_days", "mentions_offering",
    "record_n", "record_avg", "change_60", "near_low", "late", "amended",
    "new_insider", "buyer_sold_12m", "others_sold_90d", "same_price_group",
    "vol_60", "change_5", "log_price", "days_since_release", "move_since_release",
    "officer_change_30d", "agreement_30d", "log_market_value", "value_to_market_value",
    "log_dollar_volume", "value_to_dollar_volume",
]
FEATURES = CATEGORIES + NUMBERS


# --- Per filing ----------------------------------------------------------------------


def _dates_by_pair(table: pd.DataFrame) -> dict[tuple[str, str], np.ndarray]:
    table = table.assign(day=pd.to_datetime(table["filing_date"]))
    return {pair: np.sort(g["day"].to_numpy()) for pair, g in table.groupby(["owner_cik", "issuer_cik"])}


def _any_within(dates: np.ndarray | None, day: np.datetime64, days: int) -> bool:
    """Whether a date falls from `days` days before `day` up to and including `day`."""
    if dates is None or len(dates) == 0:
        return False
    last = np.searchsorted(dates, day, side="right")
    return last > 0 and day - dates[last - 1] <= np.timedelta64(days, "D")


def owner_flags(filings: pd.DataFrame, form3: pd.DataFrame, sales: pd.DataFrame) -> pd.DataFrame:
    """new_insider, buyer_sold_12m and others_sold_90d for each filing."""
    form3_dates, sale_dates = _dates_by_pair(form3), _dates_by_pair(sales)
    rows = by_owner(filings)
    days = pd.to_datetime(rows["filing_date"]).to_numpy()
    new = [_any_within(form3_dates.get((o, i)), d, NEW_INSIDER_DAYS) for o, i, d in zip(rows["owner"], rows["issuer_cik"], days)]
    sold = [_any_within(sale_dates.get((o, i)), d, SELLER_DAYS) for o, i, d in zip(rows["owner"], rows["issuer_cik"], days)]
    flags = pd.DataFrame({"new_insider": new, "buyer_sold_12m": sold}, index=rows.index).groupby(level=0).any()

    sellers = sales.assign(day=pd.to_datetime(sales["filing_date"])).sort_values("day")
    by_issuer = {cik: (g["day"].to_numpy(), g["owner_cik"].to_numpy()) for cik, g in sellers.groupby("issuer_cik")}
    others = []
    for issuer, day, owners in zip(filings["issuer_cik"], pd.to_datetime(filings["filing_date"]).to_numpy(), filings["owner_ciks"].fillna("")):
        found = by_issuer.get(issuer)
        if found is None:
            others.append(0)
            continue
        lo = np.searchsorted(found[0], day - np.timedelta64(OTHERS_SELLING_DAYS, "D"), side="left")
        hi = np.searchsorted(found[0], day, side="right")
        others.append(len(set(found[1][lo:hi]) - set(owners.split(","))))
    flags = flags.reindex(filings.index, fill_value=False)
    flags["others_sold_90d"] = others
    return flags


def same_price_group(filings: pd.DataFrame, all_purchases: pd.DataFrame) -> pd.Series:
    """Whether another owner's purchase filing of the same company has the same first purchase date and price within 0.1%."""
    pool = all_purchases[["issuer_cik", "first_trade_date", "owner_ciks", "avg_price"]].dropna()
    groups = {key: g for key, g in pool.groupby(["issuer_cik", "first_trade_date"]) if len(g) > 1}
    result = []
    for issuer, day, owners, price in zip(filings["issuer_cik"], filings["first_trade_date"], filings["owner_ciks"], filings["avg_price"]):
        group = groups.get((issuer, day))
        if group is None or not price:
            result.append(False)
            continue
        other = group[group["owner_ciks"] != owners]
        result.append(bool((np.abs(other["avg_price"] / price - 1) <= SAME_PRICE_TOLERANCE).any()))
    return pd.Series(result, index=filings.index)


# --- Per event -----------------------------------------------------------------------


def _rows_and_cols(events: pd.DataFrame, table: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Row of the filing day (last trading day on or before it), column of the stock, and whether both exist."""
    row = np.searchsorted(table.index.to_numpy(), events["filing_date"].to_numpy(), side="right") - 1
    col = table.columns.get_indexer(events["symbol"])
    return np.maximum(row, 0), np.maximum(col, 0), (row >= 0) & (col >= 0)


def _window(values: np.ndarray, row: np.ndarray, col: np.ndarray, length: int) -> np.ndarray:
    """The `length` values up to and including each row, as an events x length array (NaN before the start)."""
    offsets = np.arange(-length + 1, 1)
    rows = row[:, None] + offsets[None, :]
    out = values[np.maximum(rows, 0), col[:, None]].astype(float)
    out[rows < 0] = np.nan
    return out


def price_features(events: pd.DataFrame, prices: dict[str, pd.DataFrame], volume: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = prices["close"].ffill()
    raw = prices["raw_close"].ffill().to_numpy()
    row, col, ok = _rows_and_cols(events, close)
    values = close.to_numpy()

    window = _window(values, row, col, VOL_DAYS + 1)
    returns = window[:, 1:] / window[:, :-1] - 1
    enough = np.isfinite(returns).sum(axis=1) >= VOL_DAYS * 2 // 3
    vol = np.where(enough, 100 * np.nanstd(np.where(np.isfinite(returns), returns, np.nan), axis=1, ddof=1), np.nan)
    now = values[row, col]
    before = np.where(row >= CHANGE_DAYS, values[np.maximum(row - CHANGE_DAYS, 0), col], np.nan)
    quoted = raw[row, col]

    traded = (volume["volume"] * volume["vwap"]).reindex(index=close.index, columns=close.columns).to_numpy()
    dollars = _window(traded, row, col, DOLLAR_VOLUME_DAYS)
    seen = np.isfinite(dollars).sum(axis=1)
    mean_dollars = np.where(seen >= DOLLAR_VOLUME_DAYS // 2, np.nansum(np.nan_to_num(dollars), axis=1) / np.maximum(seen, 1), np.nan)
    mean_dollars = np.where(mean_dollars > 0, mean_dollars, np.nan)

    return pd.DataFrame({
        "vol_60": np.where(ok, vol, np.nan),
        "change_5": np.where(ok, 100 * (now / before - 1), np.nan),
        "quoted_close": np.where(ok & (quoted > 0), quoted, np.nan),
        "log_price": np.where(ok & (quoted > 0), np.log(np.where(quoted > 0, quoted, 1)), np.nan),
        "log_dollar_volume": np.where(ok, np.log(mean_dollars), np.nan),
        "value_to_dollar_volume": np.where(ok, 100 * events["value"].to_numpy() / mean_dollars, np.nan),
    }, index=events.index)


def release_features(events: pd.DataFrame, company_filings: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Days since the last earnings release on or before the filing day, and the move since the close before it."""
    days_since = np.full(len(events), np.nan)
    release_day = np.full(len(events), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    by_company = dict(tuple(company_filings.groupby("issuer_cik")))
    position = pd.Series(np.arange(len(events)), index=events.index)
    for cik, group in events.groupby("issuer_cik"):
        company = by_company.get(cik)
        if company is None:
            continue
        releases = np.sort(bw.quarter_windows(company)["release"].dropna().to_numpy())
        if not len(releases):
            continue
        day = pd.to_datetime(group["filing_date"]).to_numpy()
        last = np.searchsorted(releases, day, side="right") - 1
        known = last >= 0
        at = position[group.index].to_numpy()
        release_day[at[known]] = releases[last[known]]
        days_since[at[known]] = (day[known] - releases[last[known]]) / np.timedelta64(1, "D")

    table = close.ffill()
    trading_days = table.index.to_numpy()
    values = table.to_numpy()
    row, col, ok = _rows_and_cols(events, table)
    known = ~np.isnat(release_day)
    release_text = np.where(known, pd.to_datetime(release_day).strftime("%Y-%m-%d"), "")
    before = np.searchsorted(trading_days, release_text, side="left") - 1  # last trading day before the release day
    valid = ok & known & (before >= 0)
    move = np.where(valid, 100 * (values[row, col] / values[np.maximum(before, 0), col] - 1), np.nan)
    return pd.DataFrame({"days_since_release": days_since, "move_since_release": move}, index=events.index)


def news_before(events: pd.DataFrame, company_filings: pd.DataFrame, item: str) -> np.ndarray:
    dates = bw.news_dates(company_filings, item)
    days = pd.to_datetime(events["filing_date"]).to_numpy()
    return np.array([_any_within(dates.get(c), d, NEWS_BEFORE_DAYS) for c, d in zip(events["issuer_cik"], days)])


def market_value(events: pd.DataFrame, shares: pd.DataFrame, quoted_close: pd.Series) -> pd.Series:
    """Quoted close times the latest share count filed on or before the filing day: cover page first, else balance sheet."""
    shares = shares.sort_values(["filed", "end"])
    tables = {
        (cik, source): (g["filed"].to_numpy(), g["shares"].to_numpy())
        for (cik, source), g in shares.groupby(["issuer_cik", "source"])
    }
    counts = []
    for cik, day in zip(events["issuer_cik"], events["filing_date"]):
        count = np.nan
        for source in ("cover", "balance"):
            found = tables.get((cik, source))
            if found is None:
                continue
            last = np.searchsorted(found[0], day, side="right") - 1
            if last >= 0:
                count = found[1][last]
                break
        counts.append(count)
    value = quoted_close.to_numpy() * np.array(counts, dtype=float)
    return pd.Series(np.where(value > 0, value, np.nan), index=events.index)


# --- Assembly ------------------------------------------------------------------------


def load_tables(conn: sqlite3.Connection) -> dict[str, pd.DataFrame]:
    query = {
        "purchases": "SELECT * FROM purchase_filings",
        "owner_months": "SELECT owner_cik, year, month FROM owner_months",
        "company_filings": "SELECT * FROM company_filings",
        "company_info": "SELECT * FROM company_info",
        "shares": "SELECT * FROM company_shares",
        "form3": "SELECT * FROM form3_filings",
        "sales": "SELECT * FROM sale_filings",
    }
    tables = {name: pd.read_sql(sql, conn) for name, sql in query.items()}
    tables["amendments"] = bw.load_amendments(conn)
    return tables


def build_model_events(tables: dict[str, pd.DataFrame], prices: dict, volume: dict) -> pd.DataFrame:
    """Daily-study events without pre-planned purchases, with the target and every input."""
    purchases = tables["purchases"]
    filings = purchases[purchases["filing_date"] >= "2015-12-01"]
    events, _steps = build_events(filings, tables["owner_months"], prices)
    events = add_capped(events[events["filing_date"] >= bw.STUDY_FROM])
    events = events[events["is_10b5_1"] == 0].reset_index(drop=True)

    behind = clean_filings(filings, prices)
    events = add_differentiators(events, behind, purchases, prices)
    behind = behind.assign(
        window=bw.filing_windows(behind, tables["company_filings"]).to_numpy(),
        late=bw.is_late(behind["first_trade_date"], behind["filing_date"]),
        amended=bw.amended_before(behind, tables["amendments"]).to_numpy(),
        same_price_group=same_price_group(behind, purchases).to_numpy(),
    )
    behind = pd.concat([behind, owner_flags(behind, tables["form3"], tables["sales"])], axis=1)
    events = bw.add_signs(events, behind)
    key = ["symbol", "filing_date"]
    extra = behind.groupby(key).agg(
        new_insider=("new_insider", "any"), buyer_sold_12m=("buyer_sold_12m", "any"),
        others_sold_90d=("others_sold_90d", "max"), same_price_group=("same_price_group", "any"),
    ).reset_index()
    events = events.merge(extra, on=key, how="left")

    events = pd.concat([events, price_features(events, prices, volume)], axis=1)
    events = pd.concat([events, release_features(events, tables["company_filings"], prices["close"])], axis=1)
    events["officer_change_30d"] = news_before(events, tables["company_filings"], OFFICER_CHANGE)
    events["agreement_30d"] = news_before(events, tables["company_filings"], AGREEMENT)
    mv = market_value(events, tables["shares"], events["quoted_close"])
    events["log_market_value"] = np.log(mv)
    events["value_to_market_value"] = 100 * events["value"] / mv
    sic = tables["company_info"].set_index("issuer_cik")["sic"]
    events["sic2"] = events["issuer_cik"].map(sic).map(lambda code: code[:2] if isinstance(code, str) and code else np.nan)

    events["log_value"] = np.log(events["value"].where(events["value"] > 0))
    events["record_avg"] = (events["record_total"] / events["record_n"]).where(events["record_n"] >= 2)
    events["near_low"] = events["near_low"].map({"within 10% of low": 1.0, "higher": 0.0})
    for column in ("late", "amended", "new_insider", "buyer_sold_12m", "same_price_group", "officer_change_30d", "agreement_30d"):
        events[column] = events[column].astype(float)
    for column in CATEGORIES:
        events[column] = events[column].astype("category")
    return events


def load_model_events(conn: sqlite3.Connection) -> pd.DataFrame:
    return build_model_events(load_tables(conn), load_prices(), load_volume())

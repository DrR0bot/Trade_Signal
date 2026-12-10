"""Barred-window and late-filing study: the pass rule of section 12 of feasibility_evaluation.md.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.company_filings   (once, for the earnings dates)
    python -m trade_signal.research.barred_window

Same events as the daily study (trade_signal.research.event_study), without those marked as
pre-planned: bought at the open after the filing day, 20-day return above small companies
(IWM), minus 0.4% for the round trip.

1. Barred window: from 14 days before a quarter's end until that quarter's earnings release
   (the first 8-K with item 2.02 after the quarter's end, or the 10-Q or 10-K filing date if
   earlier), both days included. A filing is inside if any purchase date in it falls in a
   window, and unknown if the company has no quarter end within 120 days before and after.
2. Late filing: filed more than 2 business days after the earliest purchase in it.

Each test passes only if, in both periods, its group averages above zero after costs with a
t-statistic of 2 or more and beats the other group by 0.5 points or more. Amendments, news
after the purchase and late House reports are exploratory.
"""

from __future__ import annotations

import sqlite3
import sys
import zipfile

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from trade_signal.config import DB_PATH
from trade_signal.research.differentiators import by_owner, clean_filings
from trade_signal.research.event_study import LATE_FROM, add_capped, build_events, load_prices, summarise
from trade_signal.research.history import HISTORY_DB, _read
from trade_signal.research.sec_history import RAW_DIR
from trade_signal.scoring.insider_filter import DEFAULT_MIN_USD

COST_PCT = 0.4
WINDOW_BEFORE_DAYS = 14
COVER_DAYS = 120
DEADLINE_BUSINESS_DAYS = 2
MIN_T = 2.0
MIN_LEAD = 0.5
UNTOUCHED_FROM = "2026-10-01"
NEWS_DAYS = 30
NEWS_ITEMS = {"1.01": "material agreement", "2.01": "acquisition or sale", "5.02": "change of officers"}
STUDY_FROM, STUDY_TO = "2016-01-01", "2026-09-30"
HOUSE_LIMIT_DAYS = 45
PERIODIC = ("10-Q", "10-K", "10-QT", "10-KT")
HOLIDAYS = USFederalHolidayCalendar().holidays("2010-01-01", "2030-12-31").values.astype("datetime64[D]")


FIRST_VALID_DAY = pd.Timestamp("2000-01-01")  # Form 4 typos such as year 0024 for 2024


def to_days(values: pd.Series) -> np.ndarray:
    """datetime64[ns] array; missing, unreadable and implausible dates become NaT."""
    parsed = pd.to_datetime(values, errors="coerce")
    parsed = parsed.where(parsed >= FIRST_VALID_DAY)
    return parsed.to_numpy().astype("datetime64[ns]")


# --- Barred window ------------------------------------------------------------------


def quarter_windows(company: pd.DataFrame) -> pd.DataFrame:
    """One row per quarter end of one company: quarter_end, start and release (all datetime64).

    `company` holds that company's rows of company_filings.
    """
    periodic = company[company["form"].isin(PERIODIC) & company["report_date"].notna()]
    quarters = periodic.groupby("report_date")["filing_date"].min().reset_index()
    quarters.columns = ["quarter_end", "periodic_filed"]
    quarters = quarters.assign(
        quarter_end=pd.to_datetime(quarters["quarter_end"], errors="coerce"),
        periodic_filed=pd.to_datetime(quarters["periodic_filed"]),
    ).dropna().sort_values("quarter_end")
    releases = np.sort(pd.to_datetime(
        company.loc[(company["form"] == "8-K") & company["items"].str.contains("2.02", regex=False), "filing_date"]
    ).to_numpy())
    if len(releases):
        after = np.searchsorted(releases, quarters["quarter_end"].to_numpy(), side="right")
        first_release = np.where(after < len(releases), releases[np.minimum(after, len(releases) - 1)], np.datetime64("NaT", "ns"))
    else:
        first_release = np.full(len(quarters), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    release = np.where(
        pd.isna(first_release) | (first_release > quarters["periodic_filed"].to_numpy()),
        quarters["periodic_filed"].to_numpy(),
        first_release,
    )
    return pd.DataFrame({
        "quarter_end": quarters["quarter_end"].to_numpy(),
        "start": quarters["quarter_end"].to_numpy() - np.timedelta64(WINDOW_BEFORE_DAYS, "D"),
        "release": release.astype("datetime64[ns]"),
    })


def window_status(first: np.ndarray, last: np.ndarray, windows: pd.DataFrame) -> np.ndarray:
    """'inside', 'outside' or 'unknown' for purchases spanning first to last (datetime64 arrays)."""
    ends = windows["quarter_end"].to_numpy()
    if len(ends) == 0:
        return np.full(len(first), "unknown", dtype=object)
    cover = np.timedelta64(COVER_DAYS, "D")
    before = np.searchsorted(ends, first, side="right") - 1  # latest quarter end on or before the purchase
    has_before = (before >= 0) & (first - ends[np.maximum(before, 0)] <= cover)
    following = np.minimum(before + 1, len(ends) - 1)
    has_after = (before + 1 < len(ends)) & (ends[following] - first <= cover)

    starts, releases = windows["start"].to_numpy(), windows["release"].to_numpy()
    inside = np.zeros(len(first), dtype=bool)
    for start, release in zip(starts, releases):
        inside |= (first <= release) & (last >= start)
    known = ~np.isnat(first) & ~np.isnat(last)
    return np.where(known & inside, "inside", np.where(known & has_before & has_after, "outside", "unknown"))


def filing_windows(filings: pd.DataFrame, company_filings: pd.DataFrame) -> pd.Series:
    """Window status of each purchase filing (needs issuer_cik, first_trade_date, last_trade_date)."""
    status = pd.Series("unknown", index=filings.index, dtype=object)
    by_company = dict(tuple(company_filings.groupby("issuer_cik")))
    for cik, group in filings.groupby("issuer_cik"):
        company = by_company.get(cik)
        if company is None:
            continue
        status[group.index] = window_status(
            to_days(group["first_trade_date"]), to_days(group["last_trade_date"]), quarter_windows(company)
        )
    return status


# --- Late filing --------------------------------------------------------------------


def is_late(first_trade_date: pd.Series, filing_date: pd.Series) -> np.ndarray:
    """Filed more than 2 business days (weekends and US federal holidays skipped) after the earliest purchase."""
    trade = to_days(first_trade_date).astype("datetime64[D]")
    filed = to_days(filing_date).astype("datetime64[D]")
    known = ~np.isnat(trade) & ~np.isnat(filed) & (filed >= trade)
    days = np.zeros(len(trade), dtype=int)
    days[known] = np.busday_count(trade[known], filed[known], holidays=HOLIDAYS)
    return known & (days > DEADLINE_BUSINESS_DAYS)


# --- Exploratory: amendments, news, House -------------------------------------------


def load_amendments(conn: sqlite3.Connection) -> pd.DataFrame:
    """owner_cik and filing_date of every Form 4/A, read once from the SEC quarterly files."""
    try:
        return pd.read_sql("SELECT owner_cik, filing_date FROM form4_amendments", conn)
    except Exception:
        pass
    tables = []
    for path in sorted(RAW_DIR.glob("*.zip")):
        with zipfile.ZipFile(path) as archive:
            filings = _read(archive, "SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE"])
            owners = _read(archive, "REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERCIK"])
        amended = filings[filings["DOCUMENT_TYPE"] == "4/A"].merge(owners, on="ACCESSION_NUMBER")
        tables.append(pd.DataFrame({
            "owner_cik": amended["RPTOWNERCIK"],
            "filing_date": pd.to_datetime(amended["FILING_DATE"], format="%d-%b-%Y", errors="coerce").dt.strftime("%Y-%m-%d"),
        }))
        print(f"{path.stem}: {len(amended):,} amendment owners", flush=True)
    table = pd.concat(tables).dropna().drop_duplicates()
    table.to_sql("form4_amendments", conn, if_exists="replace", index=False)
    return table


def amended_before(filings: pd.DataFrame, amendments: pd.DataFrame) -> pd.Series:
    """Whether any owner of each filing had filed a Form 4/A before the filing day."""
    first = amendments.groupby("owner_cik")["filing_date"].min()
    rows = by_owner(filings)
    earlier = rows["owner"].map(first)
    flag = (earlier.notna() & (earlier < rows["filing_date"])).groupby(level=0).any()
    return flag.reindex(filings.index, fill_value=False)


def news_dates(company_filings: pd.DataFrame, item: str) -> dict[str, np.ndarray]:
    """Sorted filing dates of each company's 8-Ks that report the item."""
    chosen = company_filings[(company_filings["form"] == "8-K") & company_filings["items"].str.contains(item, regex=False)]
    return {cik: np.sort(pd.to_datetime(g["filing_date"]).to_numpy()) for cik, g in chosen.groupby("issuer_cik")}


def news_follows(ciks: pd.Series, days: pd.Series, dates: dict[str, np.ndarray]) -> np.ndarray:
    """Whether an 8-K follows within NEWS_DAYS after each day (strictly after, up to and including day 30)."""
    span = np.timedelta64(NEWS_DAYS, "D")
    result = np.zeros(len(ciks), dtype=bool)
    for i, (cik, day) in enumerate(zip(ciks, pd.to_datetime(days).to_numpy())):
        found = dates.get(cik)
        if found is not None and len(found):
            nxt = np.searchsorted(found, day, side="right")
            result[i] = nxt < len(found) and found[nxt] - day <= span
    return result


def usual_rate(cik: str, dates: dict[str, np.ndarray], active: tuple[np.datetime64, np.datetime64]) -> float:
    """Share of the company's active days on which such an 8-K followed within NEWS_DAYS."""
    first, last = active
    total = (last - first) / np.timedelta64(1, "D") + 1
    found = dates.get(cik)
    if found is None or total <= 0:
        return 0.0
    days = pd.date_range(first, last, freq="D").to_numpy()
    nxt = np.searchsorted(found, days, side="right")
    ok = nxt < len(found)
    covered = np.zeros(len(days), dtype=bool)
    covered[ok] = found[nxt[ok]] - days[ok] <= np.timedelta64(NEWS_DAYS, "D")
    return float(covered.mean())


def house_late(db_path=DB_PATH) -> dict:
    """Share of House purchase rows and reports filed more than 45 days after the trade."""
    conn = sqlite3.connect(db_path)
    try:
        trades = pd.read_sql(
            "SELECT t.doc_id, t.trade_date, r.filing_date FROM house_trades t "
            "JOIN house_reports r ON r.doc_id = t.doc_id WHERE t.kind = 'P'",
            conn,
        )
    finally:
        conn.close()
    gap = (pd.to_datetime(trades["filing_date"], errors="coerce") - pd.to_datetime(trades["trade_date"], errors="coerce")).dt.days
    trades = trades.assign(late=gap > HOUSE_LIMIT_DAYS).dropna(subset=["late"])
    per_report = trades.groupby("doc_id")["late"].any()
    return {
        "purchases": len(trades), "late_purchases": int(trades["late"].sum()),
        "reports": len(per_report), "late_reports": int(per_report.sum()),
        "median_days": float(gap.median()) if len(gap) else float("nan"),
    }


# --- Events and report --------------------------------------------------------------


def add_signs(events: pd.DataFrame, filings: pd.DataFrame) -> pd.DataFrame:
    """Merge per-filing window, late and amended flags into one value per event."""
    key = ["symbol", "filing_date"]
    rank = {"inside": 0, "outside": 1, "unknown": 2}
    filings = filings.assign(window_rank=filings["window"].map(rank))
    per_event = filings.groupby(key).agg(
        window_rank=("window_rank", "min"),
        late=("late", "any"),
        amended=("amended", "any"),
        first_trade_date=("first_trade_date", "min"),
        issuer_cik=("issuer_cik", "first"),
    ).reset_index()
    events = events.merge(per_event, on=key, how="left")
    names = {v: k for k, v in rank.items()}
    events["window"] = events["window_rank"].map(names).fillna("unknown")
    events["late"] = events["late"].fillna(False).astype(bool)
    events["amended"] = events["amended"].fillna(False).astype(bool)
    return events.drop(columns="window_rank")


def after_costs(events: pd.DataFrame) -> pd.DataFrame:
    return events.assign(**{c: events[c] - COST_PCT for c in ("capped_20", "capped_60", "excess_20")})


def compare(events: pd.DataFrame, chosen: pd.Series, other: pd.Series) -> list[dict]:
    """Group against comparison group in each period, after costs, with the rule's three conditions."""
    late_period = events["filing_date"] >= LATE_FROM
    rows = []
    for period, mask in (("early", ~late_period), ("late", late_period)):
        group, rest = summarise(events[chosen & mask]), summarise(events[other & mask])
        lead = group["mean_20"] - rest["mean_20"]
        passes = group["mean_20"] > 0 and group["t_20"] >= MIN_T and lead >= MIN_LEAD
        rows.append({"period": period, **group, "rest_events": rest["events"], "rest_20": rest["mean_20"], "lead": lead, "passes": passes})
    return rows


def print_test(title: str, rows: list[dict], with_verdict: bool) -> None:
    print(f"\n{title}")
    print(f"  {'period':<7}{'events':>8}{'mean 20':>9}{'median':>8}{'% up':>7}{'t':>6}{'mean 60':>9}{'others':>9}{'other 20':>9}{'lead':>7}  rule")
    for r in rows:
        print(
            f"  {r['period']:<7}{r['events']:>8,}{r['mean_20']:>9.2f}{r['median_20']:>8.2f}{r['win_20']:>7.1f}{r['t_20']:>6.1f}"
            f"{r['mean_60']:>9.2f}{r['rest_events']:>9,}{r['rest_20']:>9.2f}{r['lead']:>7.2f}  {'met' if r['passes'] else 'not met'}"
        )
    if with_verdict:
        print(f"  Result: {'PASS' if all(r['passes'] for r in rows) else 'FAIL'}")


def print_report(events: pd.DataFrame) -> None:
    print("Return above small companies (IWM), %, after 0.4% costs. early = 2016 to 2021, late = 2022 to 2026-09.")
    print("Rule: in both periods mean 20 > 0, t >= 2, and lead over the other group >= 0.5 points.")
    counts = events.groupby([np.where(events["filing_date"] >= LATE_FROM, "late", "early"), "window"]).size().unstack(fill_value=0)
    print(f"\nEvents by window status:\n{counts.to_string()}")
    inside, outside = events["window"] == "inside", events["window"] == "outside"
    print_test("=== Barred-window test: inside against outside ===", compare(events, inside, outside), True)
    print_test("=== Late-filing test: late against on time ===", compare(events, events["late"], ~events["late"]), True)

    print("\n--- Exploratory: cannot change the verdicts ---")
    live = (events["value"] >= DEFAULT_MIN_USD) & (events["mentions_offering"] == 0)
    print_test("Live filter: inside against outside", compare(events, inside & live, outside & live), False)
    print_test("Live filter: late against on time", compare(events, events["late"] & live, ~events["late"] & live), False)
    print_test("Buyer filed a Form 4/A before, against not", compare(events, events["amended"], ~events["amended"]), False)
    print_test("Inside the window and late, against all others",
               compare(events, inside & events["late"], ~(inside & events["late"])), False)
    untouched = events["filing_date"] >= UNTOUCHED_FROM
    print(f"\nFilings from {UNTOUCHED_FROM}: {int(untouched.sum())} events in the history (the SEC data set ends 2026-09-30).")


def print_news(events: pd.DataFrame, company_filings: pd.DataFrame) -> None:
    """How often news follows a purchase within 30 days, against each company's usual rate."""
    active = company_filings.groupby("issuer_cik")["filing_date"].agg(["min", "max"])
    lo, hi = np.datetime64(STUDY_FROM), np.datetime64(STUDY_TO)
    spans = {
        cik: (max(np.datetime64(row["min"]), lo), min(np.datetime64(row["max"]), hi)) for cik, row in active.iterrows()
    }
    chosen = events.dropna(subset=["issuer_cik", "first_trade_date"])
    chosen = chosen[chosen["issuer_cik"].isin(spans)]
    print(f"\n--- Exploratory: an 8-K within {NEWS_DAYS} days after the first purchase ({len(chosen):,} events) ---")
    print("Not known when we buy. 'usual' = share of the company's days on which such an 8-K followed within 30 days.")
    print(f"  {'news':<22}{'window':<9}{'events':>8}{'followed %':>12}{'usual %':>9}")
    for item, label in NEWS_ITEMS.items():
        dates = news_dates(company_filings, item)
        rates = {cik: usual_rate(cik, dates, spans[cik]) for cik in chosen["issuer_cik"].unique()}
        followed = news_follows(chosen["issuer_cik"], chosen["first_trade_date"], dates)
        usual = chosen["issuer_cik"].map(rates).to_numpy()
        for window in ("all", "inside", "outside"):
            mask = np.ones(len(chosen), dtype=bool) if window == "all" else (chosen["window"] == window).to_numpy()
            print(f"  {label:<22}{window:<9}{mask.sum():>8,}{100 * followed[mask].mean():>12.1f}{100 * usual[mask].mean():>9.1f}")


def main() -> int:
    conn = sqlite3.connect(HISTORY_DB)
    all_purchases = pd.read_sql("SELECT * FROM purchase_filings", conn)
    owner_months = pd.read_sql("SELECT owner_cik, year, month FROM owner_months", conn)
    company_filings = pd.read_sql("SELECT * FROM company_filings", conn)
    amendments = load_amendments(conn)
    prices = load_prices()

    filings = all_purchases[all_purchases["filing_date"] >= "2015-12-01"]
    events, _steps = build_events(filings, owner_months, prices)
    events = add_capped(events[events["filing_date"] >= STUDY_FROM])
    events = events[events["is_10b5_1"] == 0]

    behind = clean_filings(filings, prices)
    behind = behind.assign(
        window=filing_windows(behind, company_filings).to_numpy(),
        late=is_late(behind["first_trade_date"], behind["filing_date"]),
        amended=amended_before(behind, amendments).to_numpy(),
    )
    events = after_costs(add_signs(events, behind))
    columns = ["symbol", "filing_date", "issuer_cik", "window", "late", "amended", "first_trade_date"]
    events[columns].to_sql("event_windows", conn, if_exists="replace", index=False)
    conn.commit()
    conn.close()

    print_report(events)
    print_news(events, company_filings)
    house = house_late()
    print(
        f"\n--- Exploratory: House reports filed more than {HOUSE_LIMIT_DAYS} days after the trade (2026) ---\n"
        f"  purchases: {house['late_purchases']:,} of {house['purchases']:,}; reports: {house['late_reports']:,} of "
        f"{house['reports']:,}; median days from trade to filing: {house['median_days']:.0f}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

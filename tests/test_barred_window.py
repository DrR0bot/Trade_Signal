"""Tests for the barred-window study: windows, deadlines and flags must use only what was known at the filing."""

import numpy as np
import pandas as pd

from trade_signal.research import barred_window as bw
from trade_signal.research.event_study import HORIZONS


def company(*rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["form", "filing_date", "report_date", "items"])


def days(*values) -> np.ndarray:
    return pd.to_datetime(list(values)).to_numpy()


INTEL_LIKE = company(
    ("10-K", "2016-02-12", "2015-12-26", ""),
    ("8-K", "2016-01-14", "2016-01-14", "2.02"),
    ("8-K", "2016-02-18", "2016-02-12", "5.02"),
    ("8-K", "2016-04-19", "2016-04-19", "2.02,2.05,9.01"),
    ("10-Q", "2016-04-25", "2016-03-26", ""),
    ("10-Q", "2016-07-25", "2016-06-25", ""),  # no earnings 8-K: the 10-Q date is the release
    ("10-Q", "2016-10-31", "2016-09-24", ""),
    ("8-K", "2016-10-18", "2016-10-18", "2.02"),
)


def test_quarter_windows_use_the_first_earnings_8k_or_the_periodic_filing():
    windows = bw.quarter_windows(INTEL_LIKE)
    assert windows["quarter_end"].dt.strftime("%Y-%m-%d").tolist() == ["2015-12-26", "2016-03-26", "2016-06-25", "2016-09-24"]
    assert windows["start"].dt.strftime("%Y-%m-%d").tolist() == ["2015-12-12", "2016-03-12", "2016-06-11", "2016-09-10"]
    assert windows["release"].dt.strftime("%Y-%m-%d").tolist() == ["2016-01-14", "2016-04-19", "2016-07-25", "2016-10-18"]


def test_quarter_windows_without_any_earnings_8k():
    windows = bw.quarter_windows(INTEL_LIKE[INTEL_LIKE["form"] != "8-K"])
    assert windows["release"].dt.strftime("%Y-%m-%d").tolist() == ["2016-02-12", "2016-04-25", "2016-07-25", "2016-10-31"]


def test_window_status_inside_outside_and_unknown():
    windows = bw.quarter_windows(INTEL_LIKE)
    first = days("2016-04-19", "2016-04-20", "2016-03-01", "2016-03-10", "2016-12-30", "2015-08-01")
    last = days("2016-04-19", "2016-04-22", "2016-03-11", "2016-03-12", "2016-12-30", "2015-08-01")
    assert bw.window_status(first, last, windows).tolist() == [
        "inside",  # the release day itself is barred
        "outside",  # the day after the release
        "outside",  # ends the day before the window opens
        "inside",  # the last purchase reaches the window's first day
        "unknown",  # no later quarter end on record
        "unknown",  # no earlier quarter end on record
    ]


def test_window_status_with_no_quarters_is_unknown():
    empty = bw.quarter_windows(company(("8-K", "2016-01-14", "2016-01-14", "2.02")))
    assert bw.window_status(days("2016-01-10"), days("2016-01-10"), empty).tolist() == ["unknown"]


def test_late_counts_business_days_and_skips_federal_holidays():
    trade = pd.Series(["2026-12-07", "2026-12-07", "2026-12-24", "2026-12-24", "2026-12-07", None, "0026-12-07"])
    filed = pd.Series(["2026-12-09", "2026-12-10", "2026-12-29", "2026-12-30", "2026-12-01", "2026-12-09", "2026-12-09"])
    # Mon->Wed on time; Mon->Thu late; Thu 24th->Tue 29th on time (25th is Christmas); ->Wed 30th late;
    # a filing dated before its purchase, a missing date and a typo year are not called late.
    assert bw.is_late(trade, filed).tolist() == [False, True, False, True, False, False, False]


def test_window_status_treats_typo_years_as_unknown():
    windows = bw.quarter_windows(INTEL_LIKE)
    first = bw.to_days(pd.Series(["0016-04-19", "2016-04-19"]))
    last = bw.to_days(pd.Series(["2016-04-19", "2016-04-19"]))
    assert bw.window_status(first, last, windows).tolist() == ["unknown", "inside"]


def test_amended_before_uses_only_earlier_amendments_by_any_owner():
    filings = pd.DataFrame({
        "owner_ciks": ["A", "A", "B,C", "D"],
        "filing_date": ["2020-01-10", "2020-01-05", "2020-03-01", "2020-03-01"],
    })
    amendments = pd.DataFrame({"owner_cik": ["A", "C", "D"], "filing_date": ["2020-01-06", "2019-05-01", "2020-03-01"]})
    assert bw.amended_before(filings, amendments).tolist() == [True, False, True, False]


def test_news_follows_within_thirty_days_strictly_after():
    dates = {"1": days("2020-01-01", "2020-03-01")}
    result = bw.news_follows(pd.Series(["1", "1", "1", "2"]), pd.Series(["2020-01-01", "2020-01-31", "2019-12-01", "2020-01-01"]), dates)
    assert result.tolist() == [False, True, False, False]


def test_usual_rate_is_the_share_of_days_with_news_ahead():
    dates = {"1": days("2020-01-31")}
    rate = bw.usual_rate("1", dates, (np.datetime64("2020-01-01"), np.datetime64("2020-04-09")))
    assert rate == 30 / 100  # 1 to 30 January have the 8-K within 30 days; 100 days in all


def test_compare_needs_all_three_conditions_in_both_periods():
    rows = []
    for year in ("2018", "2023"):
        for month in range(1, 13):
            day = f"{year}-{month:02d}-15"
            rows += [(day, "inside", 2.0 + month % 3 * 0.1), (day, "outside", 0.5)]
    events = pd.DataFrame(rows, columns=["filing_date", "window", "capped_20"])
    events = events.assign(excess_20=events["capped_20"])
    for horizon in HORIZONS:
        events[f"capped_{horizon}"] = events["capped_20"]
    result = bw.compare(events, events["window"] == "inside", events["window"] == "outside")
    assert [r["passes"] for r in result] == [True, True]
    weak = events.assign(capped_20=np.where(events["window"] == "inside", events["capped_20"] - 1.2, events["capped_20"]))
    result = bw.compare(weak, weak["window"] == "inside", weak["window"] == "outside")
    assert [r["passes"] for r in result] == [False, False]  # above zero with a strong t, but leads by under 0.5

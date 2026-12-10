"""Tests for the four differentiators: each must use only what was known at the filing."""

import numpy as np
import pandas as pd

from trade_signal.research import differentiators as diff


def test_title_group_reads_the_officer_title():
    assert diff.title_group("President and CEO", 1) == "chief executive"
    assert diff.title_group("Co-Chief Executive Officer", 1) == "chief executive"
    assert diff.title_group("EVP & CFO", 1) == "finance chief"
    assert diff.title_group("CEO and CFO", 1) == "chief executive"
    assert diff.title_group("Chief Operating Officer", 1) == "other officer"
    assert diff.title_group("CEOLA Holdings designee", 0) == "not an officer"
    assert diff.title_group(None, 0) == "not an officer"
    assert diff.title_group(float("nan"), 1) == "other officer"


def purchases(*rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["owner_ciks", "issuer_cik", "filing_date"])


def test_silence_looks_at_the_same_buyer_and_company_before_the_filing_day():
    record = purchases(
        ("A", "1", "2015-01-10"), ("A", "1", "2016-06-01"), ("A", "1", "2016-06-02"),
        ("A", "2", "2016-06-01"), ("B", "1", "2016-05-30"), ("B,C", "1", "2016-06-02"),
        ("", "1", "2016-06-02"),
    )
    filings = record.iloc[1:].reset_index(drop=True)
    assert diff.silence_groups(filings, record).tolist() == [
        "after a silence",  # A bought company 1 seventeen months earlier
        "bought within a year",  # the day before
        "first on record",  # A's first purchase of company 2
        "first on record",  # B's first; A's purchases do not count for B
        "first on record",  # B bought three days earlier, but C is new: the most notable owner decides
        "first on record",  # no owner listed
    ]


def test_silence_ranks_a_joint_filing_by_its_most_notable_owner():
    record = purchases(("A", "1", "2014-01-10"), ("B", "1", "2016-05-30"), ("A,B", "1", "2016-06-02"))
    assert diff.silence_groups(record.iloc[[2]].reset_index(drop=True), record).tolist() == ["after a silence"]


def test_record_counts_one_purchase_per_stock_and_month_known_before_the_filing():
    results = pd.DataFrame(
        [
            ("A", "ABC", "2016-01-05", 4.0),
            ("A", "ABC", "2016-01-20", 99.0),  # same stock and month: not counted
            ("A", "XYZ", "2016-03-01", -1.0),
            ("A", "XYZ", "2016-05-20", 50.0),  # 12 days before the filing: result not yet known
            ("B", "ABC", "2016-01-05", 7.0),
        ],
        columns=["owner", "symbol", "filing_day", "result"],
    )
    results["filing_day"] = pd.to_datetime(results["filing_day"])
    filings = pd.DataFrame(
        {"symbol": ["NEW", "NEW", "OLD"], "filing_date": ["2016-06-01", "2016-06-01", "2016-02-01"],
         "owner_ciks": ["A", "A,B", "A"]}
    )
    record = diff.record_groups(filings, results).set_index("symbol")
    # NEW: A's two known purchases (4 and -1) and B's one (7); A is counted once.
    assert record.loc["NEW", ["record_n", "record_total"]].tolist() == [3, 10.0]
    # OLD: on 1 February only purchases filed by 28 December would be known.
    assert record.loc["OLD", ["record_n", "record_total"]].tolist() == [0, 0.0]


def test_price_position_uses_closes_up_to_the_filing_day_only():
    days = pd.bdate_range("2016-01-04", periods=300).strftime("%Y-%m-%d")
    close = pd.DataFrame({"DOWN": np.linspace(100, 50, 300), "UP": np.linspace(50, 100, 300)}, index=days)
    close.loc[days[281]:, "DOWN"] = 500.0  # after the filing day: must not matter
    events = pd.DataFrame({"symbol": ["DOWN", "UP", "DOWN", "DOWN"], "filing_date": [days[280], days[280], days[100], "2015-12-31"]})
    position = diff.price_position(events, close)
    assert position["fall"].tolist() == ["fell less than 20%", "rose", "fell less than 20%", "unknown"]
    assert position["near_low"].tolist() == ["within 10% of low", "higher", "unknown", "unknown"]
    expected = 100 * (close["DOWN"].iloc[280] / close["DOWN"].iloc[220] - 1)
    assert position["change_60"].iloc[0] == expected

    crash = close.copy()
    crash.loc[days[270]:, "UP"] = 60.0
    assert diff.price_position(events.iloc[[1]], crash)["fall"].tolist() == ["fell 20% or more"]


def test_a_differentiator_holds_only_if_it_beats_zero_and_the_rest_in_both_periods():
    rows = []
    for month in ("2020-01", "2020-02", "2020-03", "2023-01", "2023-02", "2023-03"):
        late = month > "2022"
        for group, value in (("gained", 2.0), ("lost", 1.0 if late else -1.0), ("fewer than 2 known", 3.0 if late else 0.5)):
            rows.append({"filing_date": f"{month}-15", "record": group, "capped_20": value, "excess_20": value})
    events = pd.DataFrame(rows)
    for horizon in (1, 5, 60):
        events[f"capped_{horizon}"] = events["capped_20"]
    for column in ("fall", "near_low", "title", "silence"):
        events[column] = "same"
    table = diff.report(events)
    holds = table[table["grouping"] == "Buyer's earlier purchases"].groupby("group")["holds"].first().to_dict()
    # 'gained' is positive and above the others early, but below them late.
    assert holds == {"gained": False, "lost": False, "fewer than 2 known": False}
    early = table[(table["group"] == "gained") & (table["period"] == "early")].iloc[0]
    assert early["mean_20"] == 2.0 and early["rest_20"] == -0.25

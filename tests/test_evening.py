"""Tests for the after-hours study: which filings, which minutes, and the measure."""

import numpy as np
import pandas as pd
import pytest

from tests.test_intraday import daily_prices, filing, sessions_frame, utc
from trade_signal.research import evening_study as study
from trade_signal.research import minute_prices


def test_evening_filings_come_after_a_full_close_and_by_1930():
    filings = pd.DataFrame(
        [
            filing("at-close", "2017-06-29T20:00:00+00:00"),  # 16:00 in New York
            filing("at-1930", "2017-06-29T23:30:00+00:00"),
            filing("at-1931", "2017-06-29T23:31:00+00:00"),
            filing("before-close", "2017-06-29T19:59:00+00:00"),
            filing("half-day", "2017-07-03T21:00:00+00:00"),  # 17:00 on a day that closed at 13:00
            filing("saturday", "2017-07-01T21:00:00+00:00"),
        ]
    )
    placed = minute_prices.place_in_sessions(filings, sessions_frame()).set_index("accession")
    assert placed["evening"].to_dict() == {
        "at-close": True, "at-1930": True, "at-1931": False, "before-close": False,
        "half-day": False, "saturday": False,
    }
    # After-hours trading ends at 20:00 in New York; the purchase day for the sale count is the next one.
    assert placed.loc["at-close", "evening_end"] == utc("2017-06-30 00:00")
    assert placed.loc["at-close", ["entry_day", "exit_day"]].tolist() == ["2017-06-30", "2017-07-07"]


def test_evening_filings_keep_the_earliest_per_stock_and_day_after_the_price_checks():
    filings = pd.DataFrame(
        [
            filing("second", "2017-06-29T22:00:00+00:00"),
            filing("first", "2017-06-29T21:00:00+00:00"),
            filing("afternoon", "2017-06-29T19:45:00+00:00"),  # 15:45: not an evening filing
            filing("next-evening", "2017-06-30T21:00:00+00:00"),
            filing("penny", "2017-06-29T21:00:00+00:00", ticker="PENNY", avg_price=1.5),
        ]
    )
    kept = minute_prices.evening_filings(filings, daily_prices(), sessions_frame())
    assert kept["accession"].tolist() == ["first", "next-evening"]
    # The within-minutes rule is unchanged: the afternoon filing is the earliest of that purchase day.
    earlier = minute_prices.qualifying_filings(filings, daily_prices(), sessions_frame())
    assert earlier["accession"].tolist() == ["afternoon", "next-evening"]


def test_evening_hours_keeps_bars_from_the_close_until_2000():
    times = ["2017-06-30 19:59", "2017-06-30 20:00", "2017-06-30 23:59", "2017-07-01 00:00",
             "2017-07-01 21:00", "2017-07-03 17:00"]
    bars = pd.DataFrame({"ts": [utc(t) for t in times], "open": 1.0})
    kept = minute_prices.evening_hours(bars, sessions_frame())
    assert [t.strftime("%d %H:%M") for t in kept["ts"]] == ["30 20:00", "30 23:59", "03 17:00"]


def evening_minutes(*clock_times: str) -> np.ndarray:
    return np.array([f"2017-06-29T{t}" for t in clock_times], dtype="datetime64[s]")


def test_the_evening_purchase_is_measured_against_the_fund_from_the_same_minute():
    event = pd.Series({"accepted": utc("2017-06-29 21:00:30"), "symbol": "ABC", "exit_day": "2017-07-07"})
    bars = {"ts": evening_minutes("21:01", "21:05", "21:20", "21:40"), "open": np.array([9.8, 9.9, 10.0, 10.3])}
    benchmark = study.Benchmark(
        pd.DataFrame({"ts": [utc("2017-06-29 21:00"), utc("2017-06-29 21:25")], "open": [100.0, 101.0], "close": [100.2, 101.1]})
    )
    daily_close = pd.DataFrame({"ABC": [11.0], "IWM": [103.02]}, index=["2017-07-07"])

    result = study.filing_outcome(event, bars, benchmark, daily_close)
    # 21:05 starts only 4.5 minutes after acceptance: bought at 21:20 for 10.00.
    # The fund's next trade is at 21:25, for 101.
    assert result["entry_price"] == 10.0 and result["wait_minutes"] == 19.5
    assert result["before_costs"] == pytest.approx(100 * (11.0 / 10.0 - 103.02 / 101.0))  # +8.0

    # No fund trade within 30 minutes of the purchase: its last close before is used.
    quiet = study.Benchmark(pd.DataFrame({"ts": [utc("2017-06-29 21:00")], "open": [100.0], "close": [100.2]}))
    result = study.filing_outcome(event, bars, quiet, daily_close)
    assert result["before_costs"] == pytest.approx(100 * (11.0 / 10.0 - 103.02 / 100.2))

    # No trade 5 minutes or more after acceptance: not bought.
    assert study.filing_outcome(event, {"ts": bars["ts"][:2], "open": bars["open"][:2]}, benchmark, daily_close) == {}


def test_outcomes_count_filings_without_a_trade_and_compare_with_the_next_open():
    prices = daily_prices()
    prices["open"].loc["2017-06-30", ["ABC", "IWM"]] = [10.5, 100.0]
    prices["close"].loc["2017-07-07", ["ABC", "IWM"]] = [11.0, 102.0]
    events = pd.DataFrame(
        {
            "accession": ["traded", "silent"], "symbol": "ABC", "value": 300_000.0,
            "accepted": [utc("2017-06-29 21:00"), utc("2017-06-29 21:00")],
            "entry_day": "2017-06-30", "exit_day": "2017-07-07",
        }
    )
    bars = pd.DataFrame({"accession": ["traded"], "ts": [utc("2017-06-29 21:10")], "open": [10.0]})
    benchmark = study.Benchmark(pd.DataFrame({"ts": [utc("2017-06-29 21:10")], "open": [100.0], "close": [100.0]}))

    table = study.outcomes(events, bars, benchmark, prices).set_index("accession")
    assert table["bought"].to_dict() == {"traded": True, "silent": False}
    assert table.loc["traded", study.PRIMARY] == pytest.approx(100 * (1.10 - 1.02) - 0.7)
    assert np.isnan(table.loc["silent", study.PRIMARY])
    assert table.loc["silent", "next_open"] == pytest.approx(100 * (11.0 / 10.5 - 1.02) - 0.4)


def test_the_study_refuses_to_run_on_partial_data(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "EVENING_DIR", tmp_path)
    monkeypatch.setattr(study, "filings_to_fetch", lambda conn: [])
    events = pd.DataFrame({"accession": ["a", "b"]})

    assert "benchmark" in study.missing_data(None, events)
    (tmp_path / "benchmark.pkl.gz").write_text("")
    (tmp_path / "done_filings.txt").write_text("a\n")
    assert "1 filings have no after-hours prices" in study.missing_data(None, events)
    (tmp_path / "done_filings.txt").write_text("a\nb\n")
    assert study.missing_data(None, events) is None

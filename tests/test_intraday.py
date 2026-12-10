"""Tests for the within-minutes study: which filings, minute prices, and the measures."""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from trade_signal.research import intraday_study as study
from trade_signal.research import minute_prices
from trade_signal.research.minute_prices import AFTER_WINDOW, BEFORE_OPEN, MARKET


def utc(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="UTC")


def sessions_frame() -> pd.DataFrame:
    """Nine trading days in summer 2017 (New York is UTC-4). 3 July closes early at 13:00."""
    days = ["2017-06-29", "2017-06-30", "2017-07-03", "2017-07-05", "2017-07-06", "2017-07-07",
            "2017-07-10", "2017-07-11", "2017-07-12"]
    return pd.DataFrame(
        {
            "day": days,
            "open": [utc(f"{day} 13:30") for day in days],
            "close": [utc(f"{day} 17:00") if day == "2017-07-03" else utc(f"{day} 20:00") for day in days],
        }
    )


def filing(accession: str, accepted_at: str, **fields) -> dict:
    return {
        "accession": accession, "ticker": "ABC", "issuer_name": "ABC Corp", "value": 300_000.0,
        "avg_price": 10.0, "last_trade_date": "2017-06-29", "accepted_at": accepted_at, **fields,
    }


def daily_prices() -> dict[str, pd.DataFrame]:
    days = sessions_frame()["day"]
    table = pd.DataFrame({"ABC": 10.0, "PENNY": 1.5, "IWM": 100.0}, index=days)
    return {"open": table.copy(), "close": table.copy(), "raw_close": table.copy()}


# --- Which filings -------------------------------------------------------------------


def test_filings_are_placed_by_the_time_they_were_accepted():
    filings = pd.DataFrame(
        [
            filing("in-hours", "2017-06-29T14:00:00+00:00"),  # 10:00 in New York
            filing("at-1530", "2017-06-29T19:30:00+00:00"),  # 15:30 exactly: still in
            filing("at-1531", "2017-06-29T19:31:00+00:00"),
            filing("evening", "2017-06-29T23:00:00+00:00"),
            filing("early", "2017-06-29T11:00:00+00:00"),  # 07:00, before the open
            filing("half-day", "2017-07-03T16:45:00+00:00"),  # 12:45, 15 minutes before a 13:00 close
            filing("saturday", "2017-07-01T15:00:00+00:00"),
            filing("too-recent", "2017-07-10T15:00:00+00:00"),  # session 5 would be after the calendar
        ]
    )
    placed = minute_prices.place_in_sessions(filings, sessions_frame()).set_index("accession")

    assert "too-recent" not in placed.index
    assert placed["window"].to_dict() == {
        "in-hours": MARKET, "at-1530": MARKET, "at-1531": AFTER_WINDOW, "evening": AFTER_WINDOW,
        "early": BEFORE_OPEN, "half-day": AFTER_WINDOW, "saturday": AFTER_WINDOW,
    }
    # Bought the same day, sold at the close of session 5 (3 July closes early; 4 July is a holiday).
    assert placed.loc["in-hours", ["entry_day", "exit_day"]].tolist() == ["2017-06-29", "2017-07-06"]
    assert placed.loc["in-hours", "exit_close"] == utc("2017-07-06 20:00")
    assert placed.loc["early", "entry_day"] == "2017-06-29"
    assert placed.loc["evening", ["entry_day", "exit_day"]].tolist() == ["2017-06-30", "2017-07-07"]
    assert placed.loc["half-day", "entry_day"] == "2017-07-05"
    assert placed.loc["saturday", "entry_day"] == "2017-07-03"


def test_qualifying_filings_apply_the_price_checks_and_keep_the_earliest():
    filings = pd.DataFrame(
        [
            filing("second", "2017-06-30T15:00:00+00:00"),
            filing("first", "2017-06-30T14:00:00+00:00"),
            filing("wrong-price", "2017-06-30T14:00:00+00:00", avg_price=25.0),
            filing("penny", "2017-06-30T14:00:00+00:00", ticker="PENNY", avg_price=1.5),
            filing("no-prices", "2017-06-30T14:00:00+00:00", ticker="ZZZZ"),
            filing("evening", "2017-06-30T22:00:00+00:00"),
        ]
    )
    kept = minute_prices.qualifying_filings(filings, daily_prices(), sessions_frame())
    assert sorted(kept["accession"]) == ["evening", "first"]
    assert kept.set_index("accession").loc["first", "prev_close"] == 10.0


def test_regular_hours_drops_bars_outside_the_session_including_after_an_early_close():
    times = ["2017-06-30 13:29", "2017-06-30 13:30", "2017-06-30 19:59", "2017-06-30 20:00",
             "2017-07-03 16:59", "2017-07-03 17:00", "2017-07-04 15:00"]
    bars = pd.DataFrame({"ts": [utc(t) for t in times], "open": 1.0})
    kept = minute_prices.regular_hours(bars, sessions_frame())
    assert [t.strftime("%d %H:%M") for t in kept["ts"]] == ["30 13:30", "30 19:59", "03 16:59"]


def test_fetch_bars_asks_for_fully_adjusted_prices_and_retries_when_refused():
    from trade_signal.brokers.alpaca import AlpacaError, Bar

    class Client:
        def __init__(self):
            self.calls = []

        def bars(self, symbol, start, end, adjustment="split"):
            self.calls.append(adjustment)
            if len(self.calls) == 1:
                raise AlpacaError("too many requests", status=429)
            return [Bar(datetime(2017, 6, 30, 14, 0, tzinfo=timezone.utc), 10, 11, 9, 10.5, 100)]

    client, waits = Client(), []
    start = datetime(2017, 6, 30, 14, tzinfo=timezone.utc)
    frame = minute_prices.fetch_bars(client, "ABC", start, start, pause=waits.append)
    assert client.calls == ["all", "all"] and waits == [10]
    assert frame.loc[0, "ts"] == utc("2017-06-30 14:00") and frame.loc[0, "high"] == 11


# --- One filing ----------------------------------------------------------------------


def minutes(*clock_times: str) -> np.ndarray:
    return np.array([f"2017-06-30T{t}" for t in clock_times], dtype="datetime64[s]")


def test_entry_is_the_first_bar_starting_five_minutes_or_more_after_acceptance():
    times = minutes("14:00", "14:04", "14:05", "14:06", "14:20")
    accepted = np.datetime64("2017-06-30T14:00:30")
    assert study.entry_index(times, accepted, 5) == 3  # 14:05 starts 4.5 minutes after
    assert study.entry_index(times, accepted, 1) == 1
    assert study.entry_index(times, np.datetime64("2017-06-30T14:16:00"), 5) is None


def test_trailing_exit_follows_the_high_and_sells_at_the_stop_or_a_lower_open():
    opens = np.array([10.0, 10.2, 11.0, 10.9, 9.0])
    highs = np.array([10.3, 11.0, 11.1, 10.9, 9.1])
    lows = np.array([9.9, 10.1, 10.8, 10.6, 8.9])
    # 5% stop: peak 11.1 after the third bar, stop 10.545; the next bar's low of 10.6 holds,
    # the last bar opens below the stop and sells at its open.
    assert study.trailing_exit(opens, highs, lows, 0, 5.0) == (4, 9.0)
    # 3% stop: after the third bar the stop is 11.1 * 0.97 = 10.767, hit by the low of 10.6.
    bar, price = study.trailing_exit(opens, highs, lows, 0, 3.0)
    assert bar == 3 and price == pytest.approx(10.767)
    # A stop is judged against the high before the bar: the first bar's own high does not count.
    assert study.trailing_exit(opens, highs, lows, 0, 1.0) == (0, pytest.approx(9.9))
    assert study.trailing_exit(opens[:3], highs[:3], lows[:3], 0, 5.0) is None


def test_filing_outcome_measures_return_above_the_benchmark_after_costs():
    event = pd.Series(
        {"accepted": utc("2017-06-30 14:00:30"), "symbol": "ABC", "entry_day": "2017-06-30", "exit_day": "2017-07-07"}
    )
    bars = {
        "ts": minutes("14:00", "14:02", "14:06", "14:07", "14:08"),
        "open": np.array([9.8, 9.9, 10.0, 10.5, 10.0]),
        "high": np.array([9.9, 10.0, 10.6, 10.6, 10.0]),
        "low": np.array([9.8, 9.9, 10.0, 10.4, 9.5]),
    }
    benchmark = study.Benchmark(
        pd.DataFrame(
            {"ts": [utc(f"2017-06-30 14:{m:02d}") for m in range(10)],
             "open": [100.0 + m for m in range(10)], "close": [100.5 + m for m in range(10)]}
        )
    )
    daily_close = pd.DataFrame({"ABC": [10.4, 11.0], "IWM": [106.0, 108.12]}, index=["2017-06-30", "2017-07-07"])

    result = study.filing_outcome(event, bars, benchmark, daily_close)

    # Bought at 14:06 for 10.00 while the benchmark opened that minute at 106.
    assert result["entry_price"] == 10.0 and result["wait_minutes"] == 5.5
    assert result["hold_5"] == pytest.approx(100 * (11.0 / 10.0 - 108.12 / 106.0) - 0.4)  # +7.6
    assert result["same_day"] == pytest.approx(100 * (10.4 / 10.0 - 106.0 / 106.0) - 0.4)  # +3.6
    # The 1-minute purchase is the 14:02 bar: 9.90, benchmark 102.
    assert result["fast_hold_5"] == pytest.approx(100 * (11.0 / 9.9 - 108.12 / 102.0) - 0.4)
    # 5% stop: peak 10.6, stop 10.07, hit at 14:08, sold at that bar's open of 10.00;
    # the benchmark closed that minute at 108.5.
    assert result["stopped_5"] is True
    assert result["trail_5"] == pytest.approx(100 * (10.0 / 10.0 - 108.5 / 106.0) - 0.4)
    # 8% stop: 10.6 * 0.92 = 9.752, crossed inside the 14:08 bar (low 9.50): sold at 9.752.
    assert result["trail_8"] == pytest.approx(100 * (9.752 / 10.0 - 108.5 / 106.0) - 0.4)

    # Elevator: high of 10.60 gives a trigger of 10.441, crossed at 14:07 while well in profit.
    assert result["elevator_sold_by"] == "elevator" and result["elevator_sessions"] == 1
    assert result["elevator"] == pytest.approx(100 * (10.441 / 10.0 - 107.5 / 106.0) - 0.4)
    assert "elevator_scaled" not in result  # two days of prices are too few to scale by

    never_traded = dict(bars, ts=minutes("13:50", "13:51", "13:52", "13:53", "13:54"))
    assert study.filing_outcome(event, never_traded, benchmark, daily_close) == {}


def test_a_filing_whose_stop_is_never_hit_gets_the_holding_result():
    event = pd.Series(
        {"accepted": utc("2017-06-30 14:00:00"), "symbol": "ABC", "entry_day": "2017-06-30", "exit_day": "2017-07-07"}
    )
    bars = {"ts": minutes("14:05"), "open": np.array([10.0]), "high": np.array([10.1]), "low": np.array([9.95])}
    benchmark = study.Benchmark(pd.DataFrame({"ts": [utc("2017-06-30 14:05")], "open": [100.0], "close": [100.0]}))
    daily_close = pd.DataFrame({"ABC": [10.0, 10.5], "IWM": [100.0, 101.0]}, index=["2017-06-30", "2017-07-07"])
    result = study.filing_outcome(event, bars, benchmark, daily_close)
    assert result["stopped_3"] is False and result["trail_3"] == result["hold_5"] == pytest.approx(3.6)


# --- All filings ---------------------------------------------------------------------


def test_next_open_outcomes_use_daily_prices_for_filings_outside_the_window():
    prices = daily_prices()
    prices["open"].loc["2017-06-30", ["ABC", "IWM"]] = [10.0, 100.0]
    prices["close"].loc["2017-07-07", ["ABC", "IWM"]] = [10.8, 102.0]
    events = pd.DataFrame(
        {
            "accession": ["evening", "early", "in-hours"],
            "accepted": [utc("2017-06-29 23:00"), utc("2017-06-30 11:00"), utc("2017-06-30 14:00")],
            "symbol": "ABC", "window": [AFTER_WINDOW, BEFORE_OPEN, MARKET],
            "entry_day": "2017-06-30", "exit_day": "2017-07-07",
        }
    )
    outside = study.next_open_outcomes(events, prices)
    # The evening and the early filing lead to the same purchase: counted once.
    assert outside["accession"].tolist() == ["evening"]
    assert outside["next_open"].iloc[0] == pytest.approx(100 * (1.08 - 1.02) - 0.4)


def monthly_values(mean_by_month: dict[str, float]) -> tuple[pd.Series, pd.Series]:
    """Three filings a month, spread around the month's mean."""
    values, accepted = [], []
    for month, mean in mean_by_month.items():
        for day, shift in ((5, -1.0), (15, 0.0), (25, 1.0)):
            values.append(mean + shift)
            accepted.append(utc(f"{month}-{day:02d} 15:00"))
    return pd.Series(values), pd.Series(accepted)


def test_summary_splits_the_periods_and_the_pass_rule_needs_both():
    months = {"2020-01": 0.5, "2020-02": 0.7, "2020-03": 0.6, "2023-01": 1.0, "2023-02": 1.2, "2023-03": 0.9, "2023-04": 1.1}
    summary = study.summarise(*monthly_values(months))
    assert summary["early"]["filings"] == 9 and summary["late"]["filings"] == 12
    assert summary["early"]["mean"] == pytest.approx(0.6, abs=0.05)
    assert summary["late"]["t"] > 2
    assert study.passes(summary)

    # Positive but too uncertain in the late period: fail.
    noisy = study.summarise(*monthly_values({**months, "2023-01": 9.0, "2023-02": -8.0, "2023-03": 4.0, "2023-04": -3.0}))
    assert noisy["late"]["mean"] > 0 and noisy["late"]["t"] < 2 and not study.passes(noisy)

    # Strong late period but a losing early period: fail.
    lost_early = study.summarise(*monthly_values({**months, "2020-01": -2.0, "2020-02": -1.0, "2020-03": -1.5}))
    assert not study.passes(lost_early)


def test_the_study_refuses_to_run_on_partial_data(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "MINUTE_DIR", tmp_path)
    events = pd.DataFrame({"accession": ["a", "b"], "window": [MARKET, MARKET]})

    monkeypatch.setattr(study, "filings_to_fetch", lambda conn: [("x", "1")])
    assert "no time yet" in study.missing_data(None, events)

    monkeypatch.setattr(study, "filings_to_fetch", lambda conn: [])
    (tmp_path / "done_filings.txt").write_text("a\n")
    assert "no minute prices yet" in study.missing_data(None, events)

    (tmp_path / "done_filings.txt").write_text("a\nb\n")
    assert study.missing_data(None, events) is None


# --- Elevator exit (exploratory) -----------------------------------------------------


def test_elevator_sells_on_a_drop_from_the_high_only_when_in_profit():
    # Bought at 10.00: hard stop 9.80, and a sale must fetch 10.05 or more.
    opens = np.array([10.0, 10.1, 10.4, 10.3, 10.2])
    highs = np.array([10.1, 10.4, 10.5, 10.3, 10.2])
    lows = np.array([9.95, 10.05, 10.3, 10.2, 10.1])
    # High of 10.50 after the third bar: trigger 10.3425. The fourth bar opens below it.
    assert study.elevator_exit(opens, highs, lows, 0, 1.5, 0.5, 2.0) == (3, 10.3, "elevator")
    # A wider drop is never reached.
    assert study.elevator_exit(opens, highs, lows, 0, 5.0, 0.5, 2.0) is None


def test_elevator_ignores_a_drop_at_a_loss_and_leaves_it_to_the_hard_stop():
    opens = np.array([10.0, 10.02, 9.9, 9.75])
    highs = np.array([10.03, 10.02, 9.9, 9.78])
    lows = np.array([9.98, 9.85, 9.82, 9.7])
    # The second bar falls 1.5% below the high of 10.03, but selling there would lose money.
    # The last bar opens below the 9.80 stop and sells at its open.
    assert study.elevator_exit(opens, highs, lows, 0, 1.5, 0.5, 2.0) == (3, 9.75, "hard_stop")


def test_typical_move_uses_the_twenty_days_before_and_needs_all_of_them():
    days = [f"2020-01-{day:02d}" for day in range(1, 24)]
    closes = pd.DataFrame({"ABC": [100 * 1.01**k for k in range(23)]}, index=days)
    closes.loc[days[21:], "ABC"] = 500.0  # the purchase day and later must not count
    assert study.typical_move_pct(closes, "ABC", days[21]) == pytest.approx(1.0)
    assert np.isnan(study.typical_move_pct(closes, "ABC", days[20]))

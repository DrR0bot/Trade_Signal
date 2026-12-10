"""Tests for the combined model's inputs and rule: nothing may come from after the filing day."""

import numpy as np
import pandas as pd

from trade_signal.research import combined_model as cm
from trade_signal.research import model_features as mf
from trade_signal.research.event_study import HORIZONS


def day(text: str) -> np.datetime64:
    return np.datetime64(pd.Timestamp(text).to_datetime64())


def test_any_within_includes_the_filing_day_and_ignores_later_dates():
    dates = pd.to_datetime(["2020-01-01", "2020-07-01"]).to_numpy()
    assert mf._any_within(dates, day("2020-06-29"), 180)  # 1 January is 180 days before
    assert not mf._any_within(dates, day("2020-06-30"), 180)  # 181 days; 1 July is still to come
    assert mf._any_within(dates, day("2020-07-01"), 180)  # the same day counts
    assert not mf._any_within(None, day("2020-07-01"), 180)


def test_owner_flags_use_the_same_company_and_only_earlier_filings():
    filings = pd.DataFrame({
        "issuer_cik": ["1", "1", "2"],
        "owner_ciks": ["A", "B,C", "A"],
        "filing_date": ["2020-06-01", "2020-06-01", "2020-06-01"],
    })
    form3 = pd.DataFrame({"owner_cik": ["A", "C"], "issuer_cik": ["1", "1"], "filing_date": ["2020-03-01", "2019-01-01"]})
    sales = pd.DataFrame({
        "owner_cik": ["B", "D", "E", "F", "A"],
        "issuer_cik": ["1", "1", "1", "1", "2"],
        "filing_date": ["2019-08-01", "2020-05-01", "2020-02-01", "2020-06-02", "2020-06-01"],
    })
    flags = mf.owner_flags(filings, form3, sales)
    assert flags["new_insider"].tolist() == [True, False, False]  # C's Form 3 is too old; A is new only at company 1
    assert flags["buyer_sold_12m"].tolist() == [False, True, True]  # B sold ten months before; A sold company 2 that day
    # Company 1, 90 days: D counts; E is 121 days back; F sold after the filing day; B is an owner of filing 2
    assert flags["others_sold_90d"].tolist() == [1, 1, 0]


def test_same_price_group_needs_another_owner_same_date_and_price():
    purchases = pd.DataFrame({
        "issuer_cik": ["1", "1", "1", "1", "2"],
        "first_trade_date": ["2020-01-02"] * 4 + ["2020-01-02"],
        "owner_ciks": ["A", "B", "C", "A", "Z"],
        "avg_price": [10.00, 10.005, 10.50, 10.00, 10.00],
    })
    filings = purchases.iloc[[0, 2, 4]].reset_index(drop=True)
    assert mf.same_price_group(filings, purchases).tolist() == [True, False, False]


def prices_for(closes: list[float], raw: list[float] | None = None) -> dict[str, pd.DataFrame]:
    index = pd.bdate_range("2020-01-01", periods=len(closes)).strftime("%Y-%m-%d")
    close = pd.DataFrame({"X": closes}, index=index)
    return {"close": close, "open": close, "raw_close": pd.DataFrame({"X": raw or closes}, index=index)}


def test_price_features_stop_at_the_filing_day():
    closes = [10.0] * 70 + [11.0] + [50.0] * 5  # the jump to 50 comes after the filing day
    prices = prices_for(closes)
    index = prices["close"].index
    volume = {
        "volume": pd.DataFrame({"X": [1000.0] * 70 + [3000.0] + [9e9] * 5}, index=index),
        "vwap": pd.DataFrame({"X": [10.0] * 76}, index=index),
    }
    events = pd.DataFrame({"symbol": ["X"], "filing_date": [index[70]], "value": [10_000.0]})
    out = mf.price_features(events, prices, volume).iloc[0]
    assert np.isclose(out["change_5"], 10.0)
    assert np.isclose(out["log_price"], np.log(11.0))
    expected_dollars = (19 * 10_000 + 30_000) / 20
    assert np.isclose(out["log_dollar_volume"], np.log(expected_dollars))
    assert np.isclose(out["value_to_dollar_volume"], 100 * 10_000 / expected_dollars)
    assert out["vol_60"] > 0


def test_price_features_need_enough_history():
    prices = prices_for([10.0, 10.5, 11.0])
    index = prices["close"].index
    volume = {"volume": pd.DataFrame({"X": [1.0] * 3}, index=index), "vwap": pd.DataFrame({"X": [1.0] * 3}, index=index)}
    events = pd.DataFrame({"symbol": ["X", "Y"], "filing_date": [index[2], index[2]], "value": [1.0, 1.0]})
    out = mf.price_features(events, prices, volume)
    assert out[["vol_60", "change_5", "log_dollar_volume"]].isna().all().all()
    assert out["log_price"].isna().tolist() == [False, True]  # Y has no prices


def test_release_features_use_the_last_release_on_or_before_the_filing_day():
    company = pd.DataFrame({
        "issuer_cik": ["1"] * 4,
        "form": ["10-Q", "8-K", "10-Q", "8-K"],
        "filing_date": ["2020-02-10", "2020-01-08", "2020-05-11", "2020-04-08"],
        "report_date": ["2019-12-31", "2020-01-08", "2020-03-31", "2020-04-08"],
        "items": ["", "2.02", "", "2.02"],
    })
    index = pd.bdate_range("2020-01-01", "2020-05-29").strftime("%Y-%m-%d")
    close = pd.DataFrame({"X": np.linspace(10, 20, len(index))}, index=index)
    events = pd.DataFrame({"symbol": ["X", "X"], "issuer_cik": ["1", "1"], "filing_date": ["2020-04-07", "2020-04-08"]})
    out = mf.release_features(events, company, close)
    assert out["days_since_release"].tolist() == [90.0, 0.0]  # 8 January; then the release day itself
    before = close.loc["2020-01-07", "X"]
    assert np.isclose(out["move_since_release"].iloc[0], 100 * (close.loc["2020-04-07", "X"] / before - 1))


def test_market_value_prefers_the_cover_page_and_ignores_later_filings():
    shares = pd.DataFrame({
        "issuer_cik": ["1", "1", "1", "2"],
        "source": ["cover", "cover", "balance", "balance"],
        "end": ["2020-01-31", "2020-04-30", "2020-03-31", "2019-12-31"],
        "filed": ["2020-02-10", "2020-05-10", "2020-05-01", "2020-02-01"],
        "shares": [100.0, 200.0, 999.0, 50.0],
    })
    events = pd.DataFrame({"issuer_cik": ["1", "1", "2", "3"], "filing_date": ["2020-05-09", "2020-05-10", "2020-03-01", "2020-03-01"]})
    value = mf.market_value(events, shares, pd.Series([2.0, 2.0, 4.0, 4.0]))
    assert value.tolist()[:3] == [200.0, 400.0, 200.0]
    assert np.isnan(value.iloc[3])


def synthetic_events(n: int = 4000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.to_datetime("2016-01-04") + pd.to_timedelta(rng.integers(0, 3900, n), unit="D")
    frame = pd.DataFrame({"filing_date": dates.strftime("%Y-%m-%d")})
    for column in mf.NUMBERS:
        frame[column] = rng.normal(size=n)
    for column in mf.CATEGORIES:
        frame[column] = pd.Categorical(rng.choice(np.array(["a", "b", "c", np.nan], dtype=object), size=n))
    frame["value"] = rng.uniform(1e4, 1e6, n)
    signal = 3 * (frame["vol_60"] > 1)
    for horizon in HORIZONS:
        frame[f"capped_{horizon}"] = signal + rng.normal(scale=2, size=n)
    frame["excess_20"] = frame["capped_20"]
    return frame


def test_model_learns_a_planted_signal_and_selects_on_it():
    events = synthetic_events()
    rounds, errors = cm.choose_rounds(events)
    assert 1 <= rounds <= cm.MAX_ROUNDS and len(errors) == cm.MAX_ROUNDS
    train = events[cm.between(events, cm.TRAIN_FROM, cm.TRAIN_TO)]
    model, cutoff = cm.fit_and_cutoff(train, rounds)
    chosen = train[model.predict(train[mf.FEATURES]) >= cutoff]
    assert (chosen["vol_60"] > 1).mean() > 0.9


def test_verdict_needs_every_condition():
    events = synthetic_events(n=6000)
    good = events[events["vol_60"] > 1].assign(**{"capped_20": lambda f: f["capped_20"].abs() + 1})
    base = events[events["vol_60"] <= 1]
    result = cm.verdict(good, base)
    assert result["passes"] and all(result["conditions"].values())
    few = cm.verdict(good.head(100), base)
    assert not few["passes"] and not few["conditions"][f"{cm.MIN_EVENTS} or more events"]

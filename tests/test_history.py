"""Historical study: SEC data sets, daily prices, features and returns after a filing."""

import zipfile
from datetime import date

import numpy as np
import pandas as pd
import pytest

from trade_signal.brokers.alpaca import AlpacaError
from trade_signal.research import event_study
from trade_signal.research.daily_prices import clean_symbol, fetch_chunk
from trade_signal.research.history import quarter_tables
from trade_signal.research.sec_history import quarter_links


def test_quarter_links_are_read_from_the_sec_page():
    page = (
        '<a href="/files/new-folder/data/insider-transactions-data-sets/2026q3_form345.zip">x</a>'
        '<a href="/files/structureddata/data/insider-transactions-data-sets/2016q1_form345.zip">y</a>'
        '<a href="/files/other.zip">z</a>'
    )
    assert quarter_links(page) == {
        "2026q3": "https://www.sec.gov/files/new-folder/data/insider-transactions-data-sets/2026q3_form345.zip",
        "2016q1": "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2016q1_form345.zip",
    }


def tsv(header: str, *rows: str) -> str:
    return "\n".join([header.replace(" ", "\t"), *(row.replace(" | ", "\t") for row in rows)]) + "\n"


def test_quarter_tables_keep_open_market_purchases_on_form_4(tmp_path):
    path = tmp_path / "2024q1.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "SUBMISSION.tsv",
            tsv(
                "ACCESSION_NUMBER FILING_DATE DOCUMENT_TYPE ISSUERCIK ISSUERNAME ISSUERTRADINGSYMBOL AFF10B5ONE",
                "a-1 | 05-MAR-2024 | 4 | 0001 | Lakeland Corp | lkfn | 0",
                "a-2 | 06-MAR-2024 | 4/A | 0001 | Lakeland Corp | LKFN | 0",
                "a-3 | 07-MAR-2024 | 4 | 0002 | Seller Inc | SELL | 1",
            ),
        )
        archive.writestr(
            "NONDERIV_TRANS.tsv",
            tsv(
                "ACCESSION_NUMBER TRANS_DATE TRANS_CODE TRANS_SHARES TRANS_PRICEPERSHARE TRANS_ACQUIRED_DISP_CD SHRS_OWND_FOLWNG_TRANS",
                "a-1 | 01-MAR-2024 | P | 1000 | 50.0 | A | 11000",
                "a-1 | 04-MAR-2024 | P | 500 | 52.0 | A | 11500",
                "a-1 | 04-MAR-2024 | A | 900 | 0 | A | 12400",  # a grant: not a purchase
                "a-2 | 04-MAR-2024 | P | 500 | 52.0 | A | 11500",  # amendment: ignored
                "a-3 | 06-MAR-2024 | S | 700 | 10.0 | D | 0",
            ),
        )
        archive.writestr(
            "REPORTINGOWNER.tsv",
            tsv(
                "ACCESSION_NUMBER RPTOWNERCIK RPTOWNERNAME RPTOWNER_RELATIONSHIP RPTOWNER_TITLE",
                "a-1 | 900 | DOE JANE | Director,Officer | CFO",
                "a-3 | 901 | BIG FUND LP | TenPercentOwner | ",
            ),
        )
        archive.writestr(
            "FOOTNOTES.tsv",
            tsv("ACCESSION_NUMBER FOOTNOTE_TXT", "a-1 | Shares bought in the issuer's public offering."),
        )

    filings, owner_months, counts = quarter_tables(path)

    assert counts == {"quarter": "2024q1", "form4_filings": 2, "purchase_filings": 1}
    (row,) = filings.to_dict("records")
    assert (row["accession"], row["ticker"], row["filing_date"]) == ("a-1", "LKFN", "2024-03-05")
    assert (row["shares"], row["value"], row["owned_after"]) == (1500, 76_000, 11_500)
    assert (row["first_trade_date"], row["last_trade_date"]) == ("2024-03-01", "2024-03-04")
    assert (row["is_officer"], row["is_director"], row["is_ten_percent"], row["is_10b5_1"]) == (1, 1, 0, 0)
    assert (row["owner_ciks"], row["officer_title"], row["mentions_offering"]) == ("900", "CFO", 1)
    assert sorted(owner_months.itertuples(index=False, name=None)) == [("900", 2024, 3), ("901", 2024, 3)]


def test_clean_symbol():
    tickers = (" lkfn ", "BRK-B", "BF/B", "NONE1", "NYSE: ABC", "", None, float("nan"))
    assert [clean_symbol(t) for t in tickers] == ["LKFN", "BRK.B", "BF.B", None, None, None, None, None]


def test_trader_type_follows_the_three_year_rule():
    june_every_year = {2021: {6}, 2022: {6, 9}, 2023: {6}}
    different_months = {2021: {2}, 2022: {6}, 2023: {11}}
    assert event_study.trader_type(june_every_year, 2024) == "routine"
    assert event_study.trader_type(different_months, 2024) == "opportunistic"
    assert event_study.trader_type({2022: {6}, 2023: {6}}, 2024) == "unclassified"  # two years only
    assert event_study.trader_type(june_every_year, 2023) == "unclassified"  # judged on the past only

    history = {"1": june_every_year, "2": different_months}
    assert event_study.filing_trader_type("1", 2024, history) == "routine"
    assert event_study.filing_trader_type("1,2", 2024, history) == "opportunistic"
    assert event_study.filing_trader_type("3", 2024, history) == "unclassified"


def test_buyers_in_window_counts_distinct_insiders_over_30_days():
    filings = pd.DataFrame(
        {
            "symbol": ["AAA", "AAA", "AAA", "AAA", "BBB"],
            "filing_day": pd.to_datetime(["2024-01-02", "2024-01-10", "2024-01-20", "2024-03-01", "2024-01-10"]),
            "owner_ciks": ["1", "2", "1,3", "4", "9"],
        }
    )
    assert list(event_study.buyers_in_window(filings)) == [1, 2, 3, 1, 1]


def price_tables(days: int = 8) -> dict[str, pd.DataFrame]:
    """AAA rises 1 a day from 10; IWM stays at 100; GAP has no trade on the third day."""
    index = pd.Index([f"2024-01-{day:02d}" for day in range(2, 2 + days)], name="date")
    aaa = np.arange(10.0, 10.0 + days)
    gap = np.array([20.0, 20.0, np.nan, 26.0, 26.0, 26.0, 26.0, 26.0][:days])
    table = pd.DataFrame({"AAA": aaa, "GAP": gap, "IWM": 100.0}, index=index)
    return {"open": table, "close": table + pd.DataFrame({"AAA": 0.5, "GAP": 0.0, "IWM": 1.0}, index=index), "raw_close": table}


def test_forward_returns_buy_at_the_next_open_and_subtract_the_benchmark(monkeypatch):
    monkeypatch.setattr(event_study, "HORIZONS", (1, 2, 5))
    events = pd.DataFrame({"symbol": ["AAA", "GAP", "AAA"], "filing_date": ["2024-01-02", "2024-01-02", "2024-01-09"]})
    result = event_study.forward_returns(events, price_tables())

    first = result.iloc[0]  # filed 2 January: bought at the open of 3 January, at 11
    assert first["entry_price"] == 11
    assert first["excess_1"] == pytest.approx(100 * (11.5 / 11 - 1) - 1.0)  # benchmark gained 1%
    assert first["excess_5"] == pytest.approx(100 * (15.5 / 11 - 1) - 1.0)
    # GAP did not trade on its second day: it is valued at its last close.
    assert result.iloc[1]["excess_2"] == pytest.approx(100 * (20 / 20 - 1) - 1.0)
    # Filed on the last day with prices: no purchase is possible yet.
    assert np.isnan(result.iloc[2]["entry_price"]) and np.isnan(result.iloc[2]["excess_1"])


def test_build_events_cleans_and_merges_filings(monkeypatch):
    monkeypatch.setattr(event_study, "HORIZONS", (1, 5))
    base = dict(
        filing_date="2024-01-03", issuer_name="Triple A", ticker="AAA", is_10b5_1=0, mentions_offering=0,
        shares=100.0, owned_after=1100.0, last_trade_date="2024-01-02", is_officer=0, is_director=1, is_ten_percent=0,
    )
    filings = pd.DataFrame(
        [
            dict(base, accession="a-1", owner_ciks="1", avg_price=10.2, value=1020.0),
            dict(base, accession="a-2", owner_ciks="2", avg_price=10.1, value=1010.0, is_officer=1),
            dict(base, accession="a-3", owner_ciks="3", avg_price=25_000.0, value=2_500_000.0),  # not the common stock
            dict(base, accession="a-4", owner_ciks="4", avg_price=10.0, value=1000.0, ticker="UNKNOWN"),
        ]
    )
    owner_months = pd.DataFrame({"owner_cik": ["1"] * 3, "year": [2021, 2022, 2023], "month": [1, 5, 9]})

    events, steps = event_study.build_events(filings, owner_months, price_tables())

    assert [count for _step, count in steps] == [4, 3, 2, 1, 1]
    (event,) = events.to_dict("records")
    assert (event["symbol"], event["value"], event["n_filings"], event["buyers_30d"]) == ("AAA", 2030.0, 2, 2)
    assert (event["role"], event["trader"], event["delay_days"]) == ("officer", "opportunistic", 1)
    assert event["stake_increase_pct"] == pytest.approx(10.0)
    assert event["entry_price"] == 12  # open of 4 January


class FakeBars:
    def __init__(self, failures: int = 0):
        self.failures, self.calls = failures, []

    def daily_bars(self, symbols, start, end, adjustment):
        if self.failures:
            self.failures -= 1
            raise AlpacaError("Alpaca returned HTTP 429", status=429)
        self.calls.append(adjustment)
        price = 5.0 if adjustment == "all" else 10.0  # a later 2-for-1 split halves the adjusted price
        return {"AAA": [{"t": "2024-01-02T05:00:00Z", "o": price, "c": price + 1}]}


def test_fetch_chunk_joins_adjusted_and_raw_prices_and_waits_when_refused():
    client, waits = FakeBars(failures=2), []
    frame = fetch_chunk(client, ["AAA", "ZZZ"], date(2024, 1, 1), date(2024, 1, 31), pause=waits.append)
    assert frame.to_dict("records") == [
        {"symbol": "AAA", "date": "2024-01-02", "open": 5.0, "close": 6.0, "raw_close": 11.0}
    ]
    assert client.calls == ["all", "raw"] and waits == [10, 20]

    with pytest.raises(AlpacaError):  # a refusal that waiting cannot cure is passed on
        broken = FakeBars()
        broken.daily_bars = lambda *args: (_ for _ in ()).throw(AlpacaError("bad request", status=400))
        fetch_chunk(broken, ["AAA"], date(2024, 1, 1), date(2024, 1, 31), pause=waits.append)

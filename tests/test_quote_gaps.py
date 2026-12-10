"""Tests for the bid-ask gap measurement: which quotes, the download, and the costs."""

import sqlite3
from datetime import datetime, timezone

import pandas as pd
import pytest

from tests.test_intraday import sessions_frame, utc
from tests.test_research import FakeResponse, FakeSession
from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError, Quote
from trade_signal.research import quote_gaps as gaps
from trade_signal.research.minute_prices import AFTER_WINDOW, MARKET


def test_quote_before_takes_the_newest_usable_quote():
    quotes = [
        {"t": "2018-02-06T15:41:59.5Z", "bp": 3.86, "ap": 3.85},  # bid above ask
        {"t": "2018-02-06T15:41:58Z", "bp": 0, "ap": 3.85},  # no bid
        {"t": "2018-02-06T15:41:52.989402123Z", "bp": 3.80, "ap": 3.85},
        {"t": "2018-02-06T15:41:10Z", "bp": 3.70, "ap": 3.90},
    ]
    session = FakeSession([FakeResponse({"quotes": quotes}), FakeResponse({"quotes": None})])
    client = AlpacaClient("PKTEST", "s", session=session)
    moment = datetime(2018, 2, 6, 15, 42, tzinfo=timezone.utc)
    since = datetime(2018, 2, 6, 14, 30, tzinfo=timezone.utc)

    quote = client.quote_before("VSI", moment, since)
    assert (quote.bid, quote.ask) == (3.80, 3.85) and quote.time.minute == 41
    url, params = session.calls[0]
    assert url.endswith("/v2/stocks/VSI/quotes")
    assert params == {"start": "2018-02-06T14:30:00Z", "end": "2018-02-06T15:42:00Z", "feed": "sip", "limit": 10, "sort": "desc"}
    assert client.quote_before("VSI", moment, since) is None


def test_two_quotes_are_wanted_for_each_filing_the_study_bought():
    events = pd.DataFrame(
        {
            "accession": ["bought", "never-traded", "evening"], "symbol": ["ABC", "DEF", "ABC"],
            "window": [MARKET, MARKET, AFTER_WINDOW],
            "entry_open": utc("2017-06-29 13:30"), "exit_day": "2017-07-06", "exit_close": utc("2017-07-06 20:00"),
        }
    )
    outcomes = pd.DataFrame(
        {"accession": ["bought", "never-traded"], "bought": [1, 0], "entry_time": ["2017-06-29 14:06:00+00:00", "NaT"]}
    )
    moments = gaps.quote_moments(events, outcomes, sessions_frame())
    assert moments.to_dict("records") == [
        {"accession": "bought", "symbol": "ABC", "side": "entry",
         "moment": utc("2017-06-29 14:06"), "since": utc("2017-06-29 13:30")},
        {"accession": "bought", "symbol": "ABC", "side": "exit",
         "moment": utc("2017-07-06 20:00"), "since": utc("2017-07-06 13:30")},
    ]


class FakeQuotes:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def quote_before(self, symbol, moment, since):
        self.asked.append((symbol, moment))
        answer = self.answers[symbol].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def moments_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "accession": ["a", "a", "b"], "symbol": ["ABC", "ABC", "GONE"], "side": ["entry", "exit", "entry"],
            "moment": utc("2017-06-29 14:06"), "since": utc("2017-06-29 13:30"),
        }
    )


def test_download_stores_every_answer_and_asks_only_once(capsys):
    when = datetime(2017, 6, 29, 14, 5, tzinfo=timezone.utc)
    client = FakeQuotes({"ABC": [Quote(9.9, 10.1, when), None], "GONE": [AlpacaError("unknown", status=404)]})
    conn = sqlite3.connect(":memory:", check_same_thread=False)

    gaps.download(conn, lambda: client, moments_frame(), workers=1)
    stored = conn.execute("SELECT accession, side, bid, ask FROM quote_gaps ORDER BY 1, 2").fetchall()
    assert stored == [("a", "entry", 9.9, 10.1), ("a", "exit", None, None), ("b", "entry", None, None)]

    gaps.download(conn, lambda: client, moments_frame(), workers=1)
    assert len(client.asked) == 3 and "3 quotes already stored, 0 to fetch" in capsys.readouterr().out


def test_a_refused_request_is_retried_and_a_real_failure_is_raised():
    item = next(moments_frame().itertuples(index=False))
    when = datetime(2017, 6, 29, 14, 5, tzinfo=timezone.utc)
    waits: list = []
    busy = FakeQuotes({"ABC": [AlpacaError("slow down", status=429), Quote(9.9, 10.1, when)]})
    assert gaps.fetch_quote(busy, item, pause=waits.append)[2:4] == (9.9, 10.1) and waits == [10]

    with pytest.raises(AlpacaError):
        gaps.fetch_quote(FakeQuotes({"ABC": [AlpacaError("forbidden", status=403)]}), item, pause=waits.append)


def test_the_cost_is_half_of_each_gap_and_replaces_the_flat_assumption():
    conn = sqlite3.connect(":memory:")
    conn.execute(gaps._SCHEMA)
    conn.executemany(
        "INSERT INTO quote_gaps VALUES (?, ?, ?, ?, ?)",
        [("a", "entry", 9.95, 10.05, "t"), ("a", "exit", 19.9, 20.1, "t"), ("b", "entry", 9.0, 11.0, "t"),
         ("b", "exit", None, None, None)],
    )
    outcomes = pd.DataFrame(
        {"accession": ["a", "b", "c"], "bought": [1, 1, 0], "accepted": "2023-03-01 15:00:00+00:00", "hold_5": [1.0, 2.0, None]}
    )
    table = gaps.with_costs(outcomes, gaps.gaps(conn)).set_index("accession")

    assert list(table.index) == ["a", "b"]
    assert table.loc["a", ["entry_gap", "exit_gap", "cost"]].tolist() == pytest.approx([1.0, 1.0, 1.0])
    # 1.0% after the flat 0.4% is 1.4% before costs.
    assert table.loc["a", "own_cost"] == pytest.approx(0.4) and table.loc["a", "entry_cost_only"] == pytest.approx(0.9)
    assert table.loc["b", "entry_gap"] == pytest.approx(20.0) and pd.isna(table.loc["b", "cost"])

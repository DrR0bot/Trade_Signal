"""Tests for the report of what paper trading really cost."""

from datetime import datetime, timezone

import pytest

from trade_signal.brokers.alpaca import AlpacaError, Bar
from trade_signal.storage import db
from trade_signal.trading import costs, trades


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def bar(time: str, open_: float) -> Bar:
    return Bar(utc(time), open_, open_, open_, open_, 100)


class FakeBroker:
    def __init__(self, bars=(), orders=None, closes=None, fail=None):
        self._bars, self._orders, self._closes, self._fail = list(bars), orders or {}, closes or {}, fail
        self.bar_requests = []

    def bars(self, symbol, start, end, adjustment="split"):
        if self._fail:
            raise self._fail
        self.bar_requests.append((symbol, start, adjustment))
        return [b for b in self._bars if start <= b.time <= end]

    def order(self, order_id):
        return self._orders[order_id]

    def daily_bars(self, symbols, start, end, adjustment="all"):
        assert adjustment == "raw" and start == end
        close = self._closes.get(start.isoformat())
        return {symbols[0]: [{"c": close}]} if close else {}


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    trades.ensure_table(connection)
    yield connection
    connection.close()


def held(conn, accession="a-1", **fields):
    """A purchase of 10 shares on Wednesday 9 December 2026, ordered at 15:00:20 UTC (10:00 in New York)."""
    values = dict(
        symbol="ABC", state=trades.HOLDING, qty=10, bid=9.96, ask=10.04, limit_price=10.04,
        buy_submitted_at="2026-12-09T15:00:20+00:00", entry_price=10.03,
        entry_time="2026-12-09T15:00:21.5Z", stop_order_id="stop-1",
    )
    trades.save(conn, accession, **{**values, **fields})
    return trades.get(conn, accession)


MINUTES = [bar("2026-12-09T15:00:00", 9.90), bar("2026-12-09T15:01:00", 10.00), bar("2026-12-09T15:02:00", 10.10)]


def test_purchase_cost_is_measured_against_the_first_minute_after_the_order(conn):
    broker = FakeBroker(MINUTES)
    # Ordered at 15:00:20: the 15:00 minute had already begun, so the 15:01 open of 10.00 counts.
    assert costs.entry_cost_pct(broker, held(conn)) == pytest.approx(0.3)
    assert broker.bar_requests[0][2] == "raw"  # prices as traded, not adjusted for later splits


def test_purchase_cost_is_unknown_without_a_trade_to_compare_with(conn):
    after_hours = [bar("2026-12-09T21:30:00", 10.0)]  # 16:30 in New York
    assert costs.entry_cost_pct(FakeBroker(after_hours), held(conn, buy_submitted_at="2026-12-09T21:29:00+00:00")) is None
    assert costs.entry_cost_pct(FakeBroker(), held(conn, accession="a-2")) is None


def test_stop_sale_cost_is_measured_against_the_stop_price(conn):
    trade = held(conn, state=trades.CLOSED, reason="trailing_stop", exit_price=9.45, exit_time="2026-12-10T16:30:40.25Z")
    orders = {"stop-1": {"stop_price": "9.50"}}
    normal = FakeBroker([bar("2026-12-10T16:30:00", 9.60)], orders)
    assert costs.exit_cost_pct(normal, trade) == pytest.approx(100 * (1 - 9.45 / 9.50))
    # The stock had already fallen through the stop when that minute began: its open counts.
    gapped = FakeBroker([bar("2026-12-10T16:30:00", 9.47)], orders)
    assert costs.exit_cost_pct(gapped, trade) == pytest.approx(100 * (1 - 9.45 / 9.47))


def test_timed_sale_cost_is_measured_against_the_closing_price(conn):
    trade = held(conn, state=trades.CLOSED, reason="time_limit", exit_price=10.45, exit_time="2026-12-15T20:46:03Z")
    broker = FakeBroker(closes={"2026-12-15": 10.50})
    assert costs.exit_cost_pct(broker, trade) == pytest.approx(100 * (1 - 10.45 / 10.50))
    assert costs.exit_cost_pct(FakeBroker(), trade) is None  # the close is not published yet
    assert costs.exit_cost_pct(broker, held(conn, accession="a-2")) is None  # not sold


def test_trade_costs_list_every_purchase_and_survive_a_price_request_that_fails(conn):
    held(conn)
    trades.save(conn, "a-3", symbol="XYZ", state=trades.SKIPPED, reason="not tradable at Alpaca")
    (row,) = costs.trade_costs(conn, FakeBroker(MINUTES))
    assert row["symbol"] == "ABC" and row["quoted_gap"] == pytest.approx(0.8) and row["exit"] is None
    assert row["entry"] == pytest.approx(0.3)

    (row,) = costs.trade_costs(conn, FakeBroker(fail=AlpacaError("HTTP 403", status=403)))
    assert row["entry"] is None and "403" in row["problem"]


def test_alert_outcomes_say_why_alerts_were_not_bought(conn):
    reasons = {
        "a-1": (trades.HOLDING, None),
        "a-2": (trades.SKIPPED, "not bought within 30 minutes of the filing (last obstacle: bid and ask 16.26% apart)"),
        "a-3": (trades.WAITING, "no usable bid and ask"),
        "a-4": (trades.SKIPPED, "not bought within 30 minutes of the filing"),
        "a-5": (trades.WAITING, "daily budget used"),
        "a-6": (trades.SKIPPED, "not tradable at Alpaca"),
        "a-7": (trades.SKIPPED, "already holding ABC"),
        "a-8": None,  # the trader has not looked at it
    }
    for accession, trade in reasons.items():
        db.record(conn, accession=accession, form="4", accepted_at="", index_url="", status="alert")
        if trade:
            trades.save(conn, accession, symbol="ABC", state=trade[0], reason=trade[1])
    db.record(conn, accession="b-1", form="4", accepted_at="", index_url="", status="no_purchase")

    assert costs.alert_outcomes(conn) == {
        "bought": 1, costs.QUOTES: 2, costs.TOO_LATE: 1, costs.BUDGET: 1,
        costs.NOT_TRADABLE: 1, costs.OTHER: 1, costs.NOT_SEEN: 1,
    }


def test_report_prints_averages_and_warns_about_a_small_sample(capsys):
    rows = [
        {"symbol": "ABC", "state": "closed", "sold_by": "trailing_stop", "quoted_gap": 0.8, "entry": 0.3, "exit": 0.5},
        {"symbol": "XYZ", "state": "holding", "sold_by": "", "quoted_gap": None, "entry": 0.1, "exit": None},
    ]
    costs.print_report(rows, costs.Counter({"bought": 2, costs.QUOTES: 1}))
    printed = capsys.readouterr().out
    assert "Alerts so far: 3" in printed
    assert "Average purchase cost: +0.20% over 2 purchases" in printed
    assert "Average round trip:    +0.80% over 1 completed trades (the studies assume 0.4%)" in printed
    assert "Too few completed trades" in printed

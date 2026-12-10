"""Paper trader: what it buys, what it refuses, and how it sells."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError, Quote, Session
from trade_signal.storage import db
from trade_signal.trading import trades
from trade_signal.trading.executor import TradeSettings, buy_order_id, run_cycle

ET = ZoneInfo("America/New_York")
WED, THU, FRI, MON, TUE = "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15"


def at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET)


class FakeBroker:
    """Stands in for AlpacaClient: keeps orders in memory and fills them on request."""

    def __init__(self):
        self.is_open = True
        self.sessions = [Session(at(d, "09:30"), at(d, "16:00")) for d in (WED, THU, FRI, MON, TUE)]
        self.quote = Quote(9.98, 10.00, at(WED, "10:00"))
        self.cash = 2000.0
        self.untradable: set[str] = set()
        self.orders: dict[str, dict] = {}
        self.refuse_next: AlpacaError | None = None

    def clock(self):
        return {"is_open": self.is_open}

    def calendar(self, start: date, end: date):
        return [s for s in self.sessions if start <= s.open.date() <= end]

    def asset(self, symbol):
        return {"tradable": symbol not in self.untradable, "status": "active"}

    def latest_quote(self, symbol):
        return self.quote

    def account(self):
        return {"cash": str(self.cash), "non_marginable_buying_power": str(self.cash)}

    def submit_order(self, **fields):
        if self.refuse_next:
            error, self.refuse_next = self.refuse_next, None
            raise error
        order = {"id": f"order-{len(self.orders) + 1}", "status": "new", "filled_qty": "0", **fields}
        self.orders[order["id"]] = order
        return order

    def order(self, order_id):
        return self.orders[order_id]

    def order_by_client_id(self, client_order_id):
        matches = [o for o in self.orders.values() if o.get("client_order_id") == client_order_id]
        return matches[0] if matches else None

    def cancel_order(self, order_id):
        if self.orders[order_id]["status"] in ("new", "partially_filled"):
            self.orders[order_id]["status"] = "canceled"

    # Helpers for the tests
    def fill(self, order: dict, price: float, when: datetime):
        order.update(
            status="filled", filled_qty=order["qty"], filled_avg_price=str(price), filled_at=when.isoformat()
        )

    def fill_partly(self, order: dict, qty: int, price: float):
        order.update(status="partially_filled", filled_qty=str(qty), filled_avg_price=str(price))

    def of_type(self, kind: str) -> list[dict]:
        return [o for o in self.orders.values() if o["type"] == kind]


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


def add_alert(conn, accession: str, ticker: str, accepted: datetime, status: str = "alert"):
    db.record(
        conn, accession=accession, form="4", accepted_at=accepted.isoformat(), index_url="",
        status=status, ticker=ticker,
    )


def bought(conn, broker, accession="a-1", ticker="LKFN", price=9.99) -> dict:
    """An alert that has been bought and has its stop in place. Returns the stop order."""
    add_alert(conn, accession, ticker, at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    broker.fill(broker.order_by_client_id(buy_order_id(accession)), price, at(WED, "10:01:30"))
    run_cycle(conn, broker, now=at(WED, "10:02"))
    return broker.orders[trades.get(conn, accession)["stop_order_id"]]


# --- Buying --------------------------------------------------------------------------


def test_buys_an_alert_once_with_a_limit_order_at_the_ask(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    add_alert(conn, "a-2", "GAIA", at(WED, "10:00"), status="below_threshold")

    assert run_cycle(conn, broker, now=at(WED, "10:01"))["buy_placed"] == 1
    run_cycle(conn, broker, now=at(WED, "10:02"))

    (order,) = broker.orders.values()  # one order only: the small purchase is ignored
    assert order == {
        "id": "order-1", "status": "new", "filled_qty": "0",
        "symbol": "LKFN", "qty": "11", "side": "buy", "type": "limit",
        "limit_price": "10.00", "time_in_force": "day", "client_order_id": "ts-a-1-buy",
    }
    row = trades.get(conn, "a-1")
    assert (row["state"], row["qty"], row["bid"], row["ask"]) == ("buying", 11, 9.98, 10.00)


def test_a_filled_buy_gets_a_trailing_stop(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)
    assert (stop["type"], stop["trail_percent"], stop["time_in_force"]) == ("trailing_stop", "5.0", "gtc")
    assert (stop["side"], stop["qty"], stop["symbol"]) == ("sell", "11", "LKFN")
    row = trades.get(conn, "a-1")
    assert (row["state"], row["entry_price"], row["max_hold_sessions"]) == ("holding", 9.99, 5)


def test_filings_made_outside_market_hours_are_bought_after_the_open(conn):
    broker = FakeBroker()
    add_alert(conn, "early", "DGICA", at(THU, "08:48"))
    add_alert(conn, "evening", "BULL", at(WED, "17:30"))
    stats = run_cycle(conn, broker, now=at(THU, "09:31"))
    assert stats["buy_placed"] == 2


def test_an_alert_is_not_bought_late(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    add_alert(conn, "a-2", "BULL", at(WED, "08:00"))
    run_cycle(conn, broker, now=at(WED, "10:31"))
    assert broker.orders == {}
    for accession in ("a-1", "a-2"):
        row = trades.get(conn, accession)
        assert (row["state"], row["reason"]) == ("skipped", "not bought within 30 minutes of the filing")
    run_cycle(conn, broker, TradeSettings(max_entry_delay_minutes=600), now=at(WED, "10:32"))
    assert broker.orders == {}  # a skipped alert stays skipped


def test_a_wide_bid_ask_gap_delays_the_purchase(conn):
    broker = FakeBroker()
    broker.quote = Quote(9.00, 10.00, at(WED, "10:00"))
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    assert run_cycle(conn, broker, now=at(WED, "10:01"))["waiting"] == 1
    assert trades.get(conn, "a-1")["reason"] == "bid and ask 10.53% apart"

    broker.quote = Quote(9.98, 10.00, at(WED, "10:05"))
    assert run_cycle(conn, broker, now=at(WED, "10:05"))["buy_placed"] == 1


def test_a_gap_that_stays_wide_means_no_purchase(conn):
    broker = FakeBroker()
    broker.quote = None
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    run_cycle(conn, broker, now=at(WED, "10:31"))
    row = trades.get(conn, "a-1")
    assert row["state"] == "skipped" and "last obstacle: no usable bid and ask" in row["reason"]


def test_daily_budget_and_cash_limit_the_purchases(conn):
    broker = FakeBroker()
    for number, ticker in enumerate(("AAA", "BBB", "CCC", "DDD")):
        add_alert(conn, f"a-{number}", ticker, at(WED, "10:00"))
    stats = run_cycle(conn, broker, now=at(WED, "10:01"))
    assert (stats["buy_placed"], stats["waiting"]) == (3, 1)  # 3 x $110 is the day's $330
    assert trades.get(conn, "a-3")["reason"] == "daily budget used"

    add_alert(conn, "b-1", "EEE", at(THU, "10:00"))
    broker.cash = 50.0
    run_cycle(conn, broker, now=at(THU, "10:01"))
    assert trades.get(conn, "b-1")["reason"] == "not enough cash in the account"
    assert len(broker.orders) == 3


def test_an_expensive_share_is_bought_singly_if_the_day_allows(conn):
    broker = FakeBroker()
    broker.quote = Quote(199.90, 200.00, at(WED, "10:00"))
    add_alert(conn, "a-1", "AAA", at(WED, "10:00"))
    add_alert(conn, "a-2", "BBB", at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    (order,) = broker.orders.values()
    assert (order["symbol"], order["qty"]) == ("AAA", "1")  # $200 of $330 used; BBB does not fit
    assert "costs more than today's remaining budget" in trades.get(conn, "a-2")["reason"]


def test_refusals_that_are_final(conn):
    broker = FakeBroker()
    broker.untradable.add("OTCX")
    stop = bought(conn, broker, "a-1", "LKFN")
    add_alert(conn, "a-2", "LKFN", at(WED, "10:05"))  # same stock again
    add_alert(conn, "a-3", "OTCX", at(WED, "10:05"))
    add_alert(conn, "a-4", "", at(WED, "10:05"))
    run_cycle(conn, broker, now=at(WED, "10:06"))
    reasons = {a: trades.get(conn, a)["reason"] for a in ("a-2", "a-3", "a-4")}
    assert reasons == {
        "a-2": "already holding LKFN",
        "a-3": "not tradable at Alpaca",
        "a-4": "filing has no ticker",
    }
    assert list(broker.orders.values())[-1] is stop  # nothing new was ordered


def test_stop_file_blocks_new_purchases_but_not_the_follow_up(conn, tmp_path):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    stop_file = tmp_path / "STOP"
    stop_file.touch()
    add_alert(conn, "a-2", "BULL", at(WED, "10:02"))
    broker.fill(broker.order_by_client_id("ts-a-1-buy"), 9.99, at(WED, "10:02"))

    run_cycle(conn, broker, now=at(WED, "10:03"), stop_file=stop_file)
    assert trades.get(conn, "a-2")["reason"] == "STOP file present"
    assert len(broker.of_type("limit")) == 1 and len(broker.of_type("trailing_stop")) == 1

    stop_file.unlink()
    assert run_cycle(conn, broker, now=at(WED, "10:04"), stop_file=stop_file)["buy_placed"] == 1


def test_an_unfilled_buy_is_cancelled_and_not_repeated(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    assert run_cycle(conn, broker, now=at(WED, "10:10"))["buy_pending"] == 1
    assert run_cycle(conn, broker, now=at(WED, "10:11"))["buy_cancel_requested"] == 1
    assert run_cycle(conn, broker, now=at(WED, "10:12"))["unfilled"] == 1
    run_cycle(conn, broker, now=at(WED, "10:13"))
    row = trades.get(conn, "a-1")
    assert (row["state"], row["reason"]) == ("skipped", "buy order canceled without a fill")
    assert len(broker.orders) == 1


def test_a_refused_or_lost_buy_order_is_tried_again(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    broker.refuse_next = AlpacaError("Alpaca returned HTTP 403: insufficient buying power", status=403)
    run_cycle(conn, broker, now=at(WED, "10:01"))
    assert "Alpaca refused the buy order" in trades.get(conn, "a-1")["reason"]

    broker.refuse_next = AlpacaError("could not reach Alpaca (Timeout)")  # no answer at all
    assert run_cycle(conn, broker, now=at(WED, "10:02"))["error"] == 1
    assert trades.get(conn, "a-1")["state"] == "buying"  # unknown whether it arrived
    assert run_cycle(conn, broker, now=at(WED, "10:03"))["buy_retry"] == 1  # Alpaca has no such order
    assert len(broker.orders) == 1 and trades.get(conn, "a-1")["state"] == "buying"


def test_nothing_happens_when_the_market_is_closed_or_in_a_dry_run(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    broker.is_open = False
    assert run_cycle(conn, broker, now=at(WED, "10:01")) == {"market_closed": 1}
    broker.is_open = True
    assert run_cycle(conn, broker, now=at(WED, "10:01"), dry_run=True) == {"would_buy": 1}
    assert broker.orders == {} and trades.get(conn, "a-1") is None


# --- Selling -------------------------------------------------------------------------


def test_a_filled_stop_closes_the_trade(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)
    broker.fill(stop, 9.60, at(THU, "11:00"))
    assert run_cycle(conn, broker, now=at(THU, "11:01"))["sold_trailing_stop"] == 1
    row = trades.get(conn, "a-1")
    assert (row["state"], row["reason"], row["exit_price"]) == ("closed", "trailing_stop", 9.60)
    assert run_cycle(conn, broker, now=at(THU, "11:02")) == {}


def test_holding_time_ends_with_a_market_sale_before_the_close_of_session_five(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)  # bought on Wednesday: Tuesday is session five
    assert run_cycle(conn, broker, now=at(MON, "15:50"))["holding"] == 1
    assert run_cycle(conn, broker, now=at(TUE, "15:44"))["holding"] == 1

    assert run_cycle(conn, broker, now=at(TUE, "15:45"), pause=lambda _s: None)["sell_placed"] == 1
    assert stop["status"] == "canceled"
    (sale,) = broker.of_type("market")
    assert (sale["side"], sale["qty"], sale["time_in_force"]) == ("sell", "11", "day")

    broker.fill(sale, 10.40, at(TUE, "15:45:05"))
    assert run_cycle(conn, broker, now=at(TUE, "15:46"))["sold_time_limit"] == 1
    row = trades.get(conn, "a-1")
    assert (row["state"], row["reason"], row["exit_price"]) == ("closed", "time_limit", 10.40)


def test_a_stop_that_fills_while_being_cancelled_counts_as_the_stop(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)
    broker.cancel_order = lambda _order_id: broker.fill(stop, 9.70, at(TUE, "15:45"))
    assert run_cycle(conn, broker, now=at(TUE, "15:45"), pause=lambda _s: None)["sold_trailing_stop"] == 1
    assert broker.of_type("market") == []


def test_a_missing_or_cancelled_stop_is_put_back(conn):
    broker = FakeBroker()
    add_alert(conn, "a-1", "LKFN", at(WED, "10:00"))
    run_cycle(conn, broker, now=at(WED, "10:01"))
    broker.fill(broker.order_by_client_id("ts-a-1-buy"), 9.99, at(WED, "10:01:30"))
    broker.refuse_next = AlpacaError("Alpaca returned HTTP 500", status=500)
    assert run_cycle(conn, broker, now=at(WED, "10:02"))["error"] == 1
    assert trades.get(conn, "a-1")["state"] == "holding" and broker.of_type("trailing_stop") == []

    assert run_cycle(conn, broker, now=at(WED, "10:03"))["stop_placed"] == 1
    (first,) = broker.of_type("trailing_stop")
    first["status"] = "canceled"  # Alpaca may cancel a stop itself, for example after a split
    assert run_cycle(conn, broker, now=at(WED, "10:04"))["stop_placed"] == 1
    assert [o["status"] for o in broker.of_type("trailing_stop")] == ["canceled", "new"]


def test_a_partly_filled_stop_is_counted_and_only_the_rest_is_sold(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)  # 11 shares
    broker.fill_partly(stop, 4, 9.70)
    assert run_cycle(conn, broker, now=at(MON, "11:00"))["holding"] == 1

    assert run_cycle(conn, broker, now=at(TUE, "15:45"), pause=lambda _s: None)["sell_placed"] == 1
    (sale,) = broker.of_type("market")
    assert sale["qty"] == "7"
    broker.fill(sale, 10.40, at(TUE, "15:45:05"))
    assert run_cycle(conn, broker, now=at(TUE, "15:46"))["sold_time_limit"] == 1
    row = trades.get(conn, "a-1")
    assert row["state"] == "closed" and row["qty"] == 11
    assert row["exit_price"] == pytest.approx((4 * 9.70 + 7 * 10.40) / 11)


def test_a_stop_cancelled_after_a_partial_fill_is_replaced_for_the_remaining_shares(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)
    broker.fill_partly(stop, 4, 9.70)
    stop["status"] = "canceled"
    assert run_cycle(conn, broker, now=at(THU, "11:00"))["stop_placed"] == 1
    assert [o["qty"] for o in broker.of_type("trailing_stop")] == ["11", "7"]

    # If the cancelled stop had sold everything, the trade is simply closed.
    second = broker.of_type("trailing_stop")[1]
    broker.fill_partly(second, 7, 9.50)
    second["status"] = "canceled"
    assert run_cycle(conn, broker, now=at(THU, "11:05"))["sold_trailing_stop"] == 1
    row = trades.get(conn, "a-1")
    assert row["state"] == "closed" and row["exit_price"] == pytest.approx((4 * 9.70 + 7 * 9.50) / 11)
    assert len(broker.of_type("trailing_stop")) == 2


def test_a_stop_placed_but_not_recorded_is_found_again_not_placed_twice(conn):
    broker = FakeBroker()
    stop = bought(conn, broker)
    trades.save(conn, "a-1", stop_order_id=None)  # as after a crash between placing and recording

    assert run_cycle(conn, broker, now=at(WED, "10:03"))["stop_placed"] == 1
    assert broker.of_type("trailing_stop") == [stop]
    assert trades.get(conn, "a-1")["stop_order_id"] == stop["id"]
    assert stop["client_order_id"] == "ts-a-1-stop-1"


def test_a_sale_placed_but_not_recorded_is_found_again_not_placed_twice(conn):
    broker = FakeBroker()
    bought(conn, broker)
    run_cycle(conn, broker, now=at(TUE, "15:45"), pause=lambda _s: None)
    (sale,) = broker.of_type("market")
    trades.save(conn, "a-1", state="exiting", sell_order_id=None)  # as after a crash
    broker.fill(sale, 10.40, at(TUE, "15:45:05"))

    assert run_cycle(conn, broker, now=at(TUE, "15:46"), pause=lambda _s: None)["sell_placed"] == 1
    assert run_cycle(conn, broker, now=at(TUE, "15:47"))["sold_time_limit"] == 1
    assert broker.of_type("market") == [sale]
    assert trades.get(conn, "a-1")["exit_price"] == 10.40


def test_older_trades_table_gets_the_new_columns(conn):
    conn.execute(
        "CREATE TABLE trades (accession TEXT PRIMARY KEY, symbol TEXT NOT NULL, state TEXT NOT NULL,"
        " reason TEXT, trail_pct REAL, max_hold_sessions INTEGER, qty INTEGER, limit_price REAL, bid REAL,"
        " ask REAL, buy_submitted_at TEXT, entry_price REAL, entry_time TEXT, stop_order_id TEXT,"
        " sell_order_id TEXT, exit_price REAL, exit_time TEXT, updated_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO trades (accession, symbol, state, qty, updated_at) VALUES ('a-1', 'LKFN', 'holding', 11, '')")
    trades.ensure_table(conn)
    trades.ensure_table(conn)  # a second time changes nothing
    row = trades.get(conn, "a-1")
    assert row["qty"] == 11 and row["sold_qty"] is None and row["sold_value"] is None


def test_close_on_or_before_asks_for_unadjusted_prices_up_to_the_day():
    class Recorder(AlpacaClient):
        def daily_bars(self, symbols, start, end, adjustment="all"):
            self.asked = (symbols, start, end, adjustment)
            return {"LKFN": [{"c": 55.0}, {"c": 56.13}]} if symbols == ["LKFN"] else {}

    client = Recorder("PKTEST", "secret")
    assert client.close_on_or_before("LKFN", date(2026, 12, 7), today=date(2026, 12, 9)) == 56.13
    assert client.asked == (["LKFN"], date(2026, 11, 27), date(2026, 12, 7), "raw")
    # A purchase made today is checked against the previous close: today's is not available yet.
    client.close_on_or_before("LKFN", date(2026, 12, 9), today=date(2026, 12, 9))
    assert client.asked[2] == date(2026, 12, 8)
    assert client.close_on_or_before("NOPE", date(2026, 12, 7), today=date(2026, 12, 9)) is None


# --- Alpaca client: orders -----------------------------------------------------------


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body, self.status_code = body, status_code
        self.text = "" if body is None else str(body)

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, headers, params, json, timeout):
        self.calls.append((method, url, params, json))
        return self.responses.pop(0)


def test_client_order_calls():
    session = FakeSession(
        [
            FakeResponse({"id": "abc", "status": "accepted"}),
            FakeResponse({"message": "order not found"}, status_code=404),
            FakeResponse(None, status_code=204),
            FakeResponse({"message": "order is not cancelable"}, status_code=422),
            FakeResponse([{"date": "2026-12-09", "open": "09:30", "close": "13:00"}]),
        ]
    )
    client = AlpacaClient("PKTEST", "secret", session=session)

    assert client.submit_order(symbol="LKFN", qty="1", side="buy")["id"] == "abc"
    assert client.order_by_client_id("ts-a-1-buy") is None
    client.cancel_order("abc")
    client.cancel_order("abc")  # already filled or cancelled: not an error
    assert client.calendar(date(2026, 12, 9), date(2026, 12, 9)) == [
        Session(at(WED, "09:30"), at(WED, "13:00"))
    ]

    methods_and_urls = [(method, url) for method, url, _params, _body in session.calls]
    assert methods_and_urls[:3] == [
        ("POST", "https://paper-api.alpaca.markets/v2/orders"),
        ("GET", "https://paper-api.alpaca.markets/v2/orders:by_client_order_id"),
        ("DELETE", "https://paper-api.alpaca.markets/v2/orders/abc"),
    ]
    assert session.calls[0][3] == {"symbol": "LKFN", "qty": "1", "side": "buy"}
    assert all("paper-api" in url for _method, url in methods_and_urls)

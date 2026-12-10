"""Buy insider-purchase alerts on the Alpaca paper account and manage the exits.

One call to run_cycle() does two things while the market is open:
  1. follows up every open trade (buy filled? stop hit? holding time up?),
  2. considers each alert that has no decision yet and buys it if every check passes.

Safety: paper account only (enforced by AlpacaClient), whole shares, a fixed amount
per trade, a daily budget, never more than the cash in the account, one buy order per
filing, one position per stock, and a STOP file that halts new buying.

Every order carries an id of our own, so an order that reached Alpaca but was not
recorded here (a crash in between) is found again instead of being placed twice.
An order that ends partly filled is counted, and only the remaining shares are sold.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trade_signal.brokers.alpaca import EASTERN, AlpacaError, Session
from trade_signal.trading import trades
from trade_signal.trading.trades import BUYING, CLOSED, EXITING, HOLDING, SELLING, SKIPPED, WAITING

LOG = logging.getLogger("trade_signal.trader")

# Order statuses after which nothing more will happen to an order.
DEAD = {"canceled", "expired", "rejected"}
MAX_SELL_ORDERS = 20  # stops or sales placed for one trade before giving up


@dataclass(frozen=True)
class TradeSettings:
    per_trade_usd: float = 110.0  # money for one alert
    daily_budget_usd: float = 330.0  # money for all alerts in one session (about GBP 250)
    max_spread_pct: float = 1.0  # do not buy while bid and ask are further apart than this
    max_entry_delay_minutes: int = 30  # buy within this time of the filing, or not at all
    buy_timeout_minutes: int = 10  # cancel a buy order still unfilled after this
    trail_pct: float = 5.0  # sell when the price falls this far below its high since purchase
    max_hold_sessions: int = 5  # sell before the close of this session; purchase day is 1
    exit_window_minutes: int = 15  # how long before the close the timed sale starts


def buy_order_id(accession: str) -> str:
    """Our own id for the buy order. Alpaca refuses a second order with the same id."""
    return f"ts-{accession}-buy"


def _place_once(client, accession: str, kind: str, **fields) -> dict:
    """Place a sell order under our own id, or return the one already working under it."""
    for attempt in range(1, MAX_SELL_ORDERS + 1):
        own_id = f"ts-{accession}-{kind}-{attempt}"
        existing = client.order_by_client_id(own_id)
        if existing is None:
            return client.submit_order(client_order_id=own_id, **fields)
        if existing["status"] not in DEAD:
            return existing  # placed earlier but never recorded here
    raise AlpacaError(f"{MAX_SELL_ORDERS} {kind} orders for {accession} ended without selling")


def _remaining(trade) -> int:
    """Shares still held: those bought minus those sold by orders that ended partly filled."""
    return trade["qty"] - (trade["sold_qty"] or 0)


def _retire(conn, trade, order, column: str):
    """Forget an order that will do nothing more, counting any shares it did sell."""
    filled = int(float(order.get("filled_qty") or 0))
    fields = {column: None}
    if filled:
        fields["sold_qty"] = (trade["sold_qty"] or 0) + filled
        fields["sold_value"] = (trade["sold_value"] or 0.0) + filled * float(order["filled_avg_price"])
        LOG.info("%s: an order ended after selling %s of %s shares", trade["symbol"], filled, order.get("qty"))
    trades.save(conn, trade["accession"], **fields)
    return trades.get(conn, trade["accession"])


def run_cycle(
    conn,
    client,
    settings: TradeSettings = TradeSettings(),
    *,
    now: datetime | None = None,
    stop_file: Path | None = None,
    dry_run: bool = False,
    pause=time.sleep,
) -> Counter:
    """Follow up open trades, then consider new alerts. Returns a count of what happened."""
    now = now or datetime.now(timezone.utc)
    stats: Counter = Counter()
    trades.ensure_table(conn)
    if not client.clock()["is_open"]:
        stats["market_closed"] += 1
        return stats
    today = now.astimezone(EASTERN).date()
    sessions = client.calendar(today - timedelta(days=45), today)
    if not sessions or sessions[-1].open.date() != today:
        stats["market_closed"] += 1
        return stats

    if not dry_run:
        for trade in trades.in_states(conn, trades.ACTIVE):
            try:
                stats[_manage(conn, client, trade, sessions, now, settings, pause)] += 1
            except AlpacaError as exc:
                LOG.warning("Could not follow up %s (%s): %s", trade["symbol"], trade["accession"], exc)
                stats["error"] += 1

    buying_stopped = stop_file is not None and stop_file.exists()
    for alert in trades.alerts_to_consider(conn):
        try:
            stats[_consider(conn, client, alert, sessions, now, settings, buying_stopped, dry_run)] += 1
        except AlpacaError as exc:
            LOG.warning("Could not consider %s (%s): %s", alert["ticker"], alert["accession"], exc)
            stats["error"] += 1
    return stats


# --- New alerts ----------------------------------------------------------------------


def _consider(conn, client, alert, sessions, now, settings, buying_stopped, dry_run) -> str:
    accession = alert["accession"]
    symbol = (alert["ticker"] or "").strip().upper()

    def decide(state: str, reason: str) -> str:
        if reason != alert["waiting_reason"]:
            LOG.info("%s %s: %s", "Skipping" if state == SKIPPED else "Not buying yet", symbol or accession, reason)
        if not dry_run:
            trades.save(conn, accession, symbol=symbol or "?", state=state, reason=reason)
        return state

    # Buy only shortly after the filing (or after the next open, for filings made while
    # the market was closed). Later purchases would not be comparable with the replay.
    accepted = datetime.fromisoformat(alert["accepted_at"])
    first = next((s for s in sessions if s.close > accepted), None)
    if first is None or now > max(accepted, first.open) + timedelta(minutes=settings.max_entry_delay_minutes):
        reason = f"not bought within {settings.max_entry_delay_minutes} minutes of the filing"
        if alert["waiting_reason"]:
            reason += f" (last obstacle: {alert['waiting_reason']})"
        return decide(SKIPPED, reason)
    if not symbol:
        return decide(SKIPPED, "filing has no ticker")
    if buying_stopped:
        return decide(WAITING, "STOP file present")
    if any(t["symbol"] == symbol for t in trades.in_states(conn, trades.ACTIVE)):
        return decide(SKIPPED, f"already holding {symbol}")
    remaining = settings.daily_budget_usd - _spent_since(conn, sessions[-1].open)
    if remaining < 1:
        return decide(WAITING, "daily budget used")

    asset = client.asset(symbol)
    if not asset or not asset.get("tradable") or asset.get("status") != "active":
        return decide(SKIPPED, "not tradable at Alpaca")
    quote = client.latest_quote(symbol)
    if quote is None or quote.ask < quote.bid:
        return decide(WAITING, "no usable bid and ask")
    spread_pct = 100 * (quote.ask - quote.bid) / ((quote.ask + quote.bid) / 2)
    if spread_pct > settings.max_spread_pct:
        return decide(WAITING, f"bid and ask {spread_pct:.2f}% apart")

    qty = int(min(settings.per_trade_usd, remaining) // quote.ask)
    if qty == 0 and quote.ask <= remaining:
        qty = 1  # one share costs more than the usual amount but fits today's budget
    if qty == 0:
        return decide(WAITING, f"one share (${quote.ask:,.2f}) costs more than today's remaining budget")
    account = client.account()
    cash = min(float(account["cash"]), float(account.get("non_marginable_buying_power") or account["cash"]))
    if qty * quote.ask > cash:
        return decide(WAITING, "not enough cash in the account")

    if dry_run:
        LOG.info("Would buy %s %s at $%s", qty, symbol, _price(quote.ask))
        return "would_buy"
    trades.save(
        conn,
        accession,
        symbol=symbol,
        state=BUYING,
        reason=None,
        trail_pct=settings.trail_pct,
        max_hold_sessions=settings.max_hold_sessions,
        qty=qty,
        limit_price=quote.ask,
        bid=quote.bid,
        ask=quote.ask,
        buy_submitted_at=now.astimezone(timezone.utc).isoformat(timespec="seconds"),
    )
    try:
        client.submit_order(
            symbol=symbol,
            qty=str(qty),
            side="buy",
            type="limit",
            limit_price=_price(quote.ask),
            time_in_force="day",
            client_order_id=buy_order_id(accession),
        )
    except AlpacaError as exc:
        if exc.status is None:
            raise  # no answer: the next cycle asks Alpaca whether the order arrived
        return decide(WAITING, f"Alpaca refused the buy order: {exc}")
    LOG.info("Buy order placed: %s %s at up to $%s", qty, symbol, _price(quote.ask))
    return "buy_placed"


def _price(value: float) -> str:
    """Alpaca accepts two decimals from $1 upwards and four below."""
    return f"{value:.2f}" if value >= 1 else f"{value:.4f}"


def _spent_since(conn, session_open: datetime) -> float:
    """Money committed to purchases since the session opened."""
    total = 0.0
    for trade in trades.in_states(conn, trades.ACTIVE + (CLOSED,)):
        if datetime.fromisoformat(trade["buy_submitted_at"]) >= session_open:
            total += trade["qty"] * (trade["entry_price"] or trade["limit_price"])
    return total


# --- Open trades ---------------------------------------------------------------------


def _manage(conn, client, trade, sessions, now, settings, pause) -> str:
    if trade["state"] == BUYING:
        return _check_buy(conn, client, trade, now, settings)
    if trade["state"] == HOLDING:
        return _check_holding(conn, client, trade, sessions, now, settings, pause)
    if trade["state"] == EXITING:
        return _finish_exit(conn, client, trade, pause)
    return _check_sell(conn, client, trade)


def _check_buy(conn, client, trade, now, settings) -> str:
    accession, symbol = trade["accession"], trade["symbol"]
    order = client.order_by_client_id(buy_order_id(accession))
    if order is None:
        trades.save(conn, accession, state=WAITING, reason="buy order did not reach Alpaca")
        return "buy_retry"
    filled = int(float(order.get("filled_qty") or 0))
    if order["status"] == "filled" or (order["status"] in DEAD and filled):
        price = float(order["filled_avg_price"])
        trades.save(
            conn,
            accession,
            state=HOLDING,
            qty=filled,
            entry_price=price,
            entry_time=order.get("filled_at") or now.astimezone(timezone.utc).isoformat(),
        )
        LOG.info("Bought %s %s at $%s", filled, symbol, price)
        _place_stop(conn, client, trades.get(conn, accession))
        return "bought"
    if order["status"] in DEAD:
        trades.save(conn, accession, state=SKIPPED, reason=f"buy order {order['status']} without a fill")
        LOG.info("Buy order for %s was %s without a fill", symbol, order["status"])
        return "unfilled"
    submitted = datetime.fromisoformat(trade["buy_submitted_at"])
    if now - submitted >= timedelta(minutes=settings.buy_timeout_minutes):
        client.cancel_order(order["id"])  # the result is read on the next cycle
        return "buy_cancel_requested"
    return "buy_pending"


def _place_stop(conn, client, trade) -> None:
    order = _place_once(
        client,
        trade["accession"],
        "stop",
        symbol=trade["symbol"],
        qty=str(_remaining(trade)),
        side="sell",
        type="trailing_stop",
        trail_percent=str(trade["trail_pct"]),
        time_in_force="gtc",
    )
    trades.save(conn, trade["accession"], stop_order_id=order["id"])
    LOG.info("Trailing stop of %s%% placed for %s", trade["trail_pct"], trade["symbol"])


def _check_holding(conn, client, trade, sessions, now, settings, pause) -> str:
    accession = trade["accession"]
    if trade["stop_order_id"] is None:  # an earlier attempt to place the stop failed
        LOG.warning("%s is held without a stop; placing one now", trade["symbol"])
        _place_stop(conn, client, trade)
        return "stop_placed"
    stop = client.order(trade["stop_order_id"])
    if stop["status"] == "filled":
        return _close(conn, trade, stop, "trailing_stop")
    if stop["status"] in DEAD:
        LOG.warning("Stop for %s was %s by Alpaca; placing a new one", trade["symbol"], stop["status"])
        trade = _retire(conn, trade, stop, "stop_order_id")
        if _remaining(trade) == 0:
            return _close(conn, trade, None, "trailing_stop")
        _place_stop(conn, client, trade)
        return "stop_placed"
    if _holding_time_is_up(trade, sessions, now, settings):
        client.cancel_order(stop["id"])
        trades.save(conn, accession, state=EXITING)
        return _finish_exit(conn, client, trades.get(conn, accession), pause)
    return "holding"


def _holding_time_is_up(trade, sessions: list[Session], now, settings) -> bool:
    entry_day = datetime.fromisoformat(trade["entry_time"]).astimezone(EASTERN).date()
    held = sum(1 for session in sessions if session.open.date() >= entry_day)
    limit = trade["max_hold_sessions"]
    closing_soon = now >= sessions[-1].close - timedelta(minutes=settings.exit_window_minutes)
    return held > limit or (held == limit and closing_soon)


def _finish_exit(conn, client, trade, pause) -> str:
    """Sell at the market once the stop is out of the way (it holds the shares until then)."""
    accession = trade["accession"]
    if trade["stop_order_id"]:
        for _attempt in range(5):
            stop = client.order(trade["stop_order_id"])
            if stop["status"] == "filled":  # the stop sold the shares before it was cancelled
                return _close(conn, trade, stop, "trailing_stop")
            if stop["status"] in DEAD:
                break
            pause(1)
        else:
            client.cancel_order(trade["stop_order_id"])
            return "exit_pending"
        trade = _retire(conn, trade, stop, "stop_order_id")
        if _remaining(trade) == 0:  # the stop sold the last shares as it was cancelled
            return _close(conn, trade, None, "trailing_stop")
    order = _place_once(
        client, accession, "sell",
        symbol=trade["symbol"], qty=str(_remaining(trade)), side="sell", type="market", time_in_force="day",
    )
    trades.save(conn, accession, state=SELLING, sell_order_id=order["id"])
    LOG.info("Holding time is up for %s: market sell placed", trade["symbol"])
    return "sell_placed"


def _check_sell(conn, client, trade) -> str:
    order = client.order(trade["sell_order_id"])
    if order["status"] == "filled":
        return _close(conn, trade, order, "time_limit")
    if order["status"] in DEAD:
        trade = _retire(conn, trade, order, "sell_order_id")
        if _remaining(trade) == 0:
            return _close(conn, trade, None, "time_limit")
        trades.save(conn, trade["accession"], state=EXITING)
        return "sell_retry"
    return "sell_pending"


def _close(conn, trade, order, reason: str) -> str:
    """Record the sale. `order` is the order that sold the last shares, or None if orders
    that ended partly filled had already sold them all. The price is the average of all sales."""
    sold_qty, sold_value = trade["sold_qty"] or 0, trade["sold_value"] or 0.0
    if order is None:
        price, sold_at = sold_value / sold_qty, datetime.now(timezone.utc).isoformat(timespec="seconds")
    elif not sold_qty:
        price, sold_at = float(order["filled_avg_price"]), order.get("filled_at")
    else:
        filled = int(float(order["filled_qty"]))
        price = (sold_value + filled * float(order["filled_avg_price"])) / (sold_qty + filled)
        sold_at = order.get("filled_at")
    trades.save(
        conn,
        trade["accession"],
        state=CLOSED,
        reason=reason,
        exit_price=price,
        exit_time=sold_at,
    )
    change = 100 * (price / trade["entry_price"] - 1)
    LOG.info("Sold %s at $%s (%s): %+.2f%%", trade["symbol"], price, reason, change)
    return f"sold_{reason}"

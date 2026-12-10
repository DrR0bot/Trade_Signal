"""Alpaca client for market data and the paper account.

Live trading is deliberately impossible here: the only trading address in this
file is the paper one, and keys that are not paper keys are refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

PAPER_URL = "https://paper-api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"

# The free data plan serves full-market (SIP) bars only once they are 15 minutes old.
SIP_DELAY = timedelta(minutes=16)
EASTERN = ZoneInfo("America/New_York")


class AlpacaError(RuntimeError):
    """An Alpaca request failed. Messages never include the API keys."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # HTTP status, when Alpaca answered


@dataclass(frozen=True)
class Bar:
    time: datetime  # start of the bar, UTC
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    time: datetime


@dataclass(frozen=True)
class Session:
    """One trading day: when regular hours open and close."""

    open: datetime
    close: datetime


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AlpacaClient:
    def __init__(self, key: str, secret: str, session=None) -> None:
        if not key or not secret:
            raise AlpacaError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set in .env.")
        if not key.startswith("PK"):
            raise AlpacaError("Only Alpaca paper keys (they start with PK) are accepted.")
        self._headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
        self._session = session or requests.Session()

    def _request(
        self,
        method: str,
        base: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
    ):
        try:
            response = self._session.request(
                method, base + path, headers=self._headers, params=params, json=body, timeout=30
            )
        except requests.RequestException as exc:
            raise AlpacaError(f"could not reach Alpaca ({type(exc).__name__})") from None
        if response.status_code >= 400:
            raise AlpacaError(
                f"Alpaca returned HTTP {response.status_code} for {path}: {response.text[:200]}",
                status=response.status_code,
            )
        return response.json() if response.text else None

    def _get(self, base: str, path: str, params: dict | None = None):
        return self._request("GET", base, path, params)

    def _get_or_none(self, path: str, params: dict | None = None):
        """A paper-account lookup where 'not found' is an answer, not a failure."""
        try:
            return self._get(PAPER_URL, path, params)
        except AlpacaError as exc:
            if exc.status == 404:
                return None
            raise

    def account(self) -> dict:
        return self._get(PAPER_URL, "/v2/account")

    def clock(self) -> dict:
        return self._get(PAPER_URL, "/v2/clock")

    def calendar(self, start: date, end: date) -> list[Session]:
        """Trading days from start to end, oldest first, with regular-hours times."""
        days = self._get(
            PAPER_URL, "/v2/calendar", {"start": start.isoformat(), "end": end.isoformat()}
        )

        def moment(day: str, clock: str) -> datetime:
            return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=EASTERN)

        return [Session(moment(d["date"], d["open"]), moment(d["date"], d["close"])) for d in days]

    def asset(self, symbol: str) -> dict | None:
        return self._get_or_none(f"/v2/assets/{symbol}")

    def submit_order(self, **fields) -> dict:
        """Place an order on the paper account. Fields are Alpaca's order fields."""
        return self._request("POST", PAPER_URL, "/v2/orders", body=fields)

    def order(self, order_id: str) -> dict:
        return self._get(PAPER_URL, f"/v2/orders/{order_id}")

    def order_by_client_id(self, client_order_id: str) -> dict | None:
        return self._get_or_none(
            "/v2/orders:by_client_order_id", {"client_order_id": client_order_id}
        )

    def cancel_order(self, order_id: str) -> None:
        """Ask for an order to be cancelled. An order that can no longer be cancelled is fine."""
        try:
            self._request("DELETE", PAPER_URL, f"/v2/orders/{order_id}")
        except AlpacaError as exc:
            if exc.status != 422:
                raise

    def latest_quote(self, symbol: str) -> Quote | None:
        """Latest real-time bid and ask. The free plan covers the IEX exchange only."""
        data = self._get(DATA_URL, f"/v2/stocks/{symbol}/quotes/latest", {"feed": "iex"})
        quote = data.get("quote") or {}
        if not quote.get("bp") or not quote.get("ap"):
            return None
        return Quote(bid=quote["bp"], ask=quote["ap"], time=datetime.fromisoformat(quote["t"]))

    def quote_before(self, symbol: str, moment: datetime, since: datetime, look: int = 10) -> Quote | None:
        """The last usable full-market bid and ask at or before `moment`, not older than `since`.

        A quote is usable if both sides are present and the bid is not above the ask.
        Only the `look` newest quotes are examined. Historical quotes are free once 15 minutes old.
        """
        params = {"start": _utc(since), "end": _utc(moment), "feed": "sip", "limit": look, "sort": "desc"}
        data = self._get(DATA_URL, f"/v2/stocks/{symbol}/quotes", params)
        for raw in data.get("quotes") or []:
            if raw.get("bp") and raw.get("ap") and raw["bp"] <= raw["ap"]:
                return Quote(bid=raw["bp"], ask=raw["ap"], time=datetime.fromisoformat(raw["t"]))
        return None

    def daily_bars(
        self, symbols: list[str], start: date, end: date, adjustment: str = "all"
    ) -> dict[str, list[dict]]:
        """Daily bars for many symbols at once: symbol -> Alpaca's raw bars, oldest first.

        adjustment 'all' corrects past prices for splits and dividends; 'raw' leaves them
        as they were quoted on the day. Symbols Alpaca does not know are simply absent.
        """
        params = {
            "symbols": ",".join(symbols),
            "timeframe": "1Day",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "adjustment": adjustment,
            "feed": "sip",
            "limit": 10000,
        }
        result: dict[str, list[dict]] = {}
        while True:
            data = self._get(DATA_URL, "/v2/stocks/bars", params)
            for symbol, bars in (data.get("bars") or {}).items():
                result.setdefault(symbol, []).extend(bars)
            token = data.get("next_page_token")
            if not token:
                return result
            params = {**params, "page_token": token}

    def close_on_or_before(self, symbol: str, day: date, today: date | None = None) -> float | None:
        """The stock's closing price on `day`, or on the last trading day before it.

        Prices are as quoted at the time. None if Alpaca has no prices for the symbol.
        """
        # Alpaca includes the end day itself, and refuses today's prices on the free plan.
        yesterday = (today or datetime.now(EASTERN).date()) - timedelta(days=1)
        end = min(day, yesterday)
        bars = self.daily_bars([symbol], end - timedelta(days=10), end, "raw").get(symbol)
        return bars[-1]["c"] if bars else None

    def bars(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        timeframe: str = "1Min",
        now: datetime | None = None,
        adjustment: str = "split",
    ) -> list[Bar]:
        """Full-market bars from start to end, oldest first, extended hours included.

        adjustment 'split' corrects past prices for splits; 'all' for dividends too.

        The end is pulled back to 16 minutes ago, the newest data the free plan serves.
        """
        end = min(end, (now or datetime.now(timezone.utc)) - SIP_DELAY)
        if end <= start:
            return []
        params = {
            "timeframe": timeframe,
            "start": _utc(start),
            "end": _utc(end),
            "feed": "sip",
            "adjustment": adjustment,
            "limit": 10000,
        }
        bars: list[Bar] = []
        while True:
            data = self._get(DATA_URL, f"/v2/stocks/{symbol}/bars", params)
            for raw in data.get("bars") or []:
                bars.append(
                    Bar(
                        time=datetime.fromisoformat(raw["t"]),
                        open=raw["o"],
                        high=raw["h"],
                        low=raw["l"],
                        close=raw["c"],
                        volume=raw["v"],
                    )
                )
            token = data.get("next_page_token")
            if not token:
                return bars
            params = {**params, "page_token": token}

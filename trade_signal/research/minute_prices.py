"""Download minute prices for the within-minutes study.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.minute_prices

Needs the filing times first (python -m trade_signal.research.filing_times).
For each filing the study uses, this fetches the stock's minute prices from the
filing time to the close five sessions later, and the small-company fund (IWM)
for every minute since 2016. Only regular trading hours are kept. Files go to
data/raw/minute_bars. Stopping and starting again is safe.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
import time as clock
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from trade_signal.brokers.alpaca import EASTERN, AlpacaClient, AlpacaError
from trade_signal.config import ROOT, load_settings
from trade_signal.research.daily_prices import FIRST_DAY, clean_symbol
from trade_signal.research.event_study import BENCHMARK, MIN_PRICE, load_prices, reported_price_matches
from trade_signal.research.filing_times import Throttle
from trade_signal.research.history import HISTORY_DB
from trade_signal.scoring.insider_filter import DEFAULT_MIN_USD

MINUTE_DIR = ROOT / "data" / "raw" / "minute_bars"
SESSIONS_HELD = 5  # the purchase day is session 1
WINDOW_END = time(15, 30)  # a filing accepted later is not bought that day
MIN_BEFORE_CLOSE = timedelta(minutes=30)  # the same limit on days that close early
REQUESTS_PER_SECOND = 2.5  # Alpaca allows 200 a minute; the live trader needs some of them

MARKET = "market"  # accepted between the open and 15:30: the pass rule's filings
BEFORE_OPEN = "before_open"
AFTER_WINDOW = "after_window"  # after 15:30, or on a day without trading


# --- Which filings -------------------------------------------------------------------


def trading_sessions(client, folder: Path = MINUTE_DIR) -> pd.DataFrame:
    """One row per trading day since 2016: day (text), open and close (UTC)."""
    path = folder / "calendar.pkl"
    if path.exists():
        return pd.read_pickle(path)
    sessions = client.calendar(FIRST_DAY, date.today())
    frame = pd.DataFrame(
        {
            "day": [s.open.date().isoformat() for s in sessions],
            "open": pd.to_datetime([s.open.astimezone(timezone.utc) for s in sessions], utc=True),
            "close": pd.to_datetime([s.close.astimezone(timezone.utc) for s in sessions], utc=True),
        }
    )
    folder.mkdir(parents=True, exist_ok=True)
    frame.to_pickle(path)
    return frame


def read_filings(conn: sqlite3.Connection) -> pd.DataFrame:
    """Filings since 2016 that pass the alert filter on their own and have a known time."""
    return pd.read_sql(
        "SELECT p.accession, p.ticker, p.issuer_name, p.value, p.avg_price, p.last_trade_date,"
        " p.is_officer, p.is_director, p.is_ten_percent, t.accepted_at"
        " FROM purchase_filings p JOIN filing_times t USING (accession)"
        " WHERE p.filing_date >= ? AND p.value >= ? AND p.is_10b5_1 = 0"
        " AND p.mentions_offering = 0 AND t.accepted_at IS NOT NULL",
        conn,
        params=(FIRST_DAY.isoformat(), DEFAULT_MIN_USD),
    )


def place_in_sessions(filings: pd.DataFrame, sessions: pd.DataFrame) -> pd.DataFrame:
    """Add when each filing arrived relative to trading hours, and its purchase and sale days.

    Adds: accepted (UTC), window, entry_day, entry_open, exit_day, exit_close.
    Filings whose sale day is after the last known session are dropped.
    """
    days = sessions["day"].to_numpy()
    opens = sessions["open"].dt.tz_localize(None).to_numpy()  # UTC, without the zone
    closes = sessions["close"].dt.tz_localize(None).to_numpy()

    filings = filings.copy()
    filings["accepted"] = pd.to_datetime(filings["accepted_at"], utc=True)
    local = filings["accepted"].dt.tz_convert(EASTERN)
    local_day = local.dt.strftime("%Y-%m-%d").to_numpy()
    accepted = filings["accepted"].dt.tz_localize(None).to_numpy()
    position = np.searchsorted(days, local_day)
    known = np.minimum(position, len(days) - 1)
    trading_day = (position < len(days)) & (days[known] == local_day)

    session_open = opens[known]
    session_close = closes[known]
    before_open = trading_day & (accepted < session_open)
    in_window = (
        trading_day
        & (accepted >= session_open)
        & (local.dt.time <= WINDOW_END).to_numpy()
        & (accepted <= session_close - np.timedelta64(MIN_BEFORE_CLOSE))
    )
    filings["window"] = np.select([in_window, before_open], [MARKET, BEFORE_OPEN], AFTER_WINDOW)

    # Bought the same day if accepted before 15:30, otherwise on the next trading day.
    entry = np.where(in_window | before_open | ~trading_day, position, position + 1)
    exit_ = entry + SESSIONS_HELD - 1
    filings = filings[exit_ < len(days)].copy()
    entry, exit_ = entry[exit_ < len(days)], exit_[exit_ < len(days)]
    filings["entry_day"] = days[entry]
    filings["entry_open"] = pd.to_datetime(opens[entry], utc=True)
    filings["exit_day"] = days[exit_]
    filings["exit_close"] = pd.to_datetime(closes[exit_], utc=True)
    return filings


def qualifying_filings(filings: pd.DataFrame, prices: dict[str, pd.DataFrame], sessions: pd.DataFrame) -> pd.DataFrame:
    """Apply the price checks of the pass rule, then keep the earliest filing per stock, day and window."""
    filings = filings.assign(symbol=filings["ticker"].map(clean_symbol))
    filings = filings[filings["symbol"].isin(prices["close"].columns)]
    filings = filings[reported_price_matches(filings, prices["raw_close"])]
    filings = place_in_sessions(filings, sessions)

    # The stock must have closed at $2 or more on the last trading day before the purchase.
    raw = prices["raw_close"].ffill()
    row = raw.index.get_indexer(filings["entry_day"]) - 1
    col = raw.columns.get_indexer(filings["symbol"])
    filings["prev_close"] = np.where(row >= 0, raw.to_numpy()[np.maximum(row, 0), col], np.nan)
    filings = filings[(filings["prev_close"] >= MIN_PRICE) & filings["exit_day"].isin(raw.index)]

    filings = filings.sort_values("accepted")
    return filings.drop_duplicates(["symbol", "entry_day", "window"]).reset_index(drop=True)


def load_events(conn: sqlite3.Connection, sessions: pd.DataFrame, prices: dict[str, pd.DataFrame] | None = None):
    return qualifying_filings(read_filings(conn), prices or load_prices(), sessions)


# --- Download ------------------------------------------------------------------------


def regular_hours(bars: pd.DataFrame, sessions: pd.DataFrame) -> pd.DataFrame:
    """Keep bars between the open and the close of their trading day."""
    if bars.empty:
        return bars
    day = bars["ts"].dt.tz_convert(EASTERN).dt.strftime("%Y-%m-%d")
    hours = sessions.set_index("day")
    opened = day.map(hours["open"])
    closed = day.map(hours["close"])
    return bars[(bars["ts"] >= opened) & (bars["ts"] < closed)]


def fetch_bars(client, symbol: str, start: datetime, end: datetime, pause=clock.sleep) -> pd.DataFrame:
    """Minute bars for one stock, adjusted for splits and dividends like the daily prices."""
    for attempt in range(6):
        try:
            bars = client.bars(symbol, start, end, adjustment="all")
            break
        except AlpacaError as exc:
            if exc.status != 429 and exc.status is not None and exc.status < 500:
                raise
            pause(10 * (attempt + 1))  # too many requests, or a passing fault: wait and retry
    else:
        raise AlpacaError("Alpaca kept refusing the price request")
    frame = pd.DataFrame(
        [(b.time, b.open, b.high, b.low, b.close, b.volume) for b in bars],
        columns=["ts", "open", "high", "low", "close", "volume"],
    )
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    return frame.astype({name: "float32" for name in ("open", "high", "low", "close", "volume")})


def _in_threads(make_client, job, items: list, workers: int) -> list:
    """Run job(client, item) for each item, a few at a time, within Alpaca's request limit."""
    throttle = Throttle(REQUESTS_PER_SECOND)
    local = threading.local()

    def one(item):
        if not hasattr(local, "client"):
            local.client = make_client()
        throttle.wait()
        return job(local.client, item)

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, items))


def download_benchmark(make_client, sessions: pd.DataFrame, folder: Path = MINUTE_DIR, workers: int = 4) -> None:
    """Every regular-hours minute of the benchmark fund since 2016, in one file."""
    path = folder / "benchmark.pkl.gz"
    if path.exists():
        return
    months = sessions.groupby(sessions["day"].str[:7]).agg(start=("open", "min"), end=("close", "max"))
    spans = list(months.itertuples(index=False, name=None))

    def job(client, span):
        return fetch_bars(client, BENCHMARK, span[0].to_pydatetime(), span[1].to_pydatetime())

    frames = _in_threads(make_client, job, spans, workers)
    bars = pd.concat(frames).drop_duplicates("ts").sort_values("ts")
    bars = regular_hours(bars, sessions)[["ts", "open", "close"]].reset_index(drop=True)
    bars.to_pickle(path)
    print(f"{BENCHMARK}: {len(bars):,} minutes saved", flush=True)


def download_bars(
    make_client, events: pd.DataFrame, sessions: pd.DataFrame, folder: Path = MINUTE_DIR,
    workers: int = 4, batch: int = 200,
) -> None:
    """Minute bars from each filing's acceptance to its sale, in files of `batch` filings."""
    folder.mkdir(parents=True, exist_ok=True)
    done_file = folder / "done_filings.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    todo = events[~events["accession"].isin(done)]
    print(f"{len(done):,} filings already on disk, {len(todo):,} to fetch", flush=True)

    def job(client, event):
        start = event.accepted.to_pydatetime().replace(second=0, microsecond=0)
        bars = fetch_bars(client, event.symbol, start, event.exit_close.to_pydatetime())
        bars.insert(0, "accession", event.accession)
        return bars

    rows = list(todo.itertuples(index=False))
    for start in range(0, len(rows), batch):
        chunk = rows[start : start + batch]
        bars = regular_hours(pd.concat(_in_threads(make_client, job, chunk, workers)), sessions)
        number = len(list(folder.glob("bars_*.pkl.gz")))
        bars.reset_index(drop=True).to_pickle(folder / f"bars_{number:04d}.pkl.gz")
        with done_file.open("a") as handle:
            handle.write("\n".join(event.accession for event in chunk) + "\n")
        print(
            f"{start + len(chunk):>6,} of {len(rows):,}: {bars['accession'].nunique()} with prices,"
            f" {len(bars):,} rows",
            flush=True,
        )


def load_bars(folder: Path = MINUTE_DIR) -> pd.DataFrame:
    """All downloaded stock bars: accession, ts (UTC), open, high, low, close, volume."""
    frames = [pd.read_pickle(path) for path in sorted(folder.glob("bars_*.pkl.gz"))]
    if not frames:
        raise SystemExit("No minute prices found. Run: python -m trade_signal.research.minute_prices")
    return pd.concat(frames, ignore_index=True)


def load_benchmark(folder: Path = MINUTE_DIR) -> pd.DataFrame:
    path = folder / "benchmark.pkl.gz"
    if not path.exists():
        raise SystemExit("No benchmark minutes found. Run: python -m trade_signal.research.minute_prices")
    return pd.read_pickle(path)


def main() -> int:
    settings = load_settings()

    def make_client() -> AlpacaClient:
        return AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)

    try:
        sessions = trading_sessions(make_client())
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2
    conn = sqlite3.connect(HISTORY_DB)
    events = load_events(conn, sessions)
    conn.close()
    print(events["window"].value_counts().to_string(), flush=True)
    download_benchmark(make_client, sessions)
    download_bars(make_client, events[events["window"] == MARKET], sessions)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Download daily prices since 2016 for every stock that appears in the purchase history.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.daily_prices

Prices are kept in data/raw/daily_bars, about 100 stocks per file. A stock is not
downloaded twice, so the command can be stopped and started again.

Each row holds, for one stock and day:
    open, close   corrected for later splits and dividends (used for returns)
    raw_close     as quoted on the day (used to check a filing's reported price)
"""

from __future__ import annotations

import re
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError
from trade_signal.config import ROOT, load_settings
from trade_signal.research.history import HISTORY_DB

BARS_DIR = ROOT / "data" / "raw" / "daily_bars"
FIRST_DAY = date(2016, 1, 1)
BENCHMARKS = ["SPY", "IWM"]  # large companies; small companies
_SYMBOL = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def clean_symbol(ticker) -> str | None:
    """A ticker as Alpaca writes it (class shares as BRK.B), or None if it is not usable."""
    if not isinstance(ticker, str):  # a missing ticker arrives from pandas as NaN
        return None
    symbol = ticker.strip().upper().replace("-", ".").replace("/", ".")
    return symbol if _SYMBOL.match(symbol) else None


def history_symbols(db_path: Path = HISTORY_DB) -> list[str]:
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT DISTINCT ticker FROM purchase_filings WHERE filing_date >= ?", (FIRST_DAY.isoformat(),)
    ).fetchall()
    conn.close()
    return sorted({s for (ticker,) in rows if (s := clean_symbol(ticker))} | set(BENCHMARKS))


def _fetch(client, symbols: list[str], start: date, end: date, adjustment: str, pause) -> pd.DataFrame:
    for attempt in range(6):
        try:
            data = client.daily_bars(symbols, start, end, adjustment)
            break
        except AlpacaError as exc:
            if exc.status != 429 and exc.status is not None and exc.status < 500:
                raise
            pause(10 * (attempt + 1))  # too many requests, or a passing fault: wait and retry
    else:
        raise AlpacaError("Alpaca kept refusing the price request")
    rows = [
        (symbol, bar["t"][:10], bar["o"], bar["c"])
        for symbol, bars in data.items()
        for bar in bars
    ]
    return pd.DataFrame(rows, columns=["symbol", "date", "open", "close"])


def fetch_chunk(client, symbols: list[str], start: date, end: date, pause=time.sleep) -> pd.DataFrame:
    adjusted = _fetch(client, symbols, start, end, "all", pause)
    raw = _fetch(client, symbols, start, end, "raw", pause).rename(columns={"close": "raw_close"})
    frame = adjusted.merge(raw[["symbol", "date", "raw_close"]], on=["symbol", "date"], how="left")
    return frame.astype({"open": "float32", "close": "float32", "raw_close": "float32"})


def download(client, symbols: list[str], folder: Path = BARS_DIR, chunk_size: int = 100) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    done_file = folder / "done_symbols.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    todo = [s for s in symbols if s not in done]
    end = date.today() - timedelta(days=1)
    print(f"{len(done):,} stocks already on disk, {len(todo):,} to fetch", flush=True)
    for start_index in range(0, len(todo), chunk_size):
        chunk = todo[start_index : start_index + chunk_size]
        frame = fetch_chunk(client, chunk, FIRST_DAY, end)
        number = len(list(folder.glob("bars_*.pkl.gz")))
        frame.to_pickle(folder / f"bars_{number:04d}.pkl.gz")
        with done_file.open("a") as handle:
            handle.write("\n".join(chunk) + "\n")
        print(
            f"{start_index + len(chunk):>6,} of {len(todo):,}: {chunk[0]} to {chunk[-1]},"
            f" {frame['symbol'].nunique()} with prices, {len(frame):,} rows",
            flush=True,
        )


def load(folder: Path = BARS_DIR) -> pd.DataFrame:
    """All downloaded prices: symbol, date (text), open, close, raw_close."""
    frames = [pd.read_pickle(path) for path in sorted(folder.glob("bars_*.pkl.gz"))]
    if not frames:
        raise SystemExit("No prices found. Run: python -m trade_signal.research.daily_prices")
    return pd.concat(frames, ignore_index=True)


def main() -> int:
    settings = load_settings()
    try:
        client = AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2
    download(client, history_symbols())
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Download daily trading volume since 2016 for every stock that appears in the purchase history.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.daily_volume

Kept in data/raw/daily_volume, about 100 stocks per file. A stock is not downloaded twice,
so the command can be stopped and started again. Each row holds, for one stock and day:
    volume  shares traded, as reported on the day
    vwap    the day's average traded price, as quoted on the day
"""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError
from trade_signal.config import ROOT, load_settings
from trade_signal.research.daily_prices import FIRST_DAY, history_symbols

VOLUME_DIR = ROOT / "data" / "raw" / "daily_volume"


def fetch_chunk(client, symbols: list[str], start: date, end: date, pause=time.sleep) -> pd.DataFrame:
    for attempt in range(6):
        try:
            data = client.daily_bars(symbols, start, end, "raw")
            break
        except AlpacaError as exc:
            if exc.status != 429 and exc.status is not None and exc.status < 500:
                raise
            pause(10 * (attempt + 1))  # too many requests, or a passing fault: wait and retry
    else:
        raise AlpacaError("Alpaca kept refusing the price request")
    rows = [
        (symbol, bar["t"][:10], bar.get("v"), bar.get("vw"))
        for symbol, bars in data.items()
        for bar in bars
    ]
    frame = pd.DataFrame(rows, columns=["symbol", "date", "volume", "vwap"])
    return frame.astype({"volume": "float64", "vwap": "float32"})


def download(client, symbols: list[str], folder: Path = VOLUME_DIR, chunk_size: int = 100) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    done_file = folder / "done_symbols.txt"
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    todo = [s for s in symbols if s not in done]
    end = date.today() - timedelta(days=1)
    print(f"{len(done):,} stocks already on disk, {len(todo):,} to fetch", flush=True)
    for start_index in range(0, len(todo), chunk_size):
        chunk = todo[start_index : start_index + chunk_size]
        frame = fetch_chunk(client, chunk, FIRST_DAY, end)
        number = len(list(folder.glob("volume_*.pkl.gz")))
        frame.to_pickle(folder / f"volume_{number:04d}.pkl.gz")
        with done_file.open("a") as handle:
            handle.write("\n".join(chunk) + "\n")
        print(f"{start_index + len(chunk):>6,} of {len(todo):,}: {chunk[0]} to {chunk[-1]}, {len(frame):,} rows", flush=True)


def load_volume(folder: Path = VOLUME_DIR) -> dict[str, pd.DataFrame]:
    """Tables of volume and vwap: one row per day, one column per stock."""
    frames = [pd.read_pickle(path) for path in sorted(folder.glob("volume_*.pkl.gz"))]
    if not frames:
        raise SystemExit("No volume found. Run: python -m trade_signal.research.daily_volume")
    data = pd.concat(frames, ignore_index=True).drop_duplicates(["symbol", "date"])
    return {field: data.pivot(index="date", columns="symbol", values=field).sort_index() for field in ("volume", "vwap")}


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

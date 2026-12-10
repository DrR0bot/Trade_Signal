"""How wide was the gap between bid and ask when the within-minutes study bought and sold? Exploratory.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.quote_gaps            fetch the quotes (about 50 minutes)
    python -m trade_signal.research.quote_gaps --report   print the results

Needs the within-minutes study first (python -m trade_signal.research.intraday_study).
Stopping and starting the download again is safe. The report refuses to run on partial data.

The study assumed 0.4% for a round trip. This measures it instead, for the filings the
study bought. The choices below were fixed on 2026-12-10, before any gap was measured:
- Purchase: the last usable full-market quote at or before the start of the purchase
  minute, not older than that day's open.
- Sale: the last usable quote at or before the close of session 5, not older than that
  day's open.
- Usable: both sides present and the bid not above the ask. Filings without a usable
  quote on either side are counted and left out.
- Gap: (ask - bid) as % of the midpoint. Cost of a round trip: half the gap at the
  purchase plus half the gap at the sale.
- Also reported: the purchase half only, because the study sells at the closing auction,
  where there is no gap to pay.
- Added after the first report, at one threshold only: the results for filings whose gap
  at the purchase was within the paper trader's limit (1%, set on 2026-12-09), and for the rest.
The within-minutes pass rule fixed 0.4% in advance, so nothing here changes its verdict.
"""

from __future__ import annotations

import sqlite3
import sys
import time as clock

import numpy as np
import pandas as pd

from trade_signal.brokers.alpaca import AlpacaClient, AlpacaError
from trade_signal.config import load_settings
from trade_signal.research.event_study import LATE_FROM
from trade_signal.research.history import HISTORY_DB
from trade_signal.research.intraday_study import COST_PCT, PRIMARY, summarise
from trade_signal.research.minute_prices import MARKET, MINUTE_DIR, _in_threads, load_events
from trade_signal.trading.executor import TradeSettings

ENTRY, EXIT = "entry", "exit"
HIGH_COST_PCT = 1.0
TRADER_LIMIT_PCT = TradeSettings().max_spread_pct  # the paper trader does not buy above this gap
_NOT_SERVED = (400, 404, 422)  # Alpaca does not know the symbol for that day: no quote

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS quote_gaps ("
    " accession TEXT NOT NULL, side TEXT NOT NULL, bid REAL, ask REAL, quote_time TEXT,"
    " PRIMARY KEY (accession, side))"
)


# --- Which quotes --------------------------------------------------------------------


def quote_moments(events: pd.DataFrame, outcomes: pd.DataFrame, sessions: pd.DataFrame) -> pd.DataFrame:
    """Two rows per filing the study bought: accession, symbol, side, moment, since (UTC)."""
    bought = outcomes.loc[outcomes["bought"] == 1, ["accession", "entry_time"]]
    rows = events[events["window"] == MARKET].merge(bought, on="accession")
    session_open = sessions.set_index("day")["open"]
    entry = pd.DataFrame(
        {
            "accession": rows["accession"], "symbol": rows["symbol"], "side": ENTRY,
            "moment": pd.to_datetime(rows["entry_time"], utc=True), "since": rows["entry_open"],
        }
    )
    exit_ = pd.DataFrame(
        {
            "accession": rows["accession"], "symbol": rows["symbol"], "side": EXIT,
            "moment": rows["exit_close"], "since": rows["exit_day"].map(session_open),
        }
    )
    return pd.concat([entry, exit_], ignore_index=True)


# --- Download ------------------------------------------------------------------------


def fetch_quote(client, item, pause=clock.sleep) -> tuple:
    """(accession, side, bid, ask, quote time) for one moment; bid and ask are None without a usable quote."""
    for attempt in range(6):
        try:
            quote = client.quote_before(item.symbol, item.moment.to_pydatetime(), item.since.to_pydatetime())
            break
        except AlpacaError as exc:
            if exc.status in _NOT_SERVED:
                quote = None
                break
            if exc.status != 429 and exc.status is not None and exc.status < 500:
                raise
            pause(10 * (attempt + 1))  # too many requests, or a passing fault: wait and retry
    else:
        raise AlpacaError("Alpaca kept refusing the quote request")
    if quote is None:
        return item.accession, item.side, None, None, None
    return item.accession, item.side, quote.bid, quote.ask, quote.time.isoformat()


def remaining(conn: sqlite3.Connection, moments: pd.DataFrame) -> pd.DataFrame:
    conn.execute(_SCHEMA)
    done = set(conn.execute("SELECT accession, side FROM quote_gaps"))
    keep = [pair not in done for pair in zip(moments["accession"], moments["side"])]
    return moments[keep]


def download(conn: sqlite3.Connection, make_client, moments: pd.DataFrame, workers: int = 4, batch: int = 200) -> None:
    todo = remaining(conn, moments)
    print(f"{len(moments) - len(todo):,} quotes already stored, {len(todo):,} to fetch", flush=True)
    rows = list(todo.itertuples(index=False))
    for start in range(0, len(rows), batch):
        found = _in_threads(make_client, fetch_quote, rows[start : start + batch], workers)
        conn.executemany("INSERT OR REPLACE INTO quote_gaps VALUES (?, ?, ?, ?, ?)", found)
        conn.commit()
        usable = sum(row[2] is not None for row in found)
        print(f"{start + len(found):>6,} of {len(rows):,}: {usable} of {len(found)} with a usable quote", flush=True)


# --- Report --------------------------------------------------------------------------


def gaps(conn: sqlite3.Connection) -> pd.DataFrame:
    """One row per filing: entry_gap and exit_gap in % of the midpoint (NaN without a usable quote)."""
    quotes = pd.read_sql("SELECT accession, side, bid, ask FROM quote_gaps", conn)
    quotes["gap"] = 100 * (quotes["ask"] - quotes["bid"]) / ((quotes["ask"] + quotes["bid"]) / 2)
    wide = quotes.pivot(index="accession", columns="side", values="gap").reindex(columns=[ENTRY, EXIT])
    return wide.rename(columns={ENTRY: "entry_gap", EXIT: "exit_gap"}).reset_index()


def with_costs(outcomes: pd.DataFrame, gap_table: pd.DataFrame) -> pd.DataFrame:
    """The study's bought filings with their gaps, their own cost and the result after it."""
    table = outcomes[outcomes["bought"] == 1].merge(gap_table, on="accession", how="left")
    table["accepted"] = pd.to_datetime(table["accepted"], utc=True)
    table["cost"] = table["entry_gap"] / 2 + table["exit_gap"] / 2
    before_costs = table[PRIMARY] + COST_PCT
    table["own_cost"] = before_costs - table["cost"]
    table["entry_cost_only"] = before_costs - table["entry_gap"] / 2
    return table


def print_report(table: pd.DataFrame) -> None:
    measured = table.dropna(subset=["entry_gap", "exit_gap"])
    print(f"{len(table):,} filings bought by the study; {len(measured):,} have a usable quote at the purchase and at the sale")
    print(f"No usable quote at the purchase: {table['entry_gap'].isna().sum():,}; at the sale: {table['exit_gap'].isna().sum():,}")

    late = (measured["accepted"].dt.strftime("%Y-%m-%d") >= LATE_FROM).to_numpy()
    print("\nGap between bid and ask, % of the midpoint. early = 2016 to 2021, late = 2022 onwards.")
    print(f"  {'':<44}{'period':<7}{'filings':>8}{'median':>8}{'mean':>8}{f'above {HIGH_COST_PCT:g}%':>10}")
    rows = (("Gap at the purchase", "entry_gap"), ("Gap at the sale", "exit_gap"),
            ("Round trip: half of each gap", "cost"))
    for label, column in rows:
        for period, mask in (("early", ~late), ("late", late)):
            values = measured.loc[mask, column]
            print(f"  {label:<44}{period:<7}{len(values):>8,}{values.median():>8.2f}{values.mean():>8.2f}"
                  f"{100 * (values > HIGH_COST_PCT).mean():>9.1f}%")

    print("\nReturn above small companies (IWM), %, buy after 5 min, sell at close of session 5, same filings.")
    _print_results(measured)
    within = measured["entry_gap"] <= TRADER_LIMIT_PCT
    for heading, part in ((f"{TRADER_LIMIT_PCT:g}% or less (the paper trader's limit)", measured[within]),
                          (f"above {TRADER_LIMIT_PCT:g}%", measured[~within])):
        print(f"\nThe same, for the {len(part):,} filings whose gap at the purchase was {heading}.")
        _print_results(part)
    print("\nExploratory. The pass rule fixed 0.4% in advance; its verdict (FAIL) stands.")


def _print_results(filings: pd.DataFrame) -> None:
    print(f"  {'cost taken off':<44}{'period':<7}{'filings':>8}{'mean':>8}{'median':>8}{'% up':>7}{'t':>6}")
    results = ((f"Flat {COST_PCT:g}% (as in the pass rule)", PRIMARY),
               ("Own cost: half the gap at purchase and sale", "own_cost"),
               ("Own cost: half the gap at the purchase only", "entry_cost_only"))
    for label, column in results:
        for period, row in summarise(filings[column], filings["accepted"]).items():
            print(f"  {label:<44}{period:<7}{row['filings']:>8,}{row['mean']:>8.2f}{row['median']:>8.2f}"
                  f"{row['pct_up']:>7.1f}{row['t']:>6.1f}")


def _load(conn: sqlite3.Connection) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The quote moments the study needs, and the study's outcomes."""
    calendar = MINUTE_DIR / "calendar.pkl"
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not calendar.exists() or "intraday_outcomes" not in tables:
        raise SystemExit("Run the within-minutes study first: python -m trade_signal.research.intraday_study")
    sessions = pd.read_pickle(calendar)
    outcomes = pd.read_sql("SELECT * FROM intraday_outcomes", conn)
    return quote_moments(load_events(conn, sessions), outcomes, sessions), outcomes


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    conn = sqlite3.connect(HISTORY_DB)
    moments, outcomes = _load(conn)
    if "--report" in arguments:
        missing = len(remaining(conn, moments))
        if missing:
            print(f"{missing:,} quotes are not fetched yet. Run: python -m trade_signal.research.quote_gaps", file=sys.stderr)
            return 1
        print_report(with_costs(outcomes, gaps(conn)))
        return 0

    settings = load_settings()

    def make_client() -> AlpacaClient:
        return AlpacaClient(settings.alpaca_api_key, settings.alpaca_secret_key)

    try:
        download(conn, make_client, moments)
    except AlpacaError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("Done. Now run: python -m trade_signal.research.quote_gaps --report")
    return 0


if __name__ == "__main__":
    sys.exit(main())

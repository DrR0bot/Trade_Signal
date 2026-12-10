"""Download the SEC's financial data and keep each company's reported shares outstanding.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.company_shares

Fetches the SEC's nightly bulk file of company financial data (about 1.4 GB) into
data/raw/sec_companyfacts, resuming a partial download, then writes to history.sqlite:
    company_shares  issuer_cik, source ('cover' or 'balance'), end, filed, shares
"""

from __future__ import annotations

import json
import sqlite3
import sys
import zipfile
from pathlib import Path

import pandas as pd

from trade_signal.config import ROOT, load_settings
from trade_signal.research.company_filings import download
from trade_signal.research.history import HISTORY_DB

FACTS_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
FACTS_PATH = ROOT / "data" / "raw" / "sec_companyfacts" / "companyfacts.zip"
CONCEPTS = {
    "cover": ("dei", "EntityCommonStockSharesOutstanding"),
    "balance": ("us-gaap", "CommonStockSharesOutstanding"),
}


def share_rows(document: dict) -> list[dict]:
    """Every reported share count of one company, from the cover page and the balance sheet."""
    rows = []
    for source, (taxonomy, concept) in CONCEPTS.items():
        units = document.get("facts", {}).get(taxonomy, {}).get(concept, {}).get("units", {})
        for fact in units.get("shares", []):
            if fact.get("val") and fact.get("filed") and fact.get("end"):
                rows.append({"source": source, "end": fact["end"], "filed": fact["filed"], "shares": float(fact["val"])})
    return rows


def extract(path: Path, ciks: list[str]) -> pd.DataFrame:
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        tables = []
        for n, cik in enumerate(ciks, 1):
            name = f"CIK{int(cik):010d}.json"
            if name in names:
                rows = share_rows(json.loads(archive.read(name)))
                if rows:
                    tables.append(pd.DataFrame(rows).assign(issuer_cik=cik))
            if n % 1000 == 0:
                print(f"{n:,} of {len(ciks):,} companies read", flush=True)
    columns = ["issuer_cik", "source", "end", "filed", "shares"]
    if not tables:
        return pd.DataFrame(columns=columns)
    return pd.concat(tables, ignore_index=True)[columns].drop_duplicates()


def main() -> int:
    settings = load_settings()
    problem = settings.sec_user_agent_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    path = download(settings.sec_user_agent, FACTS_PATH, FACTS_URL)
    conn = sqlite3.connect(HISTORY_DB)
    ciks = [row[0] for row in conn.execute(
        "SELECT DISTINCT issuer_cik FROM purchase_filings WHERE filing_date >= '2015-12-01' ORDER BY issuer_cik"
    )]
    table = extract(path, ciks)
    table.to_sql("company_shares", conn, if_exists="replace", index=False)
    conn.execute("CREATE INDEX IF NOT EXISTS company_shares_cik ON company_shares (issuer_cik)")
    conn.commit()
    conn.close()
    print(f"{len(table):,} share counts of {table['issuer_cik'].nunique():,} of {len(ciks):,} companies written to company_shares")
    return 0


if __name__ == "__main__":
    sys.exit(main())

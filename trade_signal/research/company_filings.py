"""Download every company's SEC filing list and keep the dates the barred-window study needs.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.company_filings

Fetches the SEC's nightly bulk file of company filing lists (about 1.6 GB) into
data/raw/sec_submissions, resuming a partial download, then writes to history.sqlite:
    company_filings  one row per 8-K, 10-Q or 10-K of the companies in purchase_filings:
                     issuer_cik, form, filing_date, accepted (UTC), report_date, items
    company_info     issuer_cik, sic (the company's industry code today)
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

import pandas as pd
import requests

from trade_signal.config import ROOT, load_settings
from trade_signal.research.history import HISTORY_DB

BULK_URL = "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip"
RAW_DIR = ROOT / "data" / "raw" / "sec_submissions"
BULK_PATH = RAW_DIR / "submissions.zip"
FORMS = {"8-K", "10-Q", "10-K", "10-QT", "10-KT"}
KEEP_FROM = "2015-01-01"  # quarter ends from 2015 are needed for purchases early in 2016
CHUNK = 8 * 1024 * 1024


def download(user_agent: str, path: Path = BULK_PATH, url: str = BULK_URL) -> Path:
    """Fetch a bulk file unless it is on disk, continuing a partial download."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    have = partial.stat().st_size if partial.exists() else 0
    headers = {"User-Agent": user_agent}
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(url, headers=headers, stream=True, timeout=120) as response:
        if have and response.status_code != 206:  # the server ignored the range: start again
            have = 0
        response.raise_for_status()
        total = have + int(response.headers.get("Content-Length", 0))
        with partial.open("ab" if have else "wb") as handle:
            done = have
            for block in response.iter_content(CHUNK):
                handle.write(block)
                done += len(block)
                print(f"\r{done / 1e9:.2f} of {total / 1e9:.2f} GB", end="", flush=True)
    print()
    if not zipfile.is_zipfile(partial):
        raise RuntimeError("The bulk file is not a complete zip file; delete the .part file and run again")
    partial.replace(path)
    return path


def filing_rows(document: dict) -> list[dict]:
    """The 8-K, 10-Q and 10-K rows of one filing-list document (a main file or an extra file)."""
    columns = document.get("filings", {}).get("recent", document)  # extra files hold the columns directly
    forms = columns.get("form", [])
    rows = []
    for i, form in enumerate(forms):
        if form not in FORMS or columns["filingDate"][i] < KEEP_FROM:
            continue
        rows.append(
            {
                "form": form,
                "filing_date": columns["filingDate"][i],
                "accepted": columns["acceptanceDateTime"][i],
                "report_date": columns["reportDate"][i] or None,
                "items": columns["items"][i] or "",
            }
        )
    return rows


def company_rows(archive: zipfile.ZipFile, cik: str, names: set[str]) -> list[dict]:
    """All kept rows for one company: its main file plus the extra files that reach back past KEEP_FROM."""
    main_name = f"CIK{int(cik):010d}.json"
    if main_name not in names:
        return []
    main = json.loads(archive.read(main_name))
    rows = filing_rows(main)
    for extra in main.get("filings", {}).get("files", []):
        if extra.get("filingTo", "") < KEEP_FROM or extra["name"] not in names:
            continue
        rows.extend(filing_rows(json.loads(archive.read(extra["name"]))))
    return rows


def company_info(path: Path, ciks: list[str]) -> pd.DataFrame:
    """Each company's industry code (SIC) as the SEC lists it today."""
    rows = []
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        for cik in ciks:
            name = f"CIK{int(cik):010d}.json"
            if name in names:
                rows.append({"issuer_cik": cik, "sic": json.loads(archive.read(name)).get("sic") or None})
    return pd.DataFrame(rows, columns=["issuer_cik", "sic"])


def extract(path: Path, ciks: list[str]) -> pd.DataFrame:
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        tables = []
        for n, cik in enumerate(ciks, 1):
            rows = company_rows(archive, cik, names)
            if rows:
                tables.append(pd.DataFrame(rows).assign(issuer_cik=cik))
            if n % 500 == 0:
                print(f"{n:,} of {len(ciks):,} companies read", flush=True)
    columns = ["issuer_cik", "form", "filing_date", "accepted", "report_date", "items"]
    if not tables:
        return pd.DataFrame(columns=columns)
    return pd.concat(tables, ignore_index=True)[columns].drop_duplicates()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    settings = load_settings()
    problem = settings.sec_user_agent_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    path = download(settings.sec_user_agent)
    conn = sqlite3.connect(HISTORY_DB)
    ciks = [row[0] for row in conn.execute(
        "SELECT DISTINCT issuer_cik FROM purchase_filings WHERE filing_date >= '2015-12-01' ORDER BY issuer_cik"
    )]
    table = extract(path, ciks)
    table.to_sql("company_filings", conn, if_exists="replace", index=False)
    company_info(path, ciks).to_sql("company_info", conn, if_exists="replace", index=False)
    conn.execute("CREATE INDEX IF NOT EXISTS company_filings_cik ON company_filings (issuer_cik)")
    conn.commit()
    conn.close()
    found = table["issuer_cik"].nunique()
    print(f"{len(table):,} filings of {found:,} of {len(ciks):,} companies written to company_filings")
    return 0


if __name__ == "__main__":
    sys.exit(main())

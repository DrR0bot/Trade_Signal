"""Form 3 dates and open-market sales by insider and company, from the SEC's quarterly data sets.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.insider_activity

Reads the zip files fetched by sec_history and writes to history.sqlite:
    form3_filings  owner_cik, issuer_cik, filing_date of every Form 3 (becoming an insider)
    sale_filings   owner_cik, issuer_cik, filing_date of every Form 4 reporting an open-market sale
"""

from __future__ import annotations

import sqlite3
import sys
import zipfile
from pathlib import Path

import pandas as pd

from trade_signal.research.history import HISTORY_DB, _dates, _read
from trade_signal.research.sec_history import RAW_DIR


def quarter_activity(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    with zipfile.ZipFile(path) as archive:
        filings = _read(archive, "SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK"])
        owners = _read(archive, "REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERCIK"])
        lines = _read(archive, "NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "TRANS_CODE"])
    filings = filings.assign(filing_date=_dates(filings["FILING_DATE"]).dt.strftime("%Y-%m-%d"))
    sold = set(lines.loc[lines["TRANS_CODE"] == "S", "ACCESSION_NUMBER"])
    columns = {"RPTOWNERCIK": "owner_cik", "ISSUERCIK": "issuer_cik"}

    def table(chosen: pd.DataFrame) -> pd.DataFrame:
        merged = chosen.merge(owners, on="ACCESSION_NUMBER").rename(columns=columns)
        return merged[["owner_cik", "issuer_cik", "filing_date"]].dropna()

    form3 = table(filings[filings["DOCUMENT_TYPE"] == "3"])
    sales = table(filings[(filings["DOCUMENT_TYPE"] == "4") & filings["ACCESSION_NUMBER"].isin(sold)])
    return form3, sales


def build(folder: Path = RAW_DIR, target: Path = HISTORY_DB) -> None:
    paths = sorted(folder.glob("*.zip"))
    if not paths:
        raise SystemExit("No SEC files found. Run: python -m trade_signal.research.sec_history")
    all_form3, all_sales = [], []
    for path in paths:
        form3, sales = quarter_activity(path)
        all_form3.append(form3)
        all_sales.append(sales)
        print(f"{path.stem}: {len(form3):>6,} Form 3 owners, {len(sales):>7,} sale filing owners", flush=True)
    conn = sqlite3.connect(target)
    for name, parts in (("form3_filings", all_form3), ("sale_filings", all_sales)):
        table = pd.concat(parts).drop_duplicates()
        table.to_sql(name, conn, if_exists="replace", index=False)
        conn.execute(f"CREATE INDEX IF NOT EXISTS {name}_issuer ON {name} (issuer_cik)")
        print(f"{len(table):,} rows written to {name}")
    conn.commit()
    conn.close()


if __name__ == "__main__":
    sys.exit(build())

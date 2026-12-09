"""Build a table of past insider purchase filings from the SEC's quarterly data sets.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.history

Reads the zip files fetched by sec_history and writes data/db/history.sqlite with:
    purchase_filings  one row per Form 4 that reports an open-market purchase
    owner_months      the months in which each insider bought or sold on the open market
    quarter_counts    how many Form 4s and how many purchase filings each quarter holds
"""

from __future__ import annotations

import csv
import sqlite3
import sys
import zipfile
from pathlib import Path

import pandas as pd

from trade_signal.config import ROOT
from trade_signal.research.sec_history import RAW_DIR

HISTORY_DB = ROOT / "data" / "db" / "history.sqlite"
OFFERING_WORDS = r"offering|private placement|underwrit|subscription agreement"


def _read(archive: zipfile.ZipFile, name: str, columns: list[str]) -> pd.DataFrame:
    with archive.open(name) as handle:
        frame = pd.read_csv(
            handle,
            sep="\t",
            dtype=str,
            usecols=lambda column: column in columns,
            quoting=csv.QUOTE_NONE,
            encoding="utf-8",
            encoding_errors="replace",
            on_bad_lines="skip",
        )
    for column in columns:  # older quarters lack some columns
        if column not in frame:
            frame[column] = None
    return frame


def _dates(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, format="%d-%b-%Y", errors="coerce")


def quarter_tables(path: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Purchase filings, insider trading months and counts for one quarterly zip file."""
    with zipfile.ZipFile(path) as archive:
        filings = _read(
            archive,
            "SUBMISSION.tsv",
            ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERNAME",
             "ISSUERTRADINGSYMBOL", "AFF10B5ONE"],
        )
        lines = _read(
            archive,
            "NONDERIV_TRANS.tsv",
            ["ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE",
             "TRANS_ACQUIRED_DISP_CD", "SHRS_OWND_FOLWNG_TRANS"],
        )
        owners = _read(
            archive,
            "REPORTINGOWNER.tsv",
            ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"],
        )
        notes = _read(archive, "FOOTNOTES.tsv", ["ACCESSION_NUMBER", "FOOTNOTE_TXT"])

    filings = filings[filings["DOCUMENT_TYPE"] == "4"]  # amendments (4/A) restate earlier filings
    lines = lines[lines["ACCESSION_NUMBER"].isin(filings["ACCESSION_NUMBER"])].copy()
    lines["date"] = _dates(lines["TRANS_DATE"])
    for source, target in (("TRANS_SHARES", "shares"), ("TRANS_PRICEPERSHARE", "price"),
                           ("SHRS_OWND_FOLWNG_TRANS", "owned_after")):
        lines[target] = pd.to_numeric(lines[source], errors="coerce")

    # Months in which each insider traded on the open market (P = purchase, S = sale).
    market = lines[lines["TRANS_CODE"].isin(["P", "S"]) & lines["date"].notna()]
    market = market[["ACCESSION_NUMBER", "date"]].merge(
        owners[["ACCESSION_NUMBER", "RPTOWNERCIK"]], on="ACCESSION_NUMBER"
    )
    owner_months = pd.DataFrame(
        {"owner_cik": market["RPTOWNERCIK"], "year": market["date"].dt.year, "month": market["date"].dt.month}
    ).drop_duplicates()

    bought = lines[
        (lines["TRANS_CODE"] == "P") & (lines["TRANS_ACQUIRED_DISP_CD"] == "A")
        & (lines["shares"] > 0) & (lines["price"] > 0) & lines["date"].notna()
    ].copy()
    bought["value"] = bought["shares"] * bought["price"]
    purchases = bought.groupby("ACCESSION_NUMBER").agg(
        shares=("shares", "sum"),
        value=("value", "sum"),
        first_trade_date=("date", "min"),
        last_trade_date=("date", "max"),
        owned_after=("owned_after", "max"),
        n_lines=("shares", "size"),
    )

    relation = owners["RPTOWNER_RELATIONSHIP"].fillna("")
    owners = owners.assign(
        is_director=relation.str.contains("Director"),
        is_officer=relation.str.contains("Officer"),
        is_ten_percent=relation.str.contains("TenPercentOwner"),
    )
    people = owners.groupby("ACCESSION_NUMBER").agg(
        n_owners=("RPTOWNERCIK", "nunique"),
        owner_ciks=("RPTOWNERCIK", lambda ciks: ",".join(sorted(set(ciks.dropna())))),
        owner_name=("RPTOWNERNAME", "first"),
        is_director=("is_director", "any"),
        is_officer=("is_officer", "any"),
        is_ten_percent=("is_ten_percent", "any"),
        officer_title=("RPTOWNER_TITLE", "first"),
    )

    mentions = notes[notes["FOOTNOTE_TXT"].fillna("").str.contains(OFFERING_WORDS, case=False, regex=True)]
    table = (
        filings.set_index("ACCESSION_NUMBER")
        .join(purchases, how="inner")
        .join(people, how="left")
        .reset_index()
    )
    result = pd.DataFrame(
        {
            "accession": table["ACCESSION_NUMBER"],
            "filing_date": _dates(table["FILING_DATE"]).dt.strftime("%Y-%m-%d"),
            "issuer_cik": table["ISSUERCIK"],
            "issuer_name": table["ISSUERNAME"],
            "ticker": table["ISSUERTRADINGSYMBOL"].str.strip().str.upper(),
            "is_10b5_1": (table["AFF10B5ONE"].fillna("0").isin(["1", "true", "True"])).astype(int),
            "shares": table["shares"],
            "value": table["value"],
            "avg_price": table["value"] / table["shares"],
            "first_trade_date": table["first_trade_date"].dt.strftime("%Y-%m-%d"),
            "last_trade_date": table["last_trade_date"].dt.strftime("%Y-%m-%d"),
            "owned_after": table["owned_after"],
            "n_lines": table["n_lines"],
            "n_owners": table["n_owners"],
            "owner_ciks": table["owner_ciks"],
            "owner_name": table["owner_name"],
            "is_director": table["is_director"].fillna(False).astype(int),
            "is_officer": table["is_officer"].fillna(False).astype(int),
            "is_ten_percent": table["is_ten_percent"].fillna(False).astype(int),
            "officer_title": table["officer_title"],
            "mentions_offering": table["ACCESSION_NUMBER"].isin(mentions["ACCESSION_NUMBER"]).astype(int),
        }
    )
    counts = {"quarter": path.stem, "form4_filings": len(filings), "purchase_filings": len(result)}
    return result, owner_months, counts


def build(folder: Path = RAW_DIR, target: Path = HISTORY_DB) -> None:
    paths = sorted(folder.glob("*.zip"))
    if not paths:
        raise SystemExit("No SEC files found. Run: python -m trade_signal.research.sec_history")
    all_filings, all_months, all_counts = [], [], []
    for path in paths:
        filings, months, counts = quarter_tables(path)
        all_filings.append(filings)
        all_months.append(months)
        all_counts.append(counts)
        print(f"{counts['quarter']}: {counts['form4_filings']:>7,} Form 4s, {counts['purchase_filings']:>6,} with a purchase", flush=True)

    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    # A filing can appear in two quarterly files; keep it once.
    purchase_filings = pd.concat(all_filings).drop_duplicates("accession")
    purchase_filings.to_sql("purchase_filings", conn, if_exists="replace", index=False)
    pd.concat(all_months).drop_duplicates().to_sql("owner_months", conn, if_exists="replace", index=False)
    pd.DataFrame(all_counts).to_sql("quarter_counts", conn, if_exists="replace", index=False)
    conn.execute("CREATE INDEX IF NOT EXISTS purchase_filings_date ON purchase_filings (filing_date)")
    conn.commit()
    conn.close()
    print(f"{len(purchase_filings):,} purchase filings written to {target}")


if __name__ == "__main__":
    sys.exit(build())

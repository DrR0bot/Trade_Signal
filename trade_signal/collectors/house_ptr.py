"""House of Representatives collector: the Clerk's yearly index and periodic transaction reports.

The Clerk publishes one zip file per year listing every financial disclosure filed that
year. Reports of type P are periodic transaction reports (trades by a member, spouse or
dependent child). Each is one PDF. Reports filed electronically hold text; reports filed
on paper are scanned images, which this module does not read.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime

import pdfplumber
import requests

INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
REPORT_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc_id}.pdf"
TRANSACTION_REPORT = "P"
USER_AGENT = "trade-signal (personal research)"

PURCHASE = "P"
OWNERS = {"": "Member", "SP": "Spouse", "JT": "Joint", "DC": "Dependent child"}


class Scanned(ValueError):
    """The PDF holds no text: a paper report, scanned."""


@dataclass(frozen=True)
class IndexEntry:
    doc_id: str
    name: str  # as listed: "Hon. John Smith Jr."
    state_district: str
    filing_date: str  # ISO
    year: int

    @property
    def url(self) -> str:
        return REPORT_URL.format(year=self.year, doc_id=self.doc_id)


@dataclass(frozen=True)
class Trade:
    owner: str  # "", "SP", "JT" or "DC"
    asset: str
    ticker: str  # "" if the asset has none
    asset_type: str  # the Clerk's code: ST stock, OP option, GS government security...
    kind: str  # P purchase, S sale, "S (partial)", E exchange
    trade_date: str  # ISO
    notified_date: str  # ISO: when the member learned of the trade
    amount_low: int
    amount_high: int | None  # None for "Over $50,000,000"

    @property
    def amount(self) -> str:
        if self.amount_high is None:
            return f"over ${self.amount_low:,}"
        if self.amount_high == self.amount_low:  # a few filers give the exact amount
            return f"${self.amount_low:,}"
        return f"${self.amount_low:,} to ${self.amount_high:,}"


@dataclass(frozen=True)
class Report:
    doc_id: str
    name: str
    status: str  # "Member", "Candidate"...
    state_district: str
    trades: tuple[Trade, ...]
    unread_rows: int  # lines that look like a trade but could not be read in full


# --- Index ---------------------------------------------------------------------------


def _iso(us_date: str) -> str:
    return datetime.strptime(us_date.strip(), "%m/%d/%Y").date().isoformat()


def parse_index(zip_bytes: bytes) -> list[IndexEntry]:
    """The periodic transaction reports listed in a yearly index file."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".txt"))
        text = archive.read(name).decode("utf-8-sig", "replace")
    entries = []
    for row in csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE):
        if (row.get("FilingType") or "").strip() != TRANSACTION_REPORT:
            continue
        doc_id = (row.get("DocID") or "").strip()
        try:
            filing_date = _iso(row.get("FilingDate") or "")
        except ValueError:
            continue
        if not doc_id.isdigit():
            continue
        parts = [row.get(part) for part in ("Prefix", "First", "Last", "Suffix")]
        entries.append(
            IndexEntry(
                doc_id=doc_id,
                name=" ".join(part.strip() for part in parts if part and part.strip()),
                state_district=(row.get("StateDst") or "").strip(),
                filing_date=filing_date,
                year=int(filing_date[:4]),
            )
        )
    return entries


# --- Report --------------------------------------------------------------------------

_DATE = r"\d{1,2}/\d{1,2}/\d{4}"
_ROW = re.compile(
    rf"^(?:(?P<owner>SP|JT|DC)\s+)?(?P<asset>.*?)\s*\b(?P<kind>P|S \(partial\)|S|E)\s+"
    rf"(?P<date>{_DATE})\s+(?P<notified>{_DATE})\s+(?P<amount>.*)$"
)
_LOOSE_ROW = re.compile(rf"{_DATE}\s+{_DATE}")  # two dates side by side: a trade row of some kind
_MONEY = re.compile(r"\$([\d,]+(?:\.\d+)?)")
# The table heading, repeated at the top of each page, sometimes in the middle of a row.
_HEADING = ("ID Owner Asset Transaction", "Type Date Gains", "$200?")
_TICKER = re.compile(r"\(([A-Z][A-Z0-9.\-/]{0,7})\)")
_ASSET_TYPE = re.compile(r"\[([A-Z]{2})\]")
_LABEL = "\x00"  # section titles and field labels are set in small capitals, which extract as NULs
_FIELD = re.compile(r"^(Name|Status|State/District):\s*(.*)$")


def pdf_text(pdf_bytes: bytes) -> str:
    """The text of every page. Raises Scanned if there is none."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    if not text.strip():
        raise Scanned("no text in the PDF")
    return text


def _amount(text: str) -> tuple[int | None, int | None, bool]:
    """(low, high, complete) from the amount cell: '$1,001 - $15,000', 'Over $50,000,000',
    an exact amount ('$2,722.50'), or a range whose upper end wrapped to the next line
    ('$250,001 -')."""
    found = _MONEY.findall(text)
    values = [round(float(value.replace(",", ""))) for value in found]
    if not values:
        return None, None, False
    if "over" in text.lower():
        return values[0], None, True
    if len(values) >= 2:
        return values[0], values[1], True
    if "." in found[0] and not text.rstrip().endswith("-"):
        return values[0], values[0], True
    return values[0], None, False


def _asset_fields(asset: str) -> tuple[str, str, str]:
    """(asset text, ticker, asset type) from 'Amazon.com, Inc. - Common Stock (AMZN) [ST]'."""
    asset = " ".join(asset.split())
    kinds = _ASSET_TYPE.findall(asset)
    tickers = _TICKER.findall(asset)
    return asset, tickers[-1] if tickers else "", kinds[-1] if kinds else ""


def parse_report(text: str, doc_id: str = "") -> Report:
    """Read the trades of an electronically filed report from its text."""
    fields = {"Name": "", "Status": "", "State/District": ""}
    trades: list[Trade] = []
    unread = 0
    current: dict | None = None  # the row being read, until its asset text ends

    def finish() -> None:
        nonlocal current, unread
        if current is None:
            return
        low, high, complete = _amount(current["amount"])
        if low is None or not complete:
            unread += 1
        else:
            asset, ticker, asset_type = _asset_fields(current["asset"])
            trades.append(
                Trade(
                    owner=current["owner"], asset=asset, ticker=ticker, asset_type=asset_type,
                    kind=current["kind"], trade_date=current["date"], notified_date=current["notified"],
                    amount_low=low, amount_high=high,
                )
            )
        current = None

    for line in text.splitlines():
        line = line.strip()
        field = _FIELD.match(line)
        if field and not fields[field.group(1)]:
            fields[field.group(1)] = field.group(2).strip()
            continue
        if _LABEL in line:
            finish()  # 'Filing Status', 'Subholding Of', 'Description': the asset text is over
            continue
        row = _ROW.match(line)
        if row:
            finish()
            try:
                dates = _iso(row.group("date")), _iso(row.group("notified"))
            except ValueError:
                unread += 1
                continue
            current = {
                "owner": row.group("owner") or "", "asset": row.group("asset"), "kind": row.group("kind"),
                "date": dates[0], "notified": dates[1], "amount": row.group("amount"),
            }
            continue
        if _LOOSE_ROW.search(line):
            finish()
            unread += 1
            continue
        if current is None or line.startswith(_HEADING):
            continue
        if line.startswith("*") or line.startswith("Filing ID"):
            finish()  # the footnote under the table, or a new page
            continue
        # A continuation of the asset cell; the upper end of a wrapped amount sits at its right.
        if not _amount(current["amount"])[2]:
            wrapped = re.search(r"\s*\$[\d,]+\s*$", line)
            if wrapped:
                current["amount"] += " " + wrapped.group(0).strip()
                line = line[: wrapped.start()]
        current["asset"] += " " + line
    finish()
    return Report(
        doc_id=doc_id, name=fields["Name"], status=fields["Status"],
        state_district=fields["State/District"], trades=tuple(trades), unread_rows=unread,
    )


# --- Web -----------------------------------------------------------------------------


class HouseClient:
    """Downloads from the Clerk's site. The index is re-read only when it has changed."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._http = session or requests.Session()
        self._http.headers["User-Agent"] = USER_AGENT
        self._modified: dict[int, str] = {}

    def index(self, year: int) -> list[IndexEntry] | None:
        """The year's transaction reports, or None if the file is unchanged since the last call."""
        headers = {"If-Modified-Since": self._modified[year]} if year in self._modified else {}
        response = self._http.get(INDEX_URL.format(year=year), headers=headers, timeout=60)
        if response.status_code == 304:
            return None
        response.raise_for_status()
        if response.headers.get("Last-Modified"):
            self._modified[year] = response.headers["Last-Modified"]
        return parse_index(response.content)

    def report_pdf(self, entry: IndexEntry) -> bytes:
        response = self._http.get(entry.url, timeout=60)
        response.raise_for_status()
        if not response.content.startswith(b"%PDF"):
            raise requests.RequestException(f"{entry.url} did not return a PDF")
        return response.content

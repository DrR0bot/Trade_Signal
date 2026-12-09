"""SEC EDGAR Form 4 collector: reads the latest-filings feed and parses filings."""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import requests

FEED_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
FEED_PAGE_SIZE = 100  # EDGAR returns at most 100 entries per page

_ATOM = "{http://www.w3.org/2005/Atom}"
_OWNERSHIP_RE = re.compile(r"<ownershipDocument\b.*?</ownershipDocument>", re.DOTALL)


class SecBlocked(RuntimeError):
    """EDGAR refused the request (HTTP 403 or 429). Stop and wait; do not retry at once."""


@dataclass(frozen=True)
class FeedEntry:
    accession: str
    form: str
    accepted_at: str
    index_url: str


@dataclass(frozen=True)
class Owner:
    cik: str
    name: str
    is_director: bool
    is_officer: bool
    is_ten_percent_owner: bool
    is_other: bool
    officer_title: str


@dataclass(frozen=True)
class Transaction:
    security_title: str
    date: str
    code: str
    shares: float | None
    price: float | None
    acquired_disposed: str
    shares_owned_after: float | None = None


@dataclass(frozen=True)
class Form4:
    document_type: str
    issuer_cik: str
    issuer_name: str
    ticker: str
    owners: tuple[Owner, ...]
    aff10b5one: bool
    transactions: tuple[Transaction, ...]
    footnotes: tuple[str, ...] = ()
    # The filing as filed, kept so any signal feature can be derived later.
    source_xml: str = field(default="", repr=False, compare=False)


def parse_feed(xml_bytes: bytes) -> list[FeedEntry]:
    """Parse the Atom feed. Each filing is listed once per filer, so keep one per accession."""
    root = ET.fromstring(xml_bytes)
    entries: list[FeedEntry] = []
    seen: set[str] = set()
    for el in root.iter(f"{_ATOM}entry"):
        accession = (el.findtext(f"{_ATOM}id") or "").rsplit("=", 1)[-1].strip()
        if not accession or accession in seen:
            continue
        seen.add(accession)
        category = el.find(f"{_ATOM}category")
        title = (el.findtext(f"{_ATOM}title") or "").strip()
        form = (category.get("term") if category is not None else "") or title.split(" - ", 1)[0]
        link = el.find(f"{_ATOM}link")
        entries.append(
            FeedEntry(
                accession=accession,
                form=form.strip(),
                accepted_at=(el.findtext(f"{_ATOM}updated") or "").strip(),
                index_url=link.get("href", "") if link is not None else "",
            )
        )
    return entries


def submission_url(index_url: str) -> str:
    """Turn a filing index page URL into the URL of the complete submission text file."""
    suffix = "-index.htm"
    if not index_url.endswith(suffix):
        raise ValueError(f"unexpected filing index URL: {index_url!r}")
    return index_url[: -len(suffix)] + ".txt"


def extract_ownership_xml(submission_text: str) -> str:
    """Pull the ownership XML document out of a complete submission text file."""
    match = _OWNERSHIP_RE.search(submission_text)
    if not match:
        raise ValueError("no ownershipDocument found in submission")
    return match.group(0)


def _text(el: ET.Element | None, path: str) -> str:
    return ((el.findtext(path) if el is not None else None) or "").strip()


def _flag(text: str) -> bool:
    return text.strip().lower() in ("1", "true")


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def parse_form4(xml_text: str) -> Form4:
    """Parse an ownership XML document (Form 4 or 4/A) into a Form4."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"invalid ownership XML: {exc}") from exc
    if root.tag != "ownershipDocument":
        raise ValueError(f"unexpected root element: {root.tag!r}")

    owners = tuple(
        Owner(
            cik=_text(o, "reportingOwnerId/rptOwnerCik"),
            name=_text(o, "reportingOwnerId/rptOwnerName"),
            is_director=_flag(_text(o, "reportingOwnerRelationship/isDirector")),
            is_officer=_flag(_text(o, "reportingOwnerRelationship/isOfficer")),
            is_ten_percent_owner=_flag(_text(o, "reportingOwnerRelationship/isTenPercentOwner")),
            is_other=_flag(_text(o, "reportingOwnerRelationship/isOther")),
            officer_title=_text(o, "reportingOwnerRelationship/officerTitle"),
        )
        for o in root.findall("reportingOwner")
    )
    transactions = tuple(
        Transaction(
            security_title=_text(t, "securityTitle/value"),
            # Some filings add a time zone to the date ("2026-12-08-05:00"); keep the date.
            date=_text(t, "transactionDate/value")[:10],
            code=_text(t, "transactionCoding/transactionCode"),
            shares=_number(_text(t, "transactionAmounts/transactionShares/value")),
            price=_number(_text(t, "transactionAmounts/transactionPricePerShare/value")),
            acquired_disposed=_text(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
            shares_owned_after=_number(
                _text(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")
            ),
        )
        for t in root.findall("nonDerivativeTable/nonDerivativeTransaction")
    )
    return Form4(
        document_type=_text(root, "documentType"),
        issuer_cik=_text(root, "issuer/issuerCik"),
        issuer_name=_text(root, "issuer/issuerName"),
        ticker=_text(root, "issuer/issuerTradingSymbol"),
        owners=owners,
        aff10b5one=_flag(_text(root, "aff10b5One")),
        transactions=transactions,
        footnotes=tuple("".join(f.itertext()).strip() for f in root.findall("footnotes/footnote")),
        source_xml=xml_text,
    )


class SecClient:
    """EDGAR client that identifies itself and stays well under 10 requests per second."""

    def __init__(
        self,
        user_agent: str,
        min_interval: float = 0.25,
        session: requests.Session | None = None,
    ) -> None:
        self._session = session or requests.Session()
        self._session.headers.update(
            {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        )
        self._min_interval = min_interval
        self._last_request = 0.0

    def get(self, url: str, params: dict | None = None) -> requests.Response:
        wait = self._min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            response = self._session.get(url, params=params, timeout=30)
        finally:
            self._last_request = time.monotonic()
        if response.status_code in (403, 429):
            raise SecBlocked(f"EDGAR returned HTTP {response.status_code} for {url}")
        response.raise_for_status()
        return response

    def feed_page(self, start: int = 0) -> list[FeedEntry]:
        """One page of the latest insider filings, newest first."""
        params = {
            "action": "getcurrent",
            "type": "4",
            "owner": "only",
            "count": FEED_PAGE_SIZE,
            "start": start,
            "output": "atom",
        }
        return parse_feed(self.get(FEED_URL, params=params).content)

    def form4(self, entry: FeedEntry) -> Form4:
        response = self.get(submission_url(entry.index_url))
        text = response.content.decode("utf-8", errors="replace")
        return parse_form4(extract_ownership_xml(text))

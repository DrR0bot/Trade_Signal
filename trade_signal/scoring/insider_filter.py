"""Filter: keep Form 4 filings that report a large open-market purchase."""

from __future__ import annotations

import re
from dataclasses import dataclass

from trade_signal.collectors.sec_form4 import Form4

DEFAULT_MIN_USD = 250_000.0

# Decision reasons. ALERT is the only one that produces an alert.
ALERT = "alert"
AMENDMENT = "amendment"
NO_PURCHASE = "no_purchase"
NO_PRICE = "no_price"
PLAN_10B5_1 = "plan_10b5_1"
BELOW_THRESHOLD = "below_threshold"
OFFERING = "offering"
PRICE_MISMATCH = "price_mismatch"  # set by the poller, which can look up market prices
DUPLICATE = "duplicate"  # set by the poller: the same purchase was already alerted from another filing

# Outcomes where the filing reports an open-market purchase, alerted or not.
PURCHASE_REASONS = frozenset(
    {ALERT, NO_PRICE, PLAN_10B5_1, BELOW_THRESHOLD, OFFERING, PRICE_MISMATCH, DUPLICATE}
)

# Words in a footnote that mark shares bought from the company rather than on the market.
# In the 2016 to 2026 history such purchases lost money against small companies.
OFFERING_WORDS = r"offering|private placement|underwrit|subscription agreement"
PRICE_TOLERANCE = 0.3  # a reported price must be within 30% of the market price


def mentions_offering(form4: Form4) -> bool:
    return any(re.search(OFFERING_WORDS, note, re.IGNORECASE) for note in form4.footnotes)


def price_matches_market(reported: float, market: float) -> bool:
    """False for preferred shares, typing errors and private deals reported as purchases."""
    return 1 - PRICE_TOLERANCE < reported / market < 1 + PRICE_TOLERANCE


@dataclass(frozen=True)
class Purchase:
    shares: float
    value: float
    avg_price: float
    first_date: str
    last_date: str


@dataclass(frozen=True)
class Decision:
    reason: str
    purchase: Purchase | None = None


def _purchase_lines(form4: Form4) -> list:
    return [t for t in form4.transactions if t.code == "P" and t.acquired_disposed == "A"]


def purchase_key(form4: Form4) -> tuple:
    """Identifies one purchase across filings.

    Related filers (a fund and its manager, say) each file their own Form 4 for the same
    purchase, with identical lines. Two insiders who each bought the same number of
    shares differ in the shares they own afterwards, so they stay separate.
    """
    lines = frozenset(
        (t.date, t.shares, t.price, t.shares_owned_after) for t in _purchase_lines(form4)
    )
    return form4.issuer_cik, lines


def summarise_purchase(form4: Form4) -> Purchase | None:
    """Total the open-market purchase lines that state both shares and price."""
    priced = [t for t in _purchase_lines(form4) if t.shares and t.price]
    if not priced:
        return None
    shares = sum(t.shares for t in priced)
    value = sum(t.shares * t.price for t in priced)
    return Purchase(
        shares=shares,
        value=value,
        avg_price=value / shares,
        first_date=min(t.date for t in priced),
        last_date=max(t.date for t in priced),
    )


def evaluate(form4: Form4, min_usd: float = DEFAULT_MIN_USD) -> Decision:
    """Decide whether a filing is an open-market cash purchase worth at least min_usd.

    The threshold applies to the total of all purchase lines in the filing,
    because insiders often split one purchase across several lines.
    """
    if form4.document_type != "4":
        return Decision(AMENDMENT)
    if not _purchase_lines(form4):
        return Decision(NO_PURCHASE)
    purchase = summarise_purchase(form4)
    if purchase is None:
        return Decision(NO_PRICE)
    if form4.aff10b5one:
        return Decision(PLAN_10B5_1)
    if purchase.value < min_usd:
        return Decision(BELOW_THRESHOLD, purchase)
    if mentions_offering(form4):
        return Decision(OFFERING, purchase)
    return Decision(ALERT, purchase)

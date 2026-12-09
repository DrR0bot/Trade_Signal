"""Signal features: what is known about each insider purchase when its filing is published.

Features are computed from the stored filing every time, so a new feature applies to
every purchase already collected.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from trade_signal.collectors.sec_form4 import Form4, parse_form4
from trade_signal.research.replay import in_regular_hours
from trade_signal.scoring.insider_filter import summarise_purchase


@dataclass(frozen=True)
class Signal:
    accession: str
    ticker: str
    issuer_name: str
    accepted_at: datetime  # when EDGAR published the filing
    status: str  # filter outcome: alert, below_threshold, plan_10b5_1
    value: float  # dollars bought
    shares: float
    avg_price: float
    role: str  # most senior role among the buyers: officer, director, ten_percent_owner, other
    officer_title: str
    n_owners: int
    is_10b5_1: bool
    filing_delay_days: int | None  # days from the last purchase to publication
    stake_increase_pct: float | None  # shares bought as a share of the holding before
    in_market_hours: bool  # published while the regular session was open


def _role(form4: Form4) -> str:
    if any(o.is_officer for o in form4.owners):
        return "officer"
    if any(o.is_director for o in form4.owners):
        return "director"
    if any(o.is_ten_percent_owner for o in form4.owners):
        return "ten_percent_owner"
    return "other"


def _stake_increase_pct(form4: Form4, shares_bought: float) -> float | None:
    """Approximate: assumes the purchase lines all add to the same holding."""
    lines = [
        t
        for t in form4.transactions
        if t.code == "P" and t.acquired_disposed == "A" and t.shares and t.price
    ]
    after = lines[-1].shares_owned_after if lines else None
    if after is None or after - shares_bought <= 0:
        return None
    return 100 * shares_bought / (after - shares_bought)


def signal_from(form4: Form4, accession: str, accepted_at: str, status: str) -> Signal | None:
    """Build the features for one filing, or None if it has no priced purchase."""
    purchase = summarise_purchase(form4)
    if purchase is None:
        return None
    try:
        accepted = datetime.fromisoformat(accepted_at)
        delay = (accepted.date() - date.fromisoformat(purchase.last_date)).days
    except ValueError:
        return None
    return Signal(
        accession=accession,
        ticker=form4.ticker.strip().upper(),
        issuer_name=form4.issuer_name,
        accepted_at=accepted,
        status=status,
        value=purchase.value,
        shares=purchase.shares,
        avg_price=purchase.avg_price,
        role=_role(form4),
        officer_title=next((o.officer_title for o in form4.owners if o.officer_title), ""),
        n_owners=len(form4.owners),
        is_10b5_1=form4.aff10b5one,
        filing_delay_days=delay,
        stake_increase_pct=_stake_increase_pct(form4, purchase.shares),
        in_market_hours=in_regular_hours(accepted),
    )


def load_signals(conn: sqlite3.Connection) -> list[Signal]:
    """Every stored purchase filing as a Signal, oldest first."""
    rows = conn.execute(
        "SELECT accession, accepted_at, status, ownership_xml FROM filings"
        " WHERE ownership_xml IS NOT NULL ORDER BY accepted_at, accession"
    )
    signals = []
    for accession, accepted_at, status, xml in rows:
        signal = signal_from(parse_form4(xml), accession, accepted_at, status)
        if signal is not None:
            signals.append(signal)
    return signals

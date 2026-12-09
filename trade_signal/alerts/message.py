"""Alert text: five plain lines with who bought, size, price and the filing link."""

from __future__ import annotations

from datetime import datetime

from trade_signal.collectors.sec_form4 import Form4, Owner
from trade_signal.scoring.insider_filter import Purchase


def describe_owner(owner: Owner) -> str:
    roles = []
    if owner.is_officer:
        roles.append(owner.officer_title or "Officer")
    if owner.is_director:
        roles.append("Director")
    if owner.is_ten_percent_owner:
        roles.append("10% owner")
    if owner.is_other:
        roles.append("Other")
    return f"{owner.name} ({', '.join(roles)})" if roles else owner.name


def describe_owners(owners: tuple[Owner, ...]) -> str:
    if not owners:
        return "Unknown"
    first = describe_owner(owners[0])
    return first if len(owners) == 1 else f"{first} and {len(owners) - 1} more"


def _accepted(accepted_at: str) -> str:
    """Show EDGAR's acceptance time, which is Eastern time, without seconds."""
    try:
        return datetime.fromisoformat(accepted_at).strftime("%Y-%m-%d %H:%M ET")
    except ValueError:
        return accepted_at or "unknown"


def format_alert(form4: Form4, purchase: Purchase, index_url: str, accepted_at: str) -> str:
    """The first line is the headline; channels may show it as the notification title."""
    ticker = f" ({form4.ticker})" if form4.ticker else ""
    traded = (
        purchase.first_date
        if purchase.first_date == purchase.last_date
        else f"{purchase.first_date} to {purchase.last_date}"
    )
    return "\n".join(
        [
            f"INSIDER BUY: {form4.issuer_name}{ticker}",
            f"Who: {describe_owners(form4.owners)}",
            f"Size: {purchase.shares:,.0f} shares, ${purchase.value:,.0f} total",
            f"Price: ${purchase.avg_price:,.2f} average, traded {traded}",
            f"Filing: {index_url} (accepted {_accepted(accepted_at)})",
        ]
    )

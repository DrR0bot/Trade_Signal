"""Alert text for a House transaction report: five plain lines."""

from __future__ import annotations

from datetime import date

from trade_signal.collectors.house_ptr import OWNERS, IndexEntry, Report, Trade
from trade_signal.scoring.house_filter import OPTION

MAX_LISTED = 4


def _totals(trades: list[Trade]) -> list[tuple[str, int, int | None]]:
    """One line per stock: (label, lowest possible total, highest possible total), largest first.

    Several purchases of one stock are added up: the total lies between the sum of the
    lower ends and the sum of the upper ends. An open-ended range leaves the total open.
    """
    totals: dict[str, list] = {}
    for trade in trades:
        label = f"{trade.ticker} options" if trade.asset_type == OPTION else trade.ticker
        low, high = totals.setdefault(label, [0, 0])
        totals[label] = [
            low + trade.amount_low,
            None if high is None or trade.amount_high is None else high + trade.amount_high,
        ]
    return sorted(((label, low, high) for label, (low, high) in totals.items()), key=lambda row: -row[1])


def _money(low: int, high: int | None) -> str:
    if high is None:
        return f"over ${low:,}"
    return f"${low:,}" if high == low else f"${low:,} to ${high:,}"


def format_house_alert(entry: IndexEntry, report: Report, bought: list[Trade]) -> str:
    """The first line is the headline; channels may show it as the notification title."""
    totals = _totals(bought)
    listed = "; ".join(f"{label} {_money(low, high)}" for label, low, high in totals[:MAX_LISTED])
    if len(totals) > MAX_LISTED:
        listed += f"; and {len(totals) - MAX_LISTED} more"
    owners = sorted({OWNERS.get(trade.owner, trade.owner) for trade in bought})
    first, last = min(t.trade_date for t in bought), max(t.trade_date for t in bought)
    filed = date.fromisoformat(entry.filing_date)
    newest, oldest = (filed - date.fromisoformat(last)).days, (filed - date.fromisoformat(first)).days
    traded = first if first == last else f"{first} to {last}"
    delay = f"{newest}" if newest == oldest else f"{newest} to {oldest}"
    others = len(report.trades) - len(bought)
    rest = f"{others} other trades in the report" if others else "no other trades in the report"
    if report.unread_rows:
        rest += f", {report.unread_rows} rows not read"
    return "\n".join(
        [
            f"HOUSE BUY: {entry.name} ({entry.state_district})",
            f"Bought: {listed}",
            f"Account of: {', '.join(owners).lower()}; {rest}",
            f"Traded: {traded}, filed {entry.filing_date} ({delay} days later)",
            f"Report: {entry.url}",
        ]
    )

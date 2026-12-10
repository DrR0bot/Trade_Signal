"""Which trades in a House transaction report are worth an alert."""

from __future__ import annotations

from trade_signal.collectors.house_ptr import PURCHASE, Report, Trade

# Reports give ranges, not amounts. The lowest range is $1,001 to $15,000; the default
# asks for the next one up. In 2026 that is about one report a week.
DEFAULT_MIN_USD = 15_001
STOCK = "ST"
OPTION = "OP"


def purchases(report: Report, min_usd: int = DEFAULT_MIN_USD) -> list[Trade]:
    """Purchases of a listed stock, or of options on one, whose range starts at `min_usd` or more."""
    return [
        trade
        for trade in report.trades
        if trade.kind == PURCHASE
        and trade.asset_type in (STOCK, OPTION)
        and trade.ticker
        and trade.amount_low >= min_usd
    ]

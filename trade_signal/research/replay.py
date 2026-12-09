"""Rule replay: apply an entry and exit rule to a recorded price path.

A replay is an estimate. Within one minute bar the order of the high and the low
is unknown, and real orders may fill worse than the prices assumed here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from trade_signal.brokers.alpaca import Bar

EASTERN = ZoneInfo("America/New_York")
SESSION_OPEN = time(9, 30)
SESSION_CLOSE = time(16, 0)


def in_regular_hours(moment: datetime) -> bool:
    eastern = moment.astimezone(EASTERN)
    return eastern.weekday() < 5 and SESSION_OPEN <= eastern.time() < SESSION_CLOSE


def _session_close(day: date) -> datetime:
    return datetime.combine(day, SESSION_CLOSE, tzinfo=EASTERN)


@dataclass(frozen=True)
class Rule:
    trail_pct: float | None = 8.0  # sell when price falls this far below its high; None = off
    max_hold_sessions: int = 20  # sell at the close of this session; 1 = same day
    entry_delay_minutes: int = 0  # wait this long after publication before buying
    cost_pct_per_side: float = 0.2  # assumed cost of crossing the bid-ask gap, each way

    def label(self) -> str:
        trail = "no stop" if self.trail_pct is None else f"{self.trail_pct:g}% trail"
        return f"{trail}, {self.max_hold_sessions} sessions, +{self.entry_delay_minutes} min"


@dataclass(frozen=True)
class Outcome:
    entry_time: datetime
    entry_price: float
    exit_time: datetime
    exit_price: float
    reason: str  # trailing_stop, time_limit, or open (data ended first)
    return_pct: float  # after assumed costs
    sessions_held: int
    complete: bool  # False when the position was still open at the end of the data


def replay(
    bars: list[Bar],
    signal_time: datetime,
    rule: Rule,
    complete_through: datetime | None = None,
) -> Outcome | None:
    """Buy at the open of the first regular-hours bar after the signal, then apply the rule.

    complete_through is the time up to which the bars are known to be complete; it lets
    the last session count as closed. Returns None if there was nothing to buy.
    """
    earliest = signal_time + timedelta(minutes=rule.entry_delay_minutes)
    tradable = [b for b in bars if b.time >= earliest and in_regular_hours(b.time)]
    if not tradable:
        return None

    entry = tradable[0]
    cost = rule.cost_pct_per_side / 100
    high = entry.open
    sessions = 0
    current_day = None

    def outcome(bar: Bar, price: float, reason: str) -> Outcome:
        net = (price * (1 - cost)) / (entry.open * (1 + cost)) - 1
        return Outcome(
            entry_time=entry.time,
            entry_price=entry.open,
            exit_time=bar.time,
            exit_price=price,
            reason=reason,
            return_pct=100 * net,
            sessions_held=sessions,
            complete=reason != "open",
        )

    for index, bar in enumerate(tradable):
        day = bar.time.astimezone(EASTERN).date()
        if day != current_day:
            current_day = day
            sessions += 1

        if rule.trail_pct is not None:
            # The stop uses the high before this bar: within a bar, high-then-low is unknown.
            stop = high * (1 - rule.trail_pct / 100)
            if bar.low <= stop:
                return outcome(bar, min(stop, bar.open), "trailing_stop")
            high = max(high, bar.high)

        following = tradable[index + 1] if index + 1 < len(tradable) else None
        last_of_session = (
            following is None or following.time.astimezone(EASTERN).date() != day
        )
        if last_of_session and sessions >= rule.max_hold_sessions:
            session_over = following is not None or (
                complete_through is not None and complete_through >= _session_close(day)
            )
            if session_over:
                return outcome(bar, bar.close, "time_limit")

    last = tradable[-1]
    return outcome(last, last.close, "open")

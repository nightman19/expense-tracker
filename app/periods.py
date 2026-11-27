from calendar import monthrange
from datetime import date, timedelta
from typing import Literal

Period = Literal["day", "week", "month"]


def period_window(period: Period, anchor: date) -> tuple[date, date]:
    """Return the inclusive (start, end) dates of the period containing `anchor`.

    - day:   just that date
    - week:  Monday through Sunday (weeks start on Monday)
    - month: first through last day of the calendar month

    Kept as a pure function (no DB, no 'today') so every boundary case can be
    unit-tested directly.
    """
    if period == "day":
        return anchor, anchor
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())  # Monday == 0
        return monday, monday + timedelta(days=6)
    first = anchor.replace(day=1)
    last = anchor.replace(day=monthrange(anchor.year, anchor.month)[1])
    return first, last

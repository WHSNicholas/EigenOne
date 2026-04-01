"""Working-day month boundary utilities.

Months are defined by working days (Mon-Fri), not calendar days:
- Month end = last weekday on or before the last calendar day
- Month start = day after the previous month's working-day end

Example: February 2026 (28th is a Saturday)
  Calendar:    Feb 1 – Feb 28
  Working-day: Jan 31 – Feb 27
"""

from calendar import monthrange
from datetime import date, timedelta


def working_month_end(year: int, month: int) -> date:
    """Last weekday (Mon-Fri) on or before the last calendar day."""
    _, last_day = monthrange(year, month)
    d = date(year, month, last_day)
    while d.weekday() >= 5:  # 5=Sat, 6=Sun
        d -= timedelta(days=1)
    return d


def working_month_start(year: int, month: int) -> date:
    """Day after the previous month's working_month_end."""
    if month == 1:
        prev_end = working_month_end(year - 1, 12)
    else:
        prev_end = working_month_end(year, month - 1)
    return prev_end + timedelta(days=1)


def working_month_range(year: int, month: int) -> tuple[date, date]:
    """Return (start, end) for the working-day month."""
    return working_month_start(year, month), working_month_end(year, month)


def is_working_month(start_date: date, end_date: date) -> bool:
    """Check if a date range matches a working month (for display formatting)."""
    expected_start, expected_end = working_month_range(end_date.year, end_date.month)
    return start_date == expected_start and end_date == expected_end

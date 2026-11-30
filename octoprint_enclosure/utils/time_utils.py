from __future__ import annotations

from datetime import datetime, time, timedelta

HHMM_FORMAT = "%H:%M"


def parse_hhmm(value: str) -> time:
    """Read a time of day in the HH:MM format.

    Args:
        value (str): The text to read.

    Returns:
        time: The time of day.

    Raises:
        ValueError: If the text is not in the HH:MM format.

    Examples:
        >>> parse_hhmm("09:30")
        datetime.time(9, 30)
        >>> parse_hhmm("0")
        Traceback (most recent call last):
        ...
        ValueError: '0' is not a time of day in the HH:MM format

    """
    try:
        return datetime.strptime(value, HHMM_FORMAT).time()  # noqa: DTZ007 - only the time of day is kept
    except ValueError:
        msg = f"{value!r} is not a time of day in the HH:MM format"
        raise ValueError(msg) from None


def seconds_until_next(time_of_day: time) -> float:
    """Seconds until the next occurrence of a time of day, today or tomorrow."""
    now = datetime.now().astimezone()
    next_occurrence = datetime.combine(now.date(), time_of_day).astimezone()
    if next_occurrence < now:
        next_occurrence = datetime.combine(now.date() + timedelta(days=1), time_of_day).astimezone()

    return (next_occurrence - now).total_seconds()

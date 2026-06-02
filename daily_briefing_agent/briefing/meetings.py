"""Pure helpers to bucket calendar events into day groups for the briefing.

No network dependency here, so the grouping logic is unit-tested without a real calendar.
`calendar_google.py` does the (impure) reading; this shapes it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None


def day_label(d: date, today: date) -> str:
    """'Today' / 'Tomorrow' / 'Tue, Jun 2' for a day header."""
    delta = (d - today).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Tomorrow"
    return d.strftime("%a, %b %-d")


def time_label(ev: dict[str, Any]) -> str:
    """'All day' or a friendly start time like '9:00 am'."""
    if ev.get("all_day"):
        return "All day"
    dt = _parse(ev.get("start", ""))
    return dt.strftime("%-I:%M %p").lower() if dt else ""


def group_by_day(events: list[dict[str, Any]], today: date, days: int) -> list[dict[str, Any]]:
    """Bucket events into one group per calendar day within [today, today+days), in date
    order. Each event gains a `time_label`; within a day, all-day events sort first, then by
    start time. Days with no events are omitted (no empty headers)."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        dt = _parse(ev.get("start", ""))
        if dt is None:
            continue
        offset = (dt.date() - today).days
        if offset < 0 or offset >= days:
            continue
        buckets.setdefault(dt.date().isoformat(), []).append({**ev, "time_label": time_label(ev)})

    groups: list[dict[str, Any]] = []
    for iso in sorted(buckets):
        evs = sorted(buckets[iso], key=lambda e: (not e.get("all_day", False), e.get("start", "")))
        d = date.fromisoformat(iso)
        groups.append({"date": iso, "label": day_label(d, today), "events": evs})
    return groups

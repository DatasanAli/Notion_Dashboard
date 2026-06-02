"""Tests for the pure calendar grouping + provider parsers (no calendar/network)."""

from datetime import date, datetime

from daily_briefing_agent.briefing.meetings import day_label, group_by_day, time_label

TODAY = date(2026, 5, 31)


def _ev(start, **o):
    return {"title": "Mtg", "start": start, "end": start, "all_day": False,
            "calendar": "Work", "location": "", **o}


def test_day_label_today_tomorrow_and_date():
    assert day_label(date(2026, 5, 31), TODAY) == "Today"
    assert day_label(date(2026, 6, 1), TODAY) == "Tomorrow"
    assert day_label(date(2026, 6, 2), TODAY) == "Tue, Jun 2"


def test_time_label_timed_and_all_day():
    assert time_label(_ev("2026-06-01T09:00:00")) == "9:00 am"
    assert time_label(_ev("2026-06-01T14:30:00")) == "2:30 pm"
    assert time_label(_ev("2026-06-01T00:00:00", all_day=True)) == "All day"


def test_groups_by_day_within_window_and_drops_out_of_range():
    events = [
        _ev("2026-06-01T09:00:00", title="A"),
        _ev("2026-06-01T15:00:00", title="B"),
        _ev("2026-05-31T11:00:00", title="Today mtg"),
        _ev("2026-06-09T10:00:00", title="Too far"),   # outside 3-day window
        _ev("2026-05-20T10:00:00", title="Past"),       # before today
    ]
    groups = group_by_day(events, TODAY, days=3)
    # Two days have events (today + Jun 1); out-of-window dropped, no empty headers.
    assert [g["label"] for g in groups] == ["Today", "Tomorrow"]
    jun1 = next(g for g in groups if g["label"] == "Tomorrow")
    assert [e["title"] for e in jun1["events"]] == ["A", "B"]      # sorted by start
    assert jun1["events"][0]["time_label"] == "9:00 am"


def test_all_day_events_sort_first_within_day():
    events = [
        _ev("2026-06-01T09:00:00", title="Timed"),
        _ev("2026-06-01T00:00:00", title="AllDay", all_day=True),
    ]
    [g] = group_by_day(events, TODAY, days=3)
    assert [e["title"] for e in g["events"]] == ["AllDay", "Timed"]


def test_bad_timestamps_skipped_and_empty_is_safe():
    assert group_by_day([], TODAY, days=3) == []
    assert group_by_day([_ev("not-a-date")], TODAY, days=3) == []


# --- Google provider parser (pure) -----------------------------------------

def test_parse_google_all_day_and_timed():
    from daily_briefing_agent.calendar_google import _parse_google_event

    allday = _parse_google_event(
        {"summary": "Team event", "start": {"date": "2026-06-01"}, "end": {"date": "2026-06-02"}},
        "you@example.com",
    )
    assert allday == {"title": "Team event", "start": "2026-06-01T00:00:00",
                      "end": "2026-06-02T00:00:00", "all_day": True,
                      "calendar": "you@example.com", "location": ""}

    # Naive dateTime (no offset) passes through unchanged — deterministic across machines.
    timed = _parse_google_event(
        {"summary": "Sync", "start": {"dateTime": "2026-06-01T09:00:00"},
         "end": {"dateTime": "2026-06-01T10:00:00"}, "location": "Zoom"},
        "Work",
    )
    assert timed["all_day"] is False
    assert timed["start"] == "2026-06-01T09:00:00" and timed["location"] == "Zoom"


def test_parse_google_tz_aware_converts_and_missing_title():
    from daily_briefing_agent.calendar_google import _parse_google_event

    ev = _parse_google_event({"start": {"dateTime": "2026-06-01T09:00:00+00:00"}}, "Work")
    assert ev["title"] == "(no title)" and ev["all_day"] is False
    datetime.fromisoformat(ev["start"])  # local-naive, still parseable

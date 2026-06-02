"""Unit tests for the pure analysis functions.

No Notion, no models — synthetic Task dicts only. These guard the briefing's
correctness independent of any agent behavior.
"""

from datetime import date

import pytest

from daily_briefing_agent.briefing import analyze

TODAY = date(2026, 5, 29)


def make_task(**overrides):
    """A normalized Task dict (query_tasks contract) with sensible defaults."""
    base = {
        "id": overrides.get("id", "id-x"),
        "url": "https://notion.so/x",
        "task": "A task",
        "status": "To Do",
        "priority": None,
        "domain": "Legal",
        "due": None,
        "next_action": "",
        "link": None,
        "notes": "",
        "blocked_by": [],
        "blocked_by_titles": [],
        "blocks": [],
        "blocks_titles": [],
        "last_edited": "2026-05-29T09:00:00.000Z",
    }
    base.update(overrides)
    return base


# --- predicates ------------------------------------------------------------


def test_overdue_due_today_and_future():
    assert analyze.is_overdue(make_task(due="2026-05-28"), TODAY)
    assert not analyze.is_overdue(make_task(due="2026-05-29"), TODAY)
    assert not analyze.is_overdue(make_task(due="2026-05-30"), TODAY)
    assert analyze.is_due_today(make_task(due="2026-05-29"), TODAY)
    assert not analyze.is_due_today(make_task(due="2026-05-28"), TODAY)


def test_due_soon_horizon_boundaries():
    # due_soon = strictly after today, up to today+horizon (3 days here)
    assert not analyze.is_due_soon(make_task(due="2026-05-29"), TODAY, 3)  # today -> not "soon"
    assert analyze.is_due_soon(make_task(due="2026-05-30"), TODAY, 3)      # tomorrow
    assert analyze.is_due_soon(make_task(due="2026-06-01"), TODAY, 3)      # +3 days, inclusive
    assert not analyze.is_due_soon(make_task(due="2026-06-02"), TODAY, 3)  # +4 days, out
    assert not analyze.is_due_soon(make_task(due="2026-05-28"), TODAY, 3)  # overdue, not "soon"


def test_due_soon_surfaces_in_top_priorities():
    # The 5/31-on-5/30 fix: a task due in 2 days must appear as a priority.
    rows = [make_task(id="x", due="2026-05-31", task="Due soon task")]
    top = analyze.rank_top_priorities(rows, TODAY, limit=7, due_soon_days=3)
    assert len(top) == 1
    assert top[0]["task"] == "Due soon task"
    assert top[0]["why"] == "due in 2d (2026-05-31)"


def test_priority_buckets_order_overdue_today_soon():
    rows = [
        make_task(id="soon", due="2026-05-31", task="soon"),
        make_task(id="today", due="2026-05-29", task="today"),
        make_task(id="over", due="2026-05-20", task="over"),
    ]
    top = analyze.rank_top_priorities(rows, TODAY, limit=7, due_soon_days=3)
    assert [t["task"] for t in top] == ["over", "today", "soon"]


def test_overdue_ignores_done():
    # Done rows are normally filtered out upstream, but the predicate must still hold.
    assert not analyze.is_overdue(make_task(due="2026-05-01", status="Done"), TODAY)


def test_due_with_datetime_string():
    assert analyze.is_due_today(make_task(due="2026-05-29T14:00:00.000Z"), TODAY)


def test_doing_and_blocked():
    assert analyze.is_doing(make_task(status="Doing"))
    assert analyze.is_blocked(make_task(status="Blocked"))
    assert analyze.is_blocked(make_task(blocked_by=["id-1"]))
    assert not analyze.is_blocked(make_task(status="To Do"))


def test_stale_requires_active_status_and_age():
    old = "2026-05-10T09:00:00.000Z"  # 19 days before TODAY
    assert analyze.is_stale(make_task(status="To Do", last_edited=old), TODAY, 10)
    assert analyze.is_stale(make_task(status="Doing", last_edited=old), TODAY, 10)
    # Blocked is not an active status -> never stale
    assert not analyze.is_stale(make_task(status="Blocked", last_edited=old), TODAY, 10)
    # Recently edited -> not stale
    recent = "2026-05-27T09:00:00.000Z"
    assert not analyze.is_stale(make_task(status="To Do", last_edited=recent), TODAY, 10)


def test_priority_rank_orders_and_handles_empty():
    assert analyze.priority_rank(make_task(priority="High")) == 0
    assert analyze.priority_rank(make_task(priority="Medium")) == 1
    assert analyze.priority_rank(make_task(priority="Low")) == 2
    assert analyze.priority_rank(make_task(priority=None)) == 3  # empty sorts last


# --- per-domain summary ----------------------------------------------------


def test_build_domain_summary_counts_and_lists():
    rows = [
        make_task(id="1", due="2026-05-20", priority="High"),          # overdue
        make_task(id="2", due="2026-05-29"),                            # due today
        make_task(id="3", status="Doing"),                             # doing
        make_task(id="4", status="Blocked", blocked_by=["1"],
                  blocked_by_titles=["A task"]),                       # blocked
        make_task(id="5", status="To Do",
                  last_edited="2026-05-01T09:00:00.000Z"),             # stale (28d)
    ]
    s = analyze.build_domain_summary("Legal", rows, TODAY, 10)
    assert s["domain"] == "Legal"
    assert s["counts"]["open"] == 5
    assert s["counts"]["overdue"] == 1
    assert s["counts"]["doing"] == 1
    assert s["counts"]["blocked"] == 1
    assert s["counts"]["stale"] == 1
    assert s["due_today"][0]["task"] == "A task"
    assert s["blocked"][0]["blocked_by_titles"] == ["A task"]
    assert s["stale"][0]["days_since_edit"] == 28
    # domain_top is ranked; the overdue high-priority item must lead.
    assert s["domain_top"][0]["why"].startswith("overdue")


def test_build_domain_summary_includes_due_soon():
    rows = [make_task(id="1", due="2026-05-31", task="Soon")]  # 2 days out
    s = analyze.build_domain_summary("Legal", rows, TODAY, 10, due_soon_days=3)
    assert s["counts"]["due_soon"] == 1
    assert s["due_soon"][0]["task"] == "Soon"
    assert s["due_soon"][0]["why"] == "due in 2d (2026-05-31)"


# --- cross-domain ranking --------------------------------------------------


def test_rank_top_priorities_ordering():
    rows = [
        make_task(id="a", domain="Legal", due="2026-05-20"),            # overdue
        make_task(id="b", domain="Marketing", due="2026-05-29"),        # due today
        make_task(id="c", domain="Legal", priority="High", status="Doing"),  # high active
        make_task(id="d", domain="Legal", priority="Low", status="To Do"),   # excluded
    ]
    top = analyze.rank_top_priorities(rows, TODAY, limit=7)
    ids_by_task = [t["task"] for t in top]
    # overdue first, then due today, then high-priority active; the low To Do is excluded.
    assert len(top) == 3
    assert top[0]["why"].startswith("overdue")
    assert top[1]["why"] == "due today"
    assert top[2]["why"] == "high priority"


def test_rank_top_priorities_respects_limit():
    rows = [make_task(id=str(i), due="2026-05-20") for i in range(10)]
    assert len(analyze.rank_top_priorities(rows, TODAY, limit=7)) == 7


def test_resolve_dependencies_flags_cross_domain():
    rows = [
        make_task(id="blocker", domain="Operations", task="Permit"),
        make_task(
            id="blocked", domain="Legal", task="File suit",
            blocked_by=["blocker"], blocked_by_titles=["Permit"], status="Blocked",
        ),
    ]
    deps = analyze.resolve_dependencies(rows)
    assert len(deps) == 1
    assert deps[0]["task"] == "File suit"
    assert deps[0]["cross_domain"] is True
    assert deps[0]["blocked_by"][0]["domain"] == "Operations"


def test_resolve_dependencies_same_domain_not_cross():
    rows = [
        make_task(id="b1", domain="Legal", task="Step 1"),
        make_task(id="b2", domain="Legal", task="Step 2",
                  blocked_by=["b1"], blocked_by_titles=["Step 1"]),
    ]
    deps = analyze.resolve_dependencies(rows)
    assert deps[0]["cross_domain"] is False


def test_malformed_dates_do_not_crash():
    assert analyze.parse_due("not-a-date") is None
    assert analyze.parse_edited("garbage") is None
    assert analyze.days_since_edit(make_task(last_edited=None), TODAY) is None

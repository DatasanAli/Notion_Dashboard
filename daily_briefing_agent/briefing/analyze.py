"""Pure analysis functions over normalized Task dicts.

No agent framework, no Notion, no model calls — so this is unit-testable in isolation.
Everything takes plain dicts (the `query_tasks` contract) plus a `today` date, and
returns plain data.

Categorization rules:
  overdue   : Due < today
  due_today : Due == today
  doing     : Status == "Doing"
  blocked   : Status == "Blocked" OR non-empty Blocked by
  stale     : Status in {To Do, Doing} AND last_edited older than threshold days
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from ..config import ACTIVE_STATUSES, DONE_STATUS, PRIORITY_ORDER

Task = dict[str, Any]


# --- date helpers ----------------------------------------------------------


def parse_due(due: str | None) -> date | None:
    """Notion `Due.start` is an ISO date or datetime; we compare on the date part."""
    if not due:
        return None
    try:
        return date.fromisoformat(due[:10])
    except ValueError:
        return None


def parse_edited(last_edited: str | None) -> datetime | None:
    if not last_edited:
        return None
    try:
        # Notion returns e.g. "2026-05-20T14:03:00.000Z"
        return datetime.fromisoformat(last_edited.replace("Z", "+00:00"))
    except ValueError:
        return None


def days_since_edit(task: Task, today: date) -> int | None:
    edited = parse_edited(task.get("last_edited"))
    if edited is None:
        return None
    return (today - edited.date()).days


# --- predicates ------------------------------------------------------------


def is_open(task: Task) -> bool:
    return task.get("status") != DONE_STATUS


def is_overdue(task: Task, today: date) -> bool:
    due = parse_due(task.get("due"))
    return bool(due and due < today and is_open(task))


def is_due_today(task: Task, today: date) -> bool:
    return parse_due(task.get("due")) == today and is_open(task)


def is_due_soon(task: Task, today: date, horizon_days: int) -> bool:
    """Due within the next `horizon_days` (after today, up to and including today+horizon).
    Overdue and due-today are their own buckets, so they're excluded here."""
    due = parse_due(task.get("due"))
    return bool(due and today < due <= today + timedelta(days=horizon_days) and is_open(task))


def is_doing(task: Task) -> bool:
    return task.get("status") == "Doing"


def is_blocked(task: Task) -> bool:
    return task.get("status") == "Blocked" or bool(task.get("blocked_by"))


def is_stale(task: Task, today: date, threshold_days: int) -> bool:
    if task.get("status") not in ACTIVE_STATUSES:
        return False
    days = days_since_edit(task, today)
    return days is not None and days >= threshold_days


def priority_rank(task: Task) -> int:
    """Lower sorts first. Unknown/empty priority ranks after Low."""
    return PRIORITY_ORDER.get(task.get("priority") or "", len(PRIORITY_ORDER))


# --- ranking ---------------------------------------------------------------


def attention_key(task: Task, today: date, due_soon_days: int = 0) -> tuple:
    """Sort key for ranking: overdue first, then due today, then
    due soon, then priority, then staleness (most stale first)."""
    if is_overdue(task, today):
        bucket = 0
    elif is_due_today(task, today):
        bucket = 1
    elif is_due_soon(task, today, due_soon_days):
        bucket = 2
    else:
        bucket = 3
    days = days_since_edit(task, today) or 0
    return (bucket, priority_rank(task), -days)


def _why(
    task: Task,
    today: date,
    stale_threshold_days: int | None = None,
    due_soon_days: int = 0,
) -> str:
    """Short human-readable reason a task deserves attention (template, not a model)."""
    if is_overdue(task, today):
        due = parse_due(task["due"])
        return f"overdue since {due.isoformat()}"
    if is_due_today(task, today):
        return "due today"
    if is_due_soon(task, today, due_soon_days):
        due = parse_due(task["due"])
        return f"due in {(due - today).days}d ({due.isoformat()})"
    if task.get("priority") == "High":
        return "high priority"
    if is_blocked(task):
        return "blocked"
    if stale_threshold_days is not None and is_stale(task, today, stale_threshold_days):
        return f"stale {days_since_edit(task, today)}d"
    due = parse_due(task.get("due"))
    if due:
        return f"due {due.isoformat()}"
    if is_doing(task):
        return "in progress"
    return "open"


def _slim(
    task: Task,
    today: date,
    *,
    with_why: bool = False,
    stale_threshold_days: int | None = None,
    due_soon_days: int = 0,
) -> dict[str, Any]:
    """Compact projection used in the summary lists."""
    item = {"task": task.get("task"), "url": task.get("url")}
    if task.get("due"):
        item["due"] = task["due"]
    if with_why:
        item["why"] = _why(task, today, stale_threshold_days, due_soon_days)
    return item


# --- per-domain summary ----------------------------------------------------


def build_domain_summary(
    domain: str,
    rows: list[Task],
    today: date,
    stale_threshold_days: int,
    due_soon_days: int = 3,
    domain_top_limit: int = 3,
) -> dict[str, Any]:
    """Deterministic per-domain summary object (the subagent/summary contract).

    `rows` are already filtered to this domain and exclude Done (query_tasks default).
    """
    overdue = [t for t in rows if is_overdue(t, today)]
    due_today = [t for t in rows if is_due_today(t, today)]
    due_soon = [t for t in rows if is_due_soon(t, today, due_soon_days)]
    doing = [t for t in rows if is_doing(t)]
    blocked = [t for t in rows if is_blocked(t)]
    stale = [t for t in rows if is_stale(t, today, stale_threshold_days)]

    ranked = sorted(rows, key=lambda t: attention_key(t, today, due_soon_days))
    domain_top = [
        _slim(
            t, today, with_why=True,
            stale_threshold_days=stale_threshold_days, due_soon_days=due_soon_days,
        )
        for t in ranked[:domain_top_limit]
    ]

    return {
        "domain": domain,
        "counts": {
            "open": len(rows),
            "doing": len(doing),
            "blocked": len(blocked),
            "overdue": len(overdue),
            "due_soon": len(due_soon),
            "stale": len(stale),
        },
        "due_today": [_slim(t, today) for t in due_today],
        "due_soon": [
            _slim(t, today, with_why=True, due_soon_days=due_soon_days) for t in due_soon
        ],
        "overdue": [_slim(t, today) for t in overdue],
        "doing": [{"task": t.get("task"), "url": t.get("url")} for t in doing],
        "blocked": [
            {
                "task": t.get("task"),
                "url": t.get("url"),
                "blocked_by_titles": t.get("blocked_by_titles", []),
            }
            for t in blocked
        ],
        "stale": [
            {
                "task": t.get("task"),
                "url": t.get("url"),
                "days_since_edit": days_since_edit(t, today),
            }
            for t in stale
        ],
        "domain_top": domain_top,
    }


# --- cross-domain pass -----------------------------------------------------


def _priority_item(task: Task, today: date, due_soon_days: int) -> dict[str, Any]:
    return {
        "task": task.get("task"),
        "domain": task.get("domain"),
        "url": task.get("url"),
        "due": task.get("due"),
        "why": _why(task, today, due_soon_days=due_soon_days),
    }


def segment_priorities(
    rows: list[Task], today: date, due_soon_days: int, limit: int
) -> dict[str, list[dict[str, Any]]]:
    """Partition priority items into two date-disjoint tiers so no task is listed twice:

    - do_today  : overdue OR due today; plus High-priority active items with no near
                  deadline (important but undated).
    - coming_up : due within the horizon but strictly in the future (not today).

    A due-soon item lands in coming_up, never do_today. Each tier is ranked and capped.
    """
    do_today: list[Task] = []
    coming_up: list[Task] = []
    for t in rows:
        if is_overdue(t, today) or is_due_today(t, today):
            do_today.append(t)
        elif is_due_soon(t, today, due_soon_days):
            coming_up.append(t)
        elif t.get("priority") == "High" and t.get("status") in ACTIVE_STATUSES:
            do_today.append(t)
    do_today.sort(key=lambda t: attention_key(t, today, due_soon_days))
    coming_up.sort(key=lambda t: attention_key(t, today, due_soon_days))
    return {
        "do_today": [_priority_item(t, today, due_soon_days) for t in do_today[:limit]],
        "coming_up": [_priority_item(t, today, due_soon_days) for t in coming_up[:limit]],
    }


def rank_top_priorities(
    rows: list[Task], today: date, limit: int, due_soon_days: int = 3
) -> list[dict[str, Any]]:
    """Global "Top priorities today": union of overdue, due-today, due-soon (within the
    horizon), and High-priority active (Doing/To Do) items, ranked by `attention_key`,
    capped at `limit`."""
    candidates = [
        t
        for t in rows
        if is_overdue(t, today)
        or is_due_today(t, today)
        or is_due_soon(t, today, due_soon_days)
        or (t.get("priority") == "High" and t.get("status") in ACTIVE_STATUSES)
    ]
    candidates.sort(key=lambda t: attention_key(t, today, due_soon_days))
    out = []
    for t in candidates[:limit]:
        out.append(
            {
                "task": t.get("task"),
                "domain": t.get("domain"),
                "url": t.get("url"),
                "why": _why(t, today, due_soon_days=due_soon_days),
            }
        )
    return out


def resolve_dependencies(rows: list[Task]) -> list[dict[str, Any]]:
    """Cross-domain dependency view from `Blocked by`. Flags when a blocker lives in a
    different domain (the kind of link a single subagent can't see)."""
    by_id = {t["id"]: t for t in rows}
    deps = []
    for t in rows:
        if not t.get("blocked_by"):
            continue
        blockers = []
        cross = False
        for bid, btitle in zip(t.get("blocked_by", []), t.get("blocked_by_titles", [])):
            blocker = by_id.get(bid)
            blocker_domain = blocker.get("domain") if blocker else None
            if blocker_domain and blocker_domain != t.get("domain"):
                cross = True
            blockers.append({"title": btitle, "domain": blocker_domain})
        deps.append(
            {
                "task": t.get("task"),
                "domain": t.get("domain"),
                "url": t.get("url"),
                "blocked_by": blockers,
                "cross_domain": cross,
            }
        )
    return deps

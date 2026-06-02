"""Build the briefing as Notion **blocks** — a layout of colored callout boxes
instead of a flat markdown wall.

Pure functions: given the per-domain summaries + cross-domain ranking + grouped meetings,
return a list of Notion block dicts. No I/O, so the block shapes are unit-testable.

Layout:
  • a blue "Meetings" callout at the very top (today + the next few days), when present
  • a red "Do today" callout (overdue / due today / important-undated)
  • a blue "Coming up" callout (deadlines within the horizon)
  • a yellow "At risk" callout (blocked / stale)
  • the domains as a grid of colored callout boxes (column_list rows of 3)
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .analyze import parse_due

# A fixed palette assigned to domains by position, so any user's domain names get a
# stable color + icon without hardcoding personal categories.
_PALETTE: list[tuple[str, str]] = [
    ("blue_background", "💼"),
    ("orange_background", "📣"),
    ("green_background", "🌱"),
    ("gray_background", "📌"),
    ("purple_background", "🤝"),
    ("pink_background", "🎓"),
    ("yellow_background", "⭐"),
    ("brown_background", "🗂️"),
]


def _domain_style(index: int) -> tuple[str, str]:
    return _PALETTE[index % len(_PALETTE)]


# --- low-level rich text / block helpers -----------------------------------


def _text(content: str, *, url: str | None = None, bold: bool = False) -> dict[str, Any]:
    rt: dict[str, Any] = {"type": "text", "text": {"content": content}}
    if url:
        rt["text"]["link"] = {"url": url}
    if bold:
        rt["annotations"] = {"bold": True}
    return rt


def _bullet(rich_text: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rich_text}}


def _callout(
    title_rt: list[dict[str, Any]],
    children: list[dict[str, Any]],
    *,
    emoji: str,
    color: str,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "rich_text": title_rt,
        "icon": {"type": "emoji", "emoji": emoji},
        "color": color,
    }
    if children:
        body["children"] = children
    return {"type": "callout", "callout": body}


def _link_bullet(item: dict[str, Any], suffix: str = "") -> dict[str, Any]:
    """A bullet whose text links to the task, with an optional trailing note."""
    parts = [_text(item.get("task") or "(untitled)", url=item.get("url"))]
    if suffix:
        parts.append(_text(suffix))
    return _bullet(parts)


def _columns(boxes: list[dict[str, Any]], per_row: int = 3) -> list[dict[str, Any]]:
    """Lay callout boxes into column_list rows. Notion needs >=2 columns per list and
    >=1 child per column, so a trailing single box is emitted as a plain block."""
    blocks: list[dict[str, Any]] = []
    for i in range(0, len(boxes), per_row):
        row = boxes[i : i + per_row]
        if len(row) == 1:
            blocks.append(row[0])  # can't make a 1-column list
            continue
        blocks.append(
            {
                "type": "column_list",
                "column_list": {
                    "children": [
                        {"type": "column", "column": {"children": [box]}} for box in row
                    ]
                },
            }
        )
    return blocks


# --- section builders ------------------------------------------------------


def _friendly_due(due: str | None, today: date) -> str:
    """Human-friendly due label, e.g. 'Overdue 2d', 'today', 'tomorrow', 'Sat 5/31 · 1d'."""
    d = parse_due(due)
    if not d:
        return ""
    delta = (d - today).days
    if delta < 0:
        return f"Overdue {-delta}d"
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    return f"{d.strftime('%a %-m/%-d')} · {delta}d"


def _summary_box(summary: str | None) -> dict[str, Any] | None:
    """The agent's narrative 'morning summary', written on top of the deterministic
    report. Returns None when there's no summary (e.g. no Anthropic key)."""
    if not summary or not summary.strip():
        return None
    # Render each paragraph as its own line so Notion keeps the spacing.
    children = [
        {"type": "paragraph", "paragraph": {"rich_text": [_text(para.strip())]}}
        for para in summary.strip().split("\n\n")
        if para.strip()
    ]
    return _callout([_text("Your day at a glance", bold=True)], children,
                    emoji="🧠", color="gray_background")


def _meetings_box(meeting_groups: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Calendar events for the next few days, grouped by day. Returns None when there are
    no meetings (or the calendar isn't connected) so the page isn't cluttered with an
    empty box."""
    if not meeting_groups:
        return None
    children: list[dict[str, Any]] = []
    for group in meeting_groups:
        children.append(_bullet([_text(group.get("label", ""), bold=True)]))
        for ev in group.get("events", []):
            time = ev.get("time_label", "")
            title = ev.get("title", "(no title)")
            loc = ev.get("location", "")
            line = f"{time} · {title}" if time else title
            if loc:
                line += f" — {loc}"
            children.append(_bullet([_text(line)]))
    return _callout([_text("Meetings", bold=True)], children,
                    emoji="📅", color="blue_background")


def _do_today_box(items: list[dict[str, Any]], today: date) -> dict[str, Any]:
    if items:
        children = [_link_bullet(t, f" — {t.get('domain', '?')} — {t.get('why', '')}") for t in items]
    else:
        children = [_bullet([_text("Nothing due today. ✅")])]
    return _callout([_text("Do today", bold=True)], children,
                    emoji="🔴", color="red_background")


def _coming_up_box(items: list[dict[str, Any]], today: date, due_soon_days: int) -> dict[str, Any]:
    if items:
        children = [
            _link_bullet(t, f" — {t.get('domain', '?')} — {_friendly_due(t.get('due'), today)}")
            for t in items
        ]
    else:
        children = [_bullet([_text("Nothing in the next few days.")])]
    return _callout([_text(f"Coming up (next {due_soon_days} days)", bold=True)], children,
                    emoji="📆", color="blue_background")


def _at_risk_box(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """Health problems — a different lens from the date tiers. No date items here."""
    blocked = _collect(summaries, "blocked")
    stale = _collect(summaries, "stale")
    children = [
        _line_bullet("Blocked", blocked, count=len(blocked), waiting=True),
        _line_bullet(f"Stale: {len(stale)}", stale, stale=True),
    ]
    return _callout([_text("At risk", bold=True)], children,
                    emoji="⚠️", color="yellow_background")


def _domain_box(summary: dict[str, Any], index: int) -> dict[str, Any]:
    domain = summary["domain"]
    color, emoji = _domain_style(index)
    c = summary["counts"]
    header = (
        f"{domain} · Open {c['open']} · Doing {c['doing']} · "
        f"Overdue {c['overdue']} · Due soon {c.get('due_soon', 0)} · Stale {c['stale']}"
    )
    children = [_link_bullet(t, f" — {t.get('why', '')}") for t in summary.get("domain_top", [])]
    if not children:
        children = [_bullet([_text("No open tasks.")])]
    return _callout([_text(header, bold=True)], children, emoji=emoji, color=color)


# --- public API ------------------------------------------------------------


def build_briefing_blocks(
    today: date,
    summaries: list[dict[str, Any]],
    segments: dict[str, list[dict[str, Any]]],
    meeting_groups: list[dict[str, Any]] | None,
    due_soon_days: int,
    domains_order: list[str],
    summary: str | None = None,
) -> list[dict[str, Any]]:
    by_domain = {s["domain"]: s for s in summaries}
    blocks: list[dict[str, Any]] = []
    agent_summary = _summary_box(summary)
    if agent_summary:
        blocks.append(agent_summary)
    meetings = _meetings_box(meeting_groups)
    if meetings:
        blocks.append(meetings)
    blocks.extend([
        _do_today_box(segments.get("do_today", []), today),
        _coming_up_box(segments.get("coming_up", []), today, due_soon_days),
        _at_risk_box(summaries),
        {"type": "heading_2", "heading_2": {"rich_text": [_text("By domain")]}},
    ])
    boxes = [
        _domain_box(by_domain[d], i)
        for i, d in enumerate(domains_order)
        if d in by_domain
    ]
    blocks.extend(_columns(boxes, per_row=3))
    return blocks


# --- helpers for the needs-attention bullets -------------------------------


def _collect(summaries: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    out = []
    for s in summaries:
        for item in s.get(key, []):
            out.append({**item, "domain": s["domain"]})
    return out


def _line_bullet(
    label: str,
    items: list[dict[str, Any]],
    *,
    count: int | None = None,
    waiting: bool = False,
    stale: bool = False,
) -> dict[str, Any]:
    """A bold summary line with the items inlined as plain text (callout bullets can't
    nest links cleanly across many items, so item detail stays in the domain boxes)."""
    head = f"{label}: {count}" if count is not None else label
    if not items:
        return _bullet([_text(f"{head}. ", bold=True), _text("None.")])
    notes = []
    for t in items:
        note = f"{t['task']} ({t['domain']}"
        if waiting and t.get("blocked_by_titles"):
            note += f", waiting on {', '.join(t['blocked_by_titles'])}"
        elif stale and t.get("days_since_edit") is not None:
            note += f", {t['days_since_edit']}d"
        note += ")"
        notes.append(note)
    return _bullet([_text(f"{head}. ", bold=True), _text("; ".join(notes))])

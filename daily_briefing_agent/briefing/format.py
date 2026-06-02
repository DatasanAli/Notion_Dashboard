"""Pure functions that turn analysis output into the briefing markdown.

No framework or I/O — given the per-domain summaries plus the cross-domain ranking,
it returns a single markdown string and the page title. Kept pure so the exact output
is unit-testable.
"""

from __future__ import annotations

from datetime import date
from typing import Any


def briefing_title(today: date) -> str:
    """Page title format `Day Summary YYYY-MM-DD` using the local run date."""
    return f"Day Summary {today.isoformat()}"


def _link(task: str | None, url: str | None) -> str:
    task = task or "(untitled)"
    return f"[{task}]({url})" if url else task


def build_briefing_markdown(
    today: date,
    summaries: list[dict[str, Any]],
    segments: dict[str, list[dict[str, Any]]],
    stale_threshold_days: int,
    domains_order: list[str],
    due_soon_days: int = 3,
    meeting_groups: list[dict[str, Any]] | None = None,
    summary: str | None = None,
) -> str:
    """Assemble the full briefing body. `summaries` are the per-domain dicts from
    `analyze.build_domain_summary`; `segments` is `analyze.segment_priorities` output;
    `meeting_groups` is `meetings.group_by_day` output (or None when no calendar);
    `summary` is the agent's narrative take (or None when no model)."""
    by_domain = {s["domain"]: s for s in summaries}
    lines: list[str] = [f"# {briefing_title(today)}", ""]

    # --- Agent's narrative summary, on top of the deterministic report ---
    if summary and summary.strip():
        lines.append("## Your day at a glance")
        lines.append(summary.strip())
        lines.append("")

    # --- Meetings (calendar events for the next few days), when present ---
    if meeting_groups:
        lines.append("## Meetings")
        for group in meeting_groups:
            lines.append(f"**{group.get('label', '')}**")
            for ev in group.get("events", []):
                time = ev.get("time_label", "")
                title = ev.get("title", "(no title)")
                loc = f" — {ev['location']}" if ev.get("location") else ""
                prefix = f"{time} · " if time else ""
                lines.append(f"- {prefix}{title}{loc}")
        lines.append("")

    # --- Do today (overdue / due today / important-undated) ---
    lines.append("## Do today")
    do_today = segments.get("do_today", [])
    if do_today:
        for item in do_today:
            lines.append(
                f"- {_link(item['task'], item.get('url'))} — "
                f"{item.get('domain', '?')} — {item.get('why', '')}"
            )
    else:
        lines.append("_Nothing due today._")
    lines.append("")

    # --- Coming up (strictly future, within horizon) ---
    lines.append(f"## Coming up (next {due_soon_days} days)")
    coming_up = segments.get("coming_up", [])
    if coming_up:
        for item in coming_up:
            lines.append(
                f"- {_link(item['task'], item.get('url'))} — "
                f"{item.get('domain', '?')} — {item.get('why', '')}"
            )
    else:
        lines.append("_Nothing in the next few days._")
    lines.append("")

    # --- At risk (health problems, not date items) ---
    blocked = _collect(summaries, "blocked")
    stale = _collect(summaries, "stale")
    lines.append("## At risk")
    lines.append(f"- **Blocked: {len(blocked)}.**" + _inline(
        [
            f"{_link(t['task'], t.get('url'))} ({t['domain']})"
            + (f" — waiting on {', '.join(t['blocked_by_titles'])}" if t.get("blocked_by_titles") else "")
            for t in blocked
        ]
    ))
    lines.append(
        f"- **Stale (open, untouched {stale_threshold_days}+ days): {len(stale)}.**"
        + _inline(
            [f"{_link(t['task'], t.get('url'))} ({t['domain']}, {t.get('days_since_edit')}d)" for t in stale]
        )
    )
    lines.append("")

    # --- By domain (fixed display order) ---
    lines.append("## By domain")
    for domain in domains_order:
        s = by_domain.get(domain)
        lines.append(f"### {domain}")
        if not s:
            lines.append("- _No data._")
            lines.append("")
            continue
        c = s["counts"]
        lines.append(
            f"- Open: {c['open']}  Doing: {c['doing']}  "
            f"Overdue: {c['overdue']}  Due soon: {c.get('due_soon', 0)}  Stale: {c['stale']}"
        )
        if s.get("domain_top"):
            notable = "; ".join(
                f"{_link(t['task'], t.get('url'))} ({t.get('why', '')})"
                for t in s["domain_top"]
            )
            lines.append(f"- Notable: {notable}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _collect(summaries: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """Flatten a per-domain list (overdue/blocked/stale), tagging each item with domain."""
    out = []
    for s in summaries:
        for item in s.get(key, []):
            out.append({**item, "domain": s["domain"]})
    return out


def _inline(items: list[str]) -> str:
    return " " + "; ".join(items) if items else " None."

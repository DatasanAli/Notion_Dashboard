"""Compose the full briefing from raw task rows — the cross-domain pass, kept as one pure
function so it is testable without Notion or models.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ..config import Config
from .analyze import build_domain_summary, segment_priorities
from .blocks import build_briefing_blocks
from .format import briefing_title, build_briefing_markdown


def _summaries_and_segments(rows: list[dict[str, Any]], today: date, config: Config):
    """Shared deterministic computation behind both the markdown and block composers:
    per-domain summaries + the three-tier priority segmentation."""
    summaries = [
        build_domain_summary(
            domain,
            [r for r in rows if r.get("domain") == domain],
            today,
            config.stale_threshold_days,
            config.due_soon_days,
        )
        for domain in config.domains
    ]
    segments = segment_priorities(
        rows, today, config.due_soon_days, config.top_priorities_limit
    )
    return summaries, segments


def compose_briefing(
    rows: list[dict[str, Any]],
    today: date,
    config: Config,
    meeting_groups: list[dict[str, Any]] | None = None,
    summary: str | None = None,
) -> tuple[str, str]:
    """Return `(title, markdown)` for today's briefing given all (non-Done) task rows.

    Per-domain summaries drive the "By domain" rollup; the three-tier segmentation
    drives Do today / Coming up; `meeting_groups` (from `meetings.group_by_day`) renders
    the optional Meetings section; `summary` is the agent's narrative take. This is the
    authoritative computation — the facts are correct by construction from the source data.
    """
    summaries, segments = _summaries_and_segments(rows, today, config)
    markdown = build_briefing_markdown(
        today, summaries, segments, config.stale_threshold_days, config.domains,
        config.due_soon_days, meeting_groups, summary,
    )
    return briefing_title(today), markdown


def compose_briefing_blocks(
    rows: list[dict[str, Any]],
    today: date,
    config: Config,
    meeting_groups: list[dict[str, Any]] | None = None,
    summary: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Return `(title, notion_blocks)` for the boxed callout layout. `meeting_groups`
    renders the Meetings box and `summary` the agent's narrative box, both at the top."""
    summaries, segments = _summaries_and_segments(rows, today, config)
    blocks = build_briefing_blocks(
        today, summaries, segments, meeting_groups, config.due_soon_days,
        config.domains, summary,
    )
    return briefing_title(today), blocks

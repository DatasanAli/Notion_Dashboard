"""The single write the briefing is allowed to make: publishing one page under the Daily
Briefings parent. It never touches task rows.

The published page is composed deterministically from a fresh read of the Tasks DB, so the
factual content is correct by construction; the optional agent `summary` is additive prose.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from ..briefing.compose import compose_briefing_blocks
from ..config import Config
from ..notion_client_wrapper import NotionWrapper

logger = logging.getLogger(__name__)


def fetch_meeting_groups(config: Config, today: date) -> list[dict[str, Any]]:
    """Read upcoming Google Calendar events and group them by day for the briefing.

    Best-effort and read-only: if the calendar isn't connected (no tokens) or anything
    fails, return [] so the briefing publishes without a Meetings section rather than
    erroring. Lives here (impure) so the compose/format layer stays pure + testable.
    """
    try:
        from ..briefing.meetings import group_by_day
        from ..calendar_google import fetch

        result = fetch(config.meetings_window_days, today, token_dir=config.gcal_token_dir)
        return group_by_day(result.get("events", []), today, config.meetings_window_days)
    except Exception as exc:  # noqa: BLE001 — meetings are a nice-to-have, never load-bearing
        logger.warning("Could not load calendar meetings; publishing without them: %s", exc)
        return []


def publish_briefing_impl(
    notion: NotionWrapper,
    config: Config,
    today: date,
    *,
    rows: list[dict[str, Any]] | None = None,
    meeting_groups: list[dict[str, Any]] | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    """Compose and publish today's briefing as a boxed Notion layout; honor
    BRIEFING_ON_RERUN. `rows`/`meeting_groups` may be passed in to reuse a read the caller
    already did (so the agent summary matches the published page); otherwise they're read
    here. `summary` is the agent's optional narrative. Returns {page_id, url, title, action}.
    """
    if rows is None:
        rows = notion.query_tasks()  # all domains, excludes Done
    if meeting_groups is None:
        meeting_groups = fetch_meeting_groups(config, today)
    title, blocks = compose_briefing_blocks(rows, today, config, meeting_groups, summary)

    existing = notion.find_briefing_by_title(title)
    if existing and config.briefing_on_rerun == "skip":
        return {"page_id": existing, "url": "", "title": title, "action": "skipped"}
    if existing and config.briefing_on_rerun == "replace":
        result = notion.replace_briefing_blocks(existing, blocks)
        return {**result, "title": title, "action": "replaced"}
    # "new", or no existing page: create a fresh page.
    result = notion.create_briefing_page_blocks(title, blocks)
    return {**result, "title": title, "action": "created"}

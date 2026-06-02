"""The briefing run: read tasks (read-only) + meetings, compose the deterministic report,
have the summarizing agent write a narrative take, then publish one page.

The factual content is always composed deterministically (briefing/compose.py); the agent
summary is additive prose on top. The summary is best-effort — a model failure (or a
missing API key) just publishes the deterministic report without the narrative, so the
morning briefing never fails to produce a page.

`run()` makes no assumption it was launched by cron — any caller uses it the same way.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from ..briefing.compose import compose_briefing
from ..config import Config
from ..notion_client_wrapper import NotionWrapper
from ..tools.write_briefing import fetch_meeting_groups, publish_briefing_impl
from .summary import generate_summary

logger = logging.getLogger(__name__)


def run(
    notion: NotionWrapper,
    config: Config,
    today: date | None = None,
    callbacks: list[Any] | None = None,
    with_summary: bool = True,
) -> dict[str, Any]:
    """Run the morning briefing and return {page_id, url, title, action}.

    Reads the tasks + upcoming meetings once, composes the deterministic report, and —
    when `with_summary` and an Anthropic key are available — has the agent write a
    narrative summary on top. Publishing honors BRIEFING_ON_RERUN. Not cron-specific.
    """
    today = today or date.today()
    rows = notion.query_tasks()  # all domains, excludes Done; read-only
    meeting_groups = fetch_meeting_groups(config, today)

    summary = ""
    if with_summary and config.anthropic_api_key:
        # Feed the agent the same deterministic report the reader will see.
        _, report_text = compose_briefing(rows, today, config, meeting_groups)
        try:
            summary = generate_summary(config, report_text, callbacks)
        except Exception as exc:  # noqa: BLE001 — the summary is never load-bearing
            logger.warning("Summary generation failed; publishing without it: %s", exc)
            summary = ""
    elif with_summary:
        logger.info("No ANTHROPIC_API_KEY set; publishing the deterministic briefing.")

    return publish_briefing_impl(
        notion, config, today,
        rows=rows, meeting_groups=meeting_groups, summary=summary,
    )

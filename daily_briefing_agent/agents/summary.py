"""The summarizing agent: a single LLM pass that reads the deterministically-composed
briefing and writes a short narrative 'morning summary' on top of it.

This is the one place the system uses a model. The factual content of the page is always
composed deterministically (see briefing/compose.py) — the agent only adds prose, so it
can highlight and prioritize but cannot corrupt the numbers. Best-effort: callers treat a
failure here as "publish without a summary", never as a reason to skip the briefing.
"""

from __future__ import annotations

import logging
from typing import Any

from ..config import Config

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are a sharp chief-of-staff writing a morning briefing summary for one person. "
    "You will be given their full daily task report (tasks by domain, what's due today, "
    "what's coming up, what's at risk, and today's meetings), already compiled for you.\n\n"
    "Write a concise summary in 3-6 sentences of flowing prose (no bullet lists, no "
    "headings). Lead with the single most important thing today. Call out the biggest "
    "risk (overdue, blocked, or stale work) by name. Mention any meeting they should "
    "prepare for. End with one clear suggested focus for the day. Be specific and refer "
    "to real task and meeting names from the report. Never invent anything that isn't in "
    "the report; if the day is light, say so plainly."
)


def generate_summary(
    config: Config, report_text: str, callbacks: list[Any] | None = None
) -> str:
    """Return the agent's narrative summary of `report_text` (the composed briefing
    markdown), or "" on any failure. Uses the orchestrator model (e.g. Opus)."""
    from langchain_anthropic import ChatAnthropic
    from langchain_core.messages import HumanMessage, SystemMessage

    model = ChatAnthropic(
        model=config.model_orchestrator,
        api_key=config.anthropic_api_key,
        max_tokens=700,
        timeout=60,
    )
    messages = [SystemMessage(_SYSTEM_PROMPT), HumanMessage(report_text)]
    invoke_config = {"callbacks": callbacks} if callbacks else None
    response = model.invoke(messages, config=invoke_config)
    content = response.content
    if isinstance(content, list):  # some providers return a list of content blocks
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return content.strip()

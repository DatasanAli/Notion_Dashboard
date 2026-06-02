"""CLI entry point for the daily briefing. cron/launchd just invokes this.

Usage:
    python -m daily_briefing_agent.run             # publish today's briefing (agent summary + report)
    python -m daily_briefing_agent.run --no-summary # deterministic only, no model call, free
    python -m daily_briefing_agent.run --check      # verify Notion access scope, exit
    python -m daily_briefing_agent.run --dry-run    # compose + print the report markdown, write nothing
    python -m daily_briefing_agent.run --date 2026-05-29   # override the run date
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from .config import load_config
from .notion_client_wrapper import NotionWrapper
from .observability import build_callbacks


def _parse_date(s: str | None) -> date:
    return date.fromisoformat(s) if s else date.today()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="daily-briefing", description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify Notion access and exit.")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Compose and print the deterministic report; write nothing (no model call).",
    )
    parser.add_argument(
        "--no-summary", action="store_true",
        help="Publish the deterministic report without the agent's narrative summary (no model call).",
    )
    parser.add_argument("--date", help="Run date as YYYY-MM-DD (default: today).")
    args = parser.parse_args(argv)

    config = load_config()
    notion = NotionWrapper(config)
    today = _parse_date(args.date)

    # --check: confirm the integration can see the Tasks data source.
    if args.check:
        ds = notion.check_access()
        print(f"OK: integration can read Tasks data source ({ds.get('id')}).")
        return 0

    # --dry-run: deterministic compose, no writes, no model. Verifies output safely.
    if args.dry_run:
        from .briefing.compose import compose_briefing
        from .tools.write_briefing import fetch_meeting_groups

        rows = notion.query_tasks()
        meeting_groups = fetch_meeting_groups(config, today)
        title, markdown = compose_briefing(rows, today, config, meeting_groups)
        print(f"# (dry-run) {title}\n")
        print(markdown)
        return 0

    # Default: deterministic report + the agent's narrative summary on top.
    # --no-summary skips the model call (and so needs no Anthropic key).
    from .agents.orchestrator import run as run_briefing

    if not args.no_summary and not config.anthropic_api_key:
        print(
            "Note: ANTHROPIC_API_KEY not set — publishing the deterministic briefing "
            "without the agent summary. Set the key (or pass --no-summary) to silence this.",
            file=sys.stderr,
        )

    result = run_briefing(
        notion, config, today=today,
        callbacks=build_callbacks(config),
        with_summary=not args.no_summary,
    )
    print(f"{result.get('action')}: {result.get('title')} -> {result.get('url')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# CLAUDE.md

Guidance for Claude Code (claude.ai/code) when working in this repository.

## What this is

A small, local, **read-only** agent that each morning reads **one Notion Tasks database** plus
your **Google Calendar** and writes a single "Day Summary" page back into Notion. It runs from
cron/launchd (default 07:00). Everything is plug-and-play and environment-driven — there are no
workspace-specific IDs in the code; users supply their own via `.env`.

The package is [daily_briefing_agent/](daily_briefing_agent/); the user-facing setup lives in
[README.md](README.md).

## Load-bearing constraints (do not violate)

- **Read-only against task rows.** No run ever creates, edits, or moves a task. The only write
  is creating/replacing the briefing page. The Notion wrapper exposes no task-write methods —
  keep it that way.
- **Single task source.** All task reads go through `NotionWrapper.query_tasks`, hardwired to
  `config.tasks_data_source_id`. No method takes an arbitrary database id.
- **Facts are deterministic; the agent only adds prose.** The page content (counts, rankings,
  meetings) is composed by pure functions in `briefing/`. The one LLM call
  (`agents/summary.py`) writes a narrative summary *on top* — it must never be able to change
  the numbers, and a model failure (or missing key) must still publish the deterministic page.
- **No secrets in the repo.** Secrets live in a local `.env` (gitignored). Keep `.env.example`
  in sync; never commit real tokens, OAuth client files, `.gcal_tokens/`, or run artifacts.

## Architecture

1. **`run.py`** — the CLI cron invokes. Flags: `--check`, `--dry-run`, `--no-summary`, `--date`.
2. **`agents/orchestrator.py:run`** — reads tasks + meetings once, composes the deterministic
   report, optionally calls the summary agent, then publishes. The high-level flow.
3. **`agents/summary.py:generate_summary`** — the single Anthropic call (via `langchain-anthropic`)
   that turns the composed report into a short narrative. Best-effort.
4. **`tools/write_briefing.py`** — `publish_briefing_impl` (the only write; honors
   `BRIEFING_ON_RERUN`) and `fetch_meeting_groups` (best-effort Google Calendar read).
5. **`briefing/`** — **pure**, framework-free analysis and rendering:
   `analyze.py` (overdue/stale/blocked/ranking), `compose.py`, `format.py` (markdown),
   `blocks.py` (Notion callout blocks), `meetings.py` (group calendar events by day). This is
   what the tests cover; keep analysis here, not in the agent/tool layers.
6. **`notion_client_wrapper.py`** — read tasks + write the briefing page (blocks). Read-only on
   tasks.
7. **`calendar_google.py`** — read-only Google Calendar OAuth reader + the one-time `--login`.

## Key facts

- **Domains/categories** come from `DOMAINS` in `.env` (comma-separated), matching the Notion
  `Domain` Select options. Treated as data — adding one is a config change, no code edit.
- Briefing title: `Day Summary YYYY-MM-DD` (local run date). Re-run behavior via
  `BRIEFING_ON_RERUN` ∈ {`skip`, `replace`, `new`}, default `replace`.
- Staleness signal is `last_edited_time`; stale = `Status` ∈ {To Do, Doing} and untouched ≥
  `STALE_THRESHOLD_DAYS` (default 10).
- `ANTHROPIC_API_KEY` is **optional** — only the narrative summary needs it; the briefing
  publishes without it.

## Build & run

Use the project venv (`source .venv/bin/activate`), Python 3.11+.

- Install: `pip install -e ".[dev]"`
- Tests: `pytest` (no network/model calls — the correctness gate)
- Verify Notion scope: `python -m daily_briefing_agent.run --check`
- Compose + print, write nothing: `python -m daily_briefing_agent.run --dry-run`
- Free deterministic publish: `python -m daily_briefing_agent.run --no-summary`
- Full run (with summary if a key is set): `python -m daily_briefing_agent.run`
- Schedule: `scheduling/crontab.example` (cron) or `scheduling/com.dailybriefing.agent.plist`
  (launchd, survives sleep).

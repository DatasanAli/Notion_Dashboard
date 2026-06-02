# Daily Briefing Agent

A small, local, **read-only** agent that every morning reads **one Notion task database** and
your **Google Calendar**, and writes a single tidy "Day Summary" page back into Notion — your
meetings up top, what's due today, what's coming up, what's at risk, and a per-category
breakdown. Optionally an LLM agent reads that report and writes a short "your day at a glance"
summary on top. It runs itself at 07:00 every morning via cron/launchd.

It never creates, edits, or moves a task. The only thing it writes is the one briefing page.

```
07:00 cron / launchd ─► read Tasks DB + Google Calendar ─► compose report (pure Python)
                                                                  │
                                            (optional) agent writes a narrative summary on top
                                                                  │
                                                  ▼
                                   one "Day Summary YYYY-MM-DD" page in Notion
```

---

## 🤖 Setting this up with a coding agent (Claude Code, Codex, …)

This README is written so an agent can drive most of the setup. **Two things only a human can
do** (they happen in a browser, not a terminal) — the agent should pause and ask the human to
do them, then continue:

1. **Create the Notion integration and share the two Notion objects with it** (Step 1).
2. **Approve the Google OAuth browser prompt** (Step 3, optional).

**Agent: before you start, collect these from the human** and keep them handy:
- their **Notion integration token** (`ntn_…`)
- the **URL of their Tasks database** (to extract its id)
- the **URL of the page** where briefings should be written
- the comma-separated **category names** from their Tasks DB's `Domain` select
- *(optional)* an **Anthropic API key** for the narrative summary
- *(optional)* a **Google OAuth client JSON** path for calendar

Everything else — venv, install, writing `.env`, resolving ids, verifying, scheduling — the
agent can do from the terminal. Each step below ends with a **✔ Verify** command whose success
output is shown, so the agent can confirm before moving on.

---

## Prerequisites

- **Python 3.11+**.
- **All your tasks in a single Notion database**, with a **`Domain`** *Select* property tagging
  each task with its category (e.g. `Work`, `Personal`, `Finance`). The agent groups the
  briefing by these categories. The database should have these properties (**names matter,
  case-sensitive**):

  | Property | Type | Required |
  |---|---|---|
  | `Task` | Title | ✅ |
  | `Status` | Select (`To Do`, `Doing`, `Blocked`, `Done`) | ✅ |
  | `Domain` | Select (your categories) | ✅ |
  | `Priority` | Select (`High`/`Medium`/`Low`) | recommended |
  | `Due` | Date | recommended |
  | `Next action` | Text | optional |
  | `Link` | URL | optional |
  | `Notes` | Text | optional |
  | `Blocked by` / `Blocks` | Relation (to the same DB) | optional |

- *(Optional)* a **Google account** for meetings at the top of the briefing.
- *(Optional)* an **Anthropic API key** for the agent's narrative summary. Without it you still
  get the full deterministic briefing for free.

---

## Install

```bash
git clone <your-fork-url> daily-briefing-agent && cd daily-briefing-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

**✔ Verify:** `python -m daily_briefing_agent.run --help` prints the usage without error.

---

## Step 1 — Connect Notion (required)

**Human, in the browser:**
1. Create an **internal integration** at <https://www.notion.so/my-integrations> and copy its
   token (`ntn_…`).
2. **Share exactly two things — and nothing else — with that integration** (open each in Notion
   → `•••` menu → *Connections* → add your integration):
   - your **Tasks database**
   - a **page where briefings will be written** (create an empty page, e.g. "Daily Briefings").

   Sharing nothing else is the real guarantee the agent can only ever see your tasks.

**Agent, in the terminal** — fill in `.env`. Put the token in first:
```bash
# .env
NOTION_TOKEN=ntn_xxx
```

Now resolve the two ids. From each Notion URL, the **32-hex string** is the object id
(e.g. `notion.so/Tasks-1234abcd5678ef901234abcd5678ef90` → `1234abcd5678ef901234abcd5678ef90`).

- `DAILY_BRIEFINGS_PARENT_PAGE_ID` = the 32-hex id from the briefings **page** URL.
- `TASKS_DATA_SOURCE_ID` = resolved from the Tasks **database** id with this one-liner (it
  prints the data source id(s) the integration can see):

  ```bash
  python -c "import os; from dotenv import load_dotenv; from notion_client import Client; \
  load_dotenv(); db_id='PASTE_TASKS_DATABASE_ID_HERE'; \
  [print(ds['id'], '→', ds.get('name','')) for ds in \
   Client(auth=os.environ['NOTION_TOKEN']).databases.retrieve(database_id=db_id)['data_sources']]"
  ```

Write the resolved values and your categories into `.env`:
```bash
TASKS_DATA_SOURCE_ID=<id printed above>
DAILY_BRIEFINGS_PARENT_PAGE_ID=<page id from URL>
DOMAINS=Work,Personal,Health,Finance,Learning,Errands   # match your Domain select options exactly
```

**✔ Verify:**
```bash
python -m daily_briefing_agent.run --check
# Success prints: OK: integration can read Tasks data source (<id>).
python -m daily_briefing_agent.run --dry-run   # prints the full briefing markdown; writes nothing
```
If `--check` errors, the integration isn't shared with the Tasks DB, or the id is wrong — see
[Troubleshooting](#troubleshooting).

---

## Step 2 — First real run

```bash
python -m daily_briefing_agent.run --no-summary   # publish the page (no model call, free)
```
**✔ Verify:** it prints `created: Day Summary YYYY-MM-DD -> https://notion.so/…`, and that page
now exists under your Daily Briefings page in Notion. Re-runs the same day follow
`BRIEFING_ON_RERUN` (`replace` by default).

---

## Step 3 — Connect Google Calendar (optional — meetings at the top)

**Human, in the browser:**
1. In the [Google Cloud Console](https://console.cloud.google.com/): create a project, enable
   the **Google Calendar API**, and create an **OAuth client ID** of type **Desktop app**;
   download the client JSON.
   - Personal Gmail → OAuth consent screen **External / Testing**, add your own address as a
     **test user**.
   - Workspace you administer → **Internal** consent screen (no token expiry).

**Agent + human together** (the command opens a browser the human approves):
```bash
python -m daily_briefing_agent.calendar_google --login --client /path/to/client.json
```
Repeat per account. Tokens are saved per-account in `.gcal_tokens/` (gitignored).

**✔ Verify:** `python -m daily_briefing_agent.calendar_google` prints upcoming events. If you
skip this whole step, the briefing simply omits the Meetings section.

---

## Step 4 — Connect Anthropic (optional — the agent's summary)

Add `ANTHROPIC_API_KEY=sk-ant-…` to `.env`. On each run the agent reads the composed report and
writes a short narrative summary on top (model from `MODEL_ORCHESTRATOR`, default
`claude-opus-4-8`). Leave the key blank, or pass `--no-summary`, for a free run with no model
calls — the rest of the briefing is identical.

**✔ Verify:** `python -m daily_briefing_agent.run` prints `created/replaced: …` and the
published page starts with a "Your day at a glance" callout.

---

## Step 5 — Schedule it for 07:00 every morning

### macOS (launchd — survives sleep, recommended)
```bash
cp scheduling/com.dailybriefing.agent.plist ~/Library/LaunchAgents/
```
Then edit the copied file and replace the placeholders:
- `/ABSOLUTE/PATH/TO/daily-briefing-agent` → your checkout path (the agent knows this: `pwd`)
- `/Users/YOU/Library/Logs/dailybriefing.log` → e.g. `/Users/<you>/Library/Logs/dailybriefing.log`

```bash
launchctl load -w ~/Library/LaunchAgents/com.dailybriefing.agent.plist
launchctl list | grep dailybriefing       # ✔ Verify: prints the job
launchctl kickstart -k gui/$(id -u)/com.dailybriefing.agent   # run once now to test
```

> ⚠️ Keep the log path **out of** `Desktop`/`Documents`/`Downloads` (TCC-protected — launchd
> can't write there and the job aborts before running). `~/Library/Logs/` is safe.

### Linux / always-on macOS (cron)
See [scheduling/crontab.example](scheduling/crontab.example) (runs at 07:00, edit the paths).
The machine must be awake at that time — cron does not catch up after sleep.

---

## Command reference

```bash
python -m daily_briefing_agent.run             # publish today's briefing (agent summary if a key is set)
python -m daily_briefing_agent.run --no-summary # deterministic only, no model call, free
python -m daily_briefing_agent.run --dry-run   # print the report, write nothing
python -m daily_briefing_agent.run --check     # verify Notion access and exit
python -m daily_briefing_agent.run --date 2026-05-29   # override the run date
python -m daily_briefing_agent.calendar_google         # show what the calendar tokens can see
pytest                                         # run the test suite (no network/model calls)
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Missing required config: …` | A required key is blank in `.env`. Fill `NOTION_TOKEN`, `TASKS_DATA_SOURCE_ID`, `DAILY_BRIEFINGS_PARENT_PAGE_ID`. |
| `--check` raises an API error | The integration isn't shared with the Tasks DB, or `TASKS_DATA_SOURCE_ID` is wrong. Re-share (Step 1) and re-run the resolver one-liner. |
| Briefing page has empty domain sections | `DOMAINS` doesn't match your Notion `Domain` select option names exactly (case-sensitive). |
| No Meetings section | Google not connected, or tokens expired — re-run the `--login` command (Step 3). |
| No "Your day at a glance" summary | `ANTHROPIC_API_KEY` not set, or you passed `--no-summary`. |
| launchd job exits with code 78 | Log path is in a TCC-protected folder — move it to `~/Library/Logs/`. |

## How it stays safe

- **Read-only on your tasks.** No code path creates, edits, or moves a task row. The only write
  is the briefing page.
- **One source.** All task reads go through a wrapper hardwired to your single Tasks data
  source — it cannot query another board.
- **Facts are deterministic.** The numbers on the page are computed by pure functions from your
  data; the optional LLM only adds prose, so it can't corrupt the figures.

## Configuration

Everything is environment-driven — see [.env.example](.env.example) for the full list
(thresholds, meeting window, models, optional Langfuse tracing via `pip install -e ".[tracing]"`).

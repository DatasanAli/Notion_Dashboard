"""Unit tests for briefing formatting + composition (pure, no Notion/models)."""

from datetime import date

from daily_briefing_agent.briefing import format as fmt
from daily_briefing_agent.briefing.compose import compose_briefing
from daily_briefing_agent.config import Config

TODAY = date(2026, 5, 29)

# A minimal Config built directly (avoids needing env vars in tests).
CFG = Config(
    anthropic_api_key="x",
    notion_token="x",
    tasks_database_id="db",
    tasks_data_source_id="ds",
    daily_briefings_parent_page_id="pp",
    model_orchestrator="claude-opus-4-8",
    stale_threshold_days=10,
    due_soon_days=3,
    top_priorities_limit=7,
    briefing_on_rerun="replace",
    langfuse_public_key=None,
    langfuse_secret_key=None,
    langfuse_host=None,
    domains=["Work", "Personal", "Health", "Finance", "Learning", "Errands"],
)


def make_task(**o):
    base = {
        "id": "i", "url": "https://notion.so/i", "task": "T", "status": "To Do",
        "priority": None, "domain": "Legal", "due": None, "next_action": "",
        "link": None, "notes": "", "blocked_by": [], "blocked_by_titles": [],
        "blocks": [], "blocks_titles": [], "last_edited": "2026-05-29T09:00:00.000Z",
    }
    base.update(o)
    return base


def test_title_format():
    assert fmt.briefing_title(TODAY) == "Day Summary 2026-05-29"


def test_compose_has_all_sections_and_domain_order():
    rows = [
        make_task(id="1", domain="Legal", due="2026-05-20", priority="High", task="Overdue legal"),
        make_task(id="2", domain="Marketing", due="2026-05-29", task="Due mktg"),
    ]
    title, md = compose_briefing(rows, TODAY, CFG)
    assert title == "Day Summary 2026-05-29"
    assert md.startswith("# Day Summary 2026-05-29")
    assert "## Do today" in md
    assert "## Coming up (next 3 days)" in md
    assert "## At risk" in md
    assert "## By domain" in md
    # Overdue + due-today land in Do today as bullets with domain + reason + link.
    do_today = md.split("## Coming up")[0]
    assert "- [Overdue legal](https://notion.so/i) — Legal — overdue since 2026-05-20" in do_today
    assert "Due mktg" in do_today
    # By-domain order matches CFG.domains (Work first, Errands last).
    order = [md.index(f"### {d}") for d in CFG.domains]
    assert order == sorted(order)


def test_compose_empty_is_safe():
    title, md = compose_briefing([], TODAY, CFG)
    assert "_Nothing due today._" in md
    assert "Blocked: 0." in md
    # All configured domains still render with zero counts.
    for d in CFG.domains:
        assert f"### {d}" in md
        assert "Open: 0" in md


def test_summary_renders_at_top_when_present():
    summary = "Focus on the overdue legal filing first; the rest of the day is light."
    _, md = compose_briefing([make_task()], TODAY, CFG, summary=summary)
    assert "## Your day at a glance" in md
    assert summary in md
    # Summary precedes the task sections.
    assert md.index("Your day at a glance") < md.index("## Do today")


def test_due_soon_in_coming_up_not_do_today():
    rows = [make_task(id="1", domain="Marketing", task="Ship landing page", due="2026-05-31")]
    _, md = compose_briefing(rows, TODAY, CFG)
    do_today = md.split("## Coming up")[0]
    coming_up = md.split("## Coming up")[1].split("## At risk")[0]
    assert "Ship landing page" not in do_today          # not lumped into today
    assert "Ship landing page" in coming_up              # surfaces under Coming up
    assert "due in 2d (2026-05-31)" in coming_up


def test_meetings_render_at_top_when_present():
    groups = [{"date": "2026-05-29", "label": "Today",
               "events": [{"title": "Standup", "time_label": "9:00 am", "location": "Zoom"}]}]
    _, md = compose_briefing([make_task()], TODAY, CFG, meeting_groups=groups)
    assert "## Meetings" in md
    assert "9:00 am · Standup — Zoom" in md


def test_blocked_shows_blocker_titles():
    rows = [
        make_task(id="b", domain="Work", task="Blocked one", status="Blocked",
                  blocked_by=["x"], blocked_by_titles=["Upstream task"]),
    ]
    _, md = compose_briefing(rows, TODAY, CFG)
    assert "waiting on Upstream task" in md

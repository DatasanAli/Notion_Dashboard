"""Unit tests for the Notion block layout (pure; no Notion calls). Validates the shapes
Notion requires (column_list >=2 columns, each column >=1 child, callouts have an emoji)
and the three-tier segmentation (Do today / Coming up / At risk)."""

from datetime import date

from daily_briefing_agent.briefing.blocks import build_briefing_blocks, _friendly_due
from daily_briefing_agent.briefing.compose import _summaries_and_segments
from tests.test_format import CFG, make_task

TODAY = date(2026, 5, 29)


def _build(rows, meeting_groups=None, summary=None):
    summaries, segments = _summaries_and_segments(rows, TODAY, CFG)
    return build_briefing_blocks(
        TODAY, summaries, segments, meeting_groups, CFG.due_soon_days, CFG.domains, summary
    )


def _bullet_text(box):
    return " ".join(
        rt["text"]["content"]
        for child in box["callout"].get("children", [])
        for rt in child.get("bulleted_list_item", {}).get("rich_text", [])
    )


def test_layout_has_three_tiers_and_domain_grid():
    blocks = _build([make_task(id="1", domain="Legal", due="2026-05-20", task="Overdue")])
    types = [b["type"] for b in blocks]
    # Do today, Coming up, At risk, heading, then 2 column_list rows.
    assert types[:4] == ["callout", "callout", "callout", "heading_2"]
    assert types.count("column_list") == 2
    for b in blocks:
        if b["type"] == "callout":
            assert b["callout"]["icon"]["emoji"]


def test_summary_and_meetings_boxes_lead_when_present():
    groups = [{"date": "2026-05-29", "label": "Today",
               "events": [{"title": "Standup", "time_label": "9:00 am", "location": ""}]}]
    blocks = _build([make_task()], meeting_groups=groups, summary="Light day ahead.")
    # Summary first, then Meetings, then the Do today tier.
    assert blocks[0]["callout"]["rich_text"][0]["text"]["content"] == "Your day at a glance"
    assert blocks[1]["callout"]["rich_text"][0]["text"]["content"] == "Meetings"
    assert blocks[2]["callout"]["rich_text"][0]["text"]["content"] == "Do today"


def test_summary_and_meetings_omitted_when_absent():
    blocks = _build([make_task()])
    titles = [b["callout"]["rich_text"][0]["text"]["content"]
              for b in blocks if b["type"] == "callout"]
    assert "Your day at a glance" not in titles
    assert "Meetings" not in titles
    assert titles[0] == "Do today"


def test_overdue_in_do_today_due_soon_in_coming_up():
    rows = [
        make_task(id="o", domain="Legal", due="2026-05-20", task="Overdue thing"),
        make_task(id="s", domain="Marketing", due="2026-05-31", task="Soon thing"),
    ]
    blocks = _build(rows)
    do_today, coming_up = _bullet_text(blocks[0]), _bullet_text(blocks[1])
    assert "Overdue thing" in do_today and "Overdue thing" not in coming_up
    assert "Soon thing" in coming_up and "Soon thing" not in do_today


def test_column_lists_are_valid():
    for b in _build([]):
        if b["type"] == "column_list":
            cols = b["column_list"]["children"]
            assert len(cols) >= 2
            for col in cols:
                assert col["type"] == "column"
                assert len(col["column"]["children"]) >= 1


def test_at_risk_shows_blocked_and_stale():
    rows = [
        make_task(id="b", domain="Work", task="Blocked one", status="Blocked",
                  blocked_by=["x"], blocked_by_titles=["Upstream"]),
        make_task(id="s", domain="Work", task="Stale one", status="To Do",
                  last_edited="2026-05-01T09:00:00.000Z"),
    ]
    at_risk = _bullet_text(_build(rows)[2])
    assert "Blocked: 1" in at_risk and "waiting on Upstream" in at_risk
    assert "Stale: 1" in at_risk


def test_friendly_due_labels():
    assert _friendly_due("2026-05-27", TODAY) == "Overdue 2d"
    assert _friendly_due("2026-05-29", TODAY) == "today"
    assert _friendly_due("2026-05-30", TODAY) == "tomorrow"
    label = _friendly_due("2026-05-31", TODAY)
    assert "5/31" in label and label.endswith("· 2d")

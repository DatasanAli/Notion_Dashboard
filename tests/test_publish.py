"""Tests for the publish path (compose + BRIEFING_ON_RERUN), using a fake Notion
wrapper so no network/model is involved. Verifies zero task writes and rerun behavior.
"""

from dataclasses import replace
from datetime import date

from daily_briefing_agent.tools.write_briefing import publish_briefing_impl
from tests.test_format import CFG, make_task

TODAY = date(2026, 5, 29)


class FakeNotion:
    """Stands in for NotionWrapper: serves canned rows, records writes. It has NO
    method that edits a task — mirroring the real read-only guarantee."""

    def __init__(self, rows, existing_title=None):
        self._rows = rows
        self._existing_title = existing_title
        self.created = []
        self.replaced = []

    def query_tasks(self, domain=None, include_done=False):
        rows = self._rows if domain is None else [r for r in self._rows if r["domain"] == domain]
        return [r for r in rows if include_done or r["status"] != "Done"]

    def find_briefing_by_title(self, title):
        return "existing-id" if title == self._existing_title else None

    def create_briefing_page_blocks(self, title, blocks):
        self.created.append((title, blocks))
        return {"page_id": "new-id", "url": "https://notion.so/new"}

    def replace_briefing_blocks(self, page_id, blocks):
        self.replaced.append((page_id, blocks))
        return {"page_id": page_id, "url": "https://notion.so/existing"}


ROWS = [make_task(id="1", domain="Legal", due="2026-05-20", task="Overdue legal")]


def test_publish_creates_when_absent():
    notion = FakeNotion(ROWS)
    result = publish_briefing_impl(notion, CFG, TODAY, meeting_groups=[])
    assert result["action"] == "created"
    assert result["page_id"] == "new-id"
    assert len(notion.created) == 1
    assert notion.created[0][0] == "Day Summary 2026-05-29"   # title arg
    assert isinstance(notion.created[0][1], list)             # block layout


def test_publish_renders_agent_summary_on_top():
    # The agent summary, when supplied, becomes the first callout on the page.
    notion = FakeNotion(ROWS)
    result = publish_briefing_impl(notion, CFG, TODAY, meeting_groups=[], summary="Focus on the legal filing.")
    assert result["action"] == "created"
    blocks = notion.created[0][1]
    first = blocks[0]
    assert first["type"] == "callout"
    assert first["callout"]["rich_text"][0]["text"]["content"] == "Your day at a glance"


def test_publish_replace_on_rerun():
    notion = FakeNotion(ROWS, existing_title="Day Summary 2026-05-29")
    result = publish_briefing_impl(notion, replace(CFG, briefing_on_rerun="replace"), TODAY, meeting_groups=[])
    assert result["action"] == "replaced"
    assert notion.replaced and not notion.created


def test_publish_skip_on_rerun():
    notion = FakeNotion(ROWS, existing_title="Day Summary 2026-05-29")
    result = publish_briefing_impl(notion, replace(CFG, briefing_on_rerun="skip"), TODAY, meeting_groups=[])
    assert result["action"] == "skipped"
    assert not notion.created and not notion.replaced  # nothing written


def test_publish_new_on_rerun_creates_again():
    notion = FakeNotion(ROWS, existing_title="Day Summary 2026-05-29")
    result = publish_briefing_impl(notion, replace(CFG, briefing_on_rerun="new"), TODAY, meeting_groups=[])
    assert result["action"] == "created"
    assert len(notion.created) == 1

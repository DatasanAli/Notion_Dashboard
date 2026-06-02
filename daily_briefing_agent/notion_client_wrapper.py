"""Thin wrapper around notion-client, scoped to the single Tasks data source.

Scope enforcement lives here: every read goes through `query_tasks`, which is hardwired to
`config.tasks_data_source_id`. No method accepts an arbitrary database/data-source id, so
application code physically cannot read another board. (The real guarantee is the integration
token only being shared with the Tasks DB + the Daily Briefings page.)

Uses the Notion API 2025-09-03 data_sources endpoints; notion-client 3.x defaults to that
version, so a database with one data source is queried via its data_source_id.
"""

from __future__ import annotations

from typing import Any

from notion_client import Client

from .config import Config, DONE_STATUS

# Property names exactly as they appear in the Tasks schema.
P_TASK = "Task"
P_STATUS = "Status"
P_PRIORITY = "Priority"
P_DOMAIN = "Domain"
P_DUE = "Due"
P_NEXT_ACTION = "Next action"
P_LINK = "Link"
P_NOTES = "Notes"
P_BLOCKED_BY = "Blocked by"
P_BLOCKS = "Blocks"
P_LAST_EDITED = "Last edited"


class NotionWrapper:
    def __init__(self, config: Config) -> None:
        self._cfg = config
        self._client = Client(auth=config.notion_token)
        # Cache of page-id -> task title, to resolve relations without re-fetching.
        self._title_cache: dict[str, str] = {}

    # --- connectivity / scope check ----------------------------------------

    def check_access(self) -> dict[str, Any]:
        """Confirm the token can see the Tasks data source. Used by `run.py --check`.
        Raises notion APIResponseError if not shared."""
        return self._client.data_sources.retrieve(
            data_source_id=self._cfg.tasks_data_source_id
        )

    # --- reads (Tasks data source only) ------------------------------------

    def query_tasks(
        self, domain: str | None = None, include_done: bool = False
    ) -> list[dict[str, Any]]:
        """Return normalized Task dicts from the Tasks data source ONLY.

        Always queries `config.tasks_data_source_id`. Filters by Domain when given,
        and excludes Done unless `include_done`. Handles pagination.
        """
        filters: list[dict[str, Any]] = []
        if domain is not None:
            filters.append({"property": P_DOMAIN, "select": {"equals": domain}})
        if not include_done:
            filters.append(
                {"property": P_STATUS, "select": {"does_not_equal": DONE_STATUS}}
            )

        query_kwargs: dict[str, Any] = {}
        if len(filters) == 1:
            query_kwargs["filter"] = filters[0]
        elif len(filters) > 1:
            query_kwargs["filter"] = {"and": filters}

        raw_pages = self._paginate(
            self._client.data_sources.query,
            data_source_id=self._cfg.tasks_data_source_id,
            **query_kwargs,
        )
        # Pre-populate the title cache from this batch so relation resolution is cheap.
        for page in raw_pages:
            self._title_cache[page["id"]] = _extract_title(page)
        return [self._normalize(page) for page in raw_pages]

    # --- writes (Daily Briefings page only) --------------------------------

    def list_child_pages(self) -> list[dict[str, Any]]:
        """List child_page blocks directly under the Daily Briefings parent page."""
        blocks = self._paginate(
            self._client.blocks.children.list,
            block_id=self._cfg.daily_briefings_parent_page_id,
        )
        return [b for b in blocks if b.get("type") == "child_page"]

    def find_briefing_by_title(self, title: str) -> str | None:
        """Return the page id of an existing child page with this exact title, if any."""
        for block in self.list_child_pages():
            if block["child_page"].get("title") == title:
                return block["id"]
        return None

    def create_briefing_page_blocks(
        self, title: str, blocks: list[dict[str, Any]]
    ) -> dict[str, str]:
        """Create a child page under Daily Briefings with a Notion block layout (the
        boxed callout briefing)."""
        page = self._client.pages.create(
            parent={"type": "page_id", "page_id": self._cfg.daily_briefings_parent_page_id},
            properties={"title": {"title": [{"text": {"content": title}}]}},
            children=blocks,
        )
        return {"page_id": page["id"], "url": page.get("url", "")}

    def replace_briefing_blocks(
        self, page_id: str, blocks: list[dict[str, Any]]
    ) -> dict[str, str]:
        """Replace an existing briefing page's content with new blocks: delete the
        current top-level children, then append the new layout."""
        for block in self._paginate(
            self._client.blocks.children.list, block_id=page_id
        ):
            self._client.blocks.delete(block_id=block["id"])
        self._client.blocks.children.append(block_id=page_id, children=blocks)
        page = self._client.pages.retrieve(page_id=page_id)
        return {"page_id": page_id, "url": page.get("url", "")}

    # --- relation title resolution -----------------------------------------

    def resolve_titles(self, page_ids: list[str]) -> dict[str, str]:
        """Map related page ids -> task titles, fetching only ids not already cached."""
        for pid in page_ids:
            if pid not in self._title_cache:
                try:
                    page = self._client.pages.retrieve(page_id=pid)
                    self._title_cache[pid] = _extract_title(page)
                except Exception:
                    # A related row we can't read (shouldn't happen within Tasks DB);
                    # degrade gracefully rather than failing the whole run.
                    self._title_cache[pid] = "(unknown)"
        return {pid: self._title_cache[pid] for pid in page_ids}

    # --- internals ----------------------------------------------------------

    @staticmethod
    def _paginate(method: Any, **kwargs: Any) -> list[dict[str, Any]]:
        """Drive a Notion list endpoint through all pages of results."""
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            resp = method(**kwargs, **({"start_cursor": cursor} if cursor else {}))
            results.extend(resp.get("results", []))
            if not resp.get("has_more"):
                break
            cursor = resp.get("next_cursor")
        return results

    def _normalize(self, page: dict[str, Any]) -> dict[str, Any]:
        """Map a raw Notion page to the normalized Task contract."""
        props = page.get("properties", {})
        blocked_by = _relation_ids(props.get(P_BLOCKED_BY))
        blocks = _relation_ids(props.get(P_BLOCKS))
        # Resolve related titles cheaply (cached); lets the briefing describe
        # dependencies without extra fetches.
        titles = self.resolve_titles(blocked_by + blocks)
        return {
            "id": page["id"],
            "url": page.get("url", ""),
            "task": _extract_title(page),
            "status": _select(props.get(P_STATUS)),
            "priority": _select(props.get(P_PRIORITY)),
            "domain": _select(props.get(P_DOMAIN)),
            "due": _date_start(props.get(P_DUE)),
            "next_action": _rich_text(props.get(P_NEXT_ACTION)),
            "link": _url(props.get(P_LINK)),
            "notes": _rich_text(props.get(P_NOTES)),
            "blocked_by": blocked_by,
            "blocked_by_titles": [titles.get(i, "(unknown)") for i in blocked_by],
            "blocks": blocks,
            "blocks_titles": [titles.get(i, "(unknown)") for i in blocks],
            "last_edited": page.get("last_edited_time"),
        }


# --- property extractors (module-level, pure) ------------------------------


def _extract_title(page: dict[str, Any]) -> str:
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return _plain(prop.get("title", []))
    return ""


def _select(prop: dict[str, Any] | None) -> str | None:
    if not prop:
        return None
    sel = prop.get("select")
    return sel.get("name") if sel else None


def _date_start(prop: dict[str, Any] | None) -> str | None:
    if not prop:
        return None
    date = prop.get("date")
    return date.get("start") if date else None


def _rich_text(prop: dict[str, Any] | None) -> str:
    return _plain(prop.get("rich_text", [])) if prop else ""


def _url(prop: dict[str, Any] | None) -> str | None:
    return (prop or {}).get("url")


def _relation_ids(prop: dict[str, Any] | None) -> list[str]:
    if not prop:
        return []
    return [r["id"] for r in prop.get("relation", [])]


def _plain(rich: list[dict[str, Any]]) -> str:
    return "".join(part.get("plain_text", "") for part in rich).strip()

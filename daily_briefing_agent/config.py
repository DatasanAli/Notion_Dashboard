"""Central config: all IDs, thresholds, domains, and model names, loaded from the
environment.

Nothing here is personal or hardcoded to one workspace — every Notion id comes from the
environment (see `.env.example`), so the project is plug-and-play for anyone who has a
Notion Tasks database. The single Tasks data source is still the only thing the code ever
queries for tasks (scope-enforcement layer 1); layer 2, the real guarantee, is the Notion
integration token only being shared with your Tasks DB + Daily Briefings page.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env once at import. Safe to call repeatedly; never overrides real env vars.
load_dotenv()

# Repo root (this file lives in daily_briefing_agent/) — anchor file-based defaults here so
# they don't depend on the process CWD.
_REPO_ROOT = Path(__file__).resolve().parent.parent

# Default domains. These are generic placeholders — set DOMAINS in .env to the exact
# option names of your Notion "Domain" select so each task routes to the right section.
# Adding/removing a domain is a one-line .env change; the briefing adapts automatically.
DEFAULT_DOMAINS: list[str] = [
    "Work",
    "Personal",
    "Health",
    "Finance",
    "Learning",
    "Errands",
]

# Status values that count as "open" (not Done) and "active".
DONE_STATUS = "Done"
ACTIVE_STATUSES = {"To Do", "Doing"}  # statuses eligible for staleness checks
PRIORITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}  # lower sorts first


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


def _get_domains() -> list[str]:
    """Read DOMAINS as a comma-separated list, falling back to the generic defaults."""
    raw = os.getenv("DOMAINS", "")
    parsed = [d.strip() for d in raw.split(",") if d.strip()]
    return parsed or list(DEFAULT_DOMAINS)


@dataclass(frozen=True)
class Config:
    # Secrets. anthropic_api_key is only needed for the optional multi-agent path
    # (`run --agentic`); the default deterministic briefing needs only the Notion token.
    anthropic_api_key: str
    notion_token: str

    # Notion IDs (all from the environment — no defaults baked into the code)
    tasks_database_id: str
    tasks_data_source_id: str
    daily_briefings_parent_page_id: str

    # Model used by the summarizing agent (bare Anthropic id, e.g. "claude-opus-4-8").
    model_orchestrator: str

    # Analysis thresholds
    stale_threshold_days: int
    due_soon_days: int  # a deadline this many days out (or sooner) counts as a priority
    top_priorities_limit: int
    briefing_on_rerun: str  # "skip" | "replace" | "new"

    # Optional Langfuse tracing
    langfuse_public_key: str | None
    langfuse_secret_key: str | None
    langfuse_host: str | None

    domains: list[str] = field(default_factory=_get_domains)

    # "Upcoming meetings": how many days ahead to read from Google Calendar.
    meetings_window_days: int = 3

    # Google Calendar (read-only OAuth). Tokens (one self-contained file per account)
    # live in gcal_token_dir; google_oauth_client_file is only used by the --login flow.
    # Leave unconfigured to run the briefing without meetings.
    google_oauth_client_file: str = ""
    gcal_token_dir: str = ""

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


def load_config() -> Config:
    """Build a Config from the environment, validating required values."""
    cfg = Config(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        notion_token=os.getenv("NOTION_TOKEN", ""),
        tasks_database_id=os.getenv("TASKS_DATABASE_ID", ""),
        tasks_data_source_id=os.getenv("TASKS_DATA_SOURCE_ID", ""),
        daily_briefings_parent_page_id=os.getenv("DAILY_BRIEFINGS_PARENT_PAGE_ID", ""),
        model_orchestrator=os.getenv("MODEL_ORCHESTRATOR", "claude-opus-4-8"),
        stale_threshold_days=_get_int("STALE_THRESHOLD_DAYS", 10),
        due_soon_days=_get_int("DUE_SOON_DAYS", 3),
        top_priorities_limit=_get_int("TOP_PRIORITIES_LIMIT", 7),
        briefing_on_rerun=os.getenv("BRIEFING_ON_RERUN", "replace").strip().lower(),
        langfuse_public_key=os.getenv("LANGFUSE_PUBLIC_KEY") or None,
        langfuse_secret_key=os.getenv("LANGFUSE_SECRET_KEY") or None,
        langfuse_host=os.getenv("LANGFUSE_HOST") or None,
        domains=_get_domains(),
        meetings_window_days=_get_int("MEETINGS_WINDOW_DAYS", 3),
        google_oauth_client_file=os.getenv(
            "GOOGLE_OAUTH_CLIENT_FILE", str(_REPO_ROOT / "google_credentials.json")
        ),
        gcal_token_dir=os.getenv("GCAL_TOKEN_DIR", str(_REPO_ROOT / ".gcal_tokens")),
    )
    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    # ANTHROPIC_API_KEY is intentionally NOT required here — the default briefing is
    # deterministic and makes no model calls. `run --agentic` checks for it separately.
    missing = [
        name
        for name, val in {
            "NOTION_TOKEN": cfg.notion_token,
            "TASKS_DATA_SOURCE_ID": cfg.tasks_data_source_id,
            "DAILY_BRIEFINGS_PARENT_PAGE_ID": cfg.daily_briefings_parent_page_id,
        }.items()
        if not val
    ]
    if missing:
        raise RuntimeError(
            f"Missing required config: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )
    if cfg.briefing_on_rerun not in {"skip", "replace", "new"}:
        raise RuntimeError(
            f"BRIEFING_ON_RERUN must be skip|replace|new, got {cfg.briefing_on_rerun!r}"
        )

"""Optional Langfuse tracing. Present from the start, enabled only when Langfuse keys are
configured. Returns LangChain callbacks attached at invoke time.
"""

from __future__ import annotations

from typing import Any

from .config import Config


def build_callbacks(config: Config) -> list[Any]:
    """Return a list of LangChain callbacks for tracing, or [] if Langfuse is disabled."""
    if not config.langfuse_enabled:
        return []
    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler
    except ImportError:
        return []

    # Configure the Langfuse singleton from our config; CallbackHandler uses it.
    Langfuse(
        public_key=config.langfuse_public_key,
        secret_key=config.langfuse_secret_key,
        host=config.langfuse_host or None,
    )
    return [CallbackHandler()]

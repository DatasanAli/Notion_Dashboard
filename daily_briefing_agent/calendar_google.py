"""Google Calendar provider for the briefing's "Upcoming meetings".

Reads upcoming events from one or more Google accounts via the Calendar API (read-only
OAuth). Each account is a self-contained token file in the token dir — tokens carry their
own client_id/secret + refresh_token, so the reader needs only the tokens (not the original
client file), which is what lets a no-expiry Internal app and an External/Testing app
coexist as two token files.

Run `python -m daily_briefing_agent.calendar_google --login --client <client.json>` once per
account to authorize it; run with no args to probe what the stored tokens can see.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

try:  # requests is a base dependency. Keep the import soft so a minimal environment can
    import requests  # still import this module — fetch() then degrades to "unavailable".
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

CAL_API = "https://www.googleapis.com/calendar/v3"


def _authed_get(creds, url, params=None):
    """GET a Calendar REST endpoint with the account's bearer token; raise on HTTP error.

    Replaces the discovery client — transport only, same JSON shape back."""
    r = requests.get(url, headers={"Authorization": f"Bearer {creds.token}"},
                     params=params, timeout=30)
    r.raise_for_status()
    return r.json()

# Auto-generated, non-meeting calendars that would only clutter a meetings view.
_EXCLUDED = {"Holidays in United States", "US Holidays", "Birthdays", "Siri Suggestions"}

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_TOKEN_DIR = _REPO_ROOT / ".gcal_tokens"
_DEFAULT_CLIENT_FILE = _REPO_ROOT / "google_credentials.json"


def _to_local_iso(rfc3339: str) -> str:
    """RFC3339 (with offset or 'Z') -> naive local ISO, matching the grouping's expectation
    that an event's day is its local calendar day."""
    if not rfc3339:
        return ""
    try:
        dt = datetime.fromisoformat(rfc3339)  # py3.11+ parses offsets and 'Z'
    except ValueError:
        return ""
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat()


def _parse_google_event(item: dict[str, Any], calendar_name: str) -> dict[str, Any] | None:
    """Google events.list item -> our event dict. All-day events use start.date (no time);
    timed events use start.dateTime. Pure (no network) so it is unit-tested directly."""
    start, end = item.get("start", {}), item.get("end", {})
    if start.get("date"):  # all-day
        all_day = True
        start_iso = f"{start['date']}T00:00:00"
        end_iso = f"{end.get('date')}T00:00:00" if end.get("date") else ""
    else:
        all_day = False
        start_iso = _to_local_iso(start.get("dateTime", ""))
        end_iso = _to_local_iso(end.get("dateTime", ""))
    if not start_iso:
        return None
    return {
        "title": item.get("summary") or "(no title)",
        "start": start_iso,
        "end": end_iso,
        "all_day": all_day,
        "calendar": calendar_name,
        "location": item.get("location") or "",
    }


def fetch(days: int, today: date | None = None, *, token_dir: str | Path | None = None) -> dict[str, Any]:
    """Read events in [today, today+days) across every authorized account. Returns
    {events, status} with status ok|unauthenticated|error|unavailable. Best-effort: a single
    failing/expired account is skipped, not fatal."""
    if requests is None:
        return {"events": [], "status": "unavailable"}
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError:
        return {"events": [], "status": "unavailable"}

    token_dir = Path(token_dir or _DEFAULT_TOKEN_DIR)
    tokens = sorted(token_dir.glob("*.json")) if token_dir.exists() else []
    if not tokens:
        return {"events": [], "status": "unauthenticated"}

    today = today or date.today()
    start = datetime(today.year, today.month, today.day)
    end = start + timedelta(days=days)
    time_min = start.astimezone().isoformat()  # RFC3339 in local tz
    time_max = end.astimezone().isoformat()

    events: list[dict[str, Any]] = []
    any_ok = False
    for tok in tokens:
        try:
            creds = Credentials.from_authorized_user_file(str(tok), SCOPES)
            if not creds.valid:
                if creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    tok.write_text(creds.to_json())  # persist the refreshed access token
                else:
                    logger.warning("Google token %s invalid and not refreshable; skipping.", tok.name)
                    continue
            for cal in _authed_get(creds, f"{CAL_API}/users/me/calendarList").get("items", []):
                name = cal.get("summaryOverride") or cal.get("summary", "")
                if name in _EXCLUDED or cal.get("selected") is False:
                    continue
                # Calendar ids can contain #/@ (e.g. en.usa#holiday@group.v.calendar.google.com)
                # and must be path-encoded; the discovery client did this for us.
                cal_id = quote(cal["id"], safe="")
                resp = _authed_get(
                    creds, f"{CAL_API}/calendars/{cal_id}/events",
                    params={
                        "timeMin": time_min, "timeMax": time_max,
                        # Query booleans must be lowercase strings — Python True serializes to
                        # "True", which Google rejects.
                        "singleEvents": "true", "orderBy": "startTime", "maxResults": 50,
                    },
                )
                for item in resp.get("items", []):
                    if item.get("status") == "cancelled":
                        continue
                    ev = _parse_google_event(item, name)
                    if ev:
                        events.append(ev)
            any_ok = True
        except Exception as exc:  # noqa: BLE001 — one bad account must not sink the rest
            logger.warning("Google account %s failed: %s", tok.name, exc)

    return {"events": events, "status": "ok" if any_ok else "error"}


def login(client_file: str | Path, token_dir: str | Path) -> str:
    """Run the installed-app OAuth flow for one account (opens a browser) and save its token
    keyed by the account email. Returns the email."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    token_dir = Path(token_dir)
    token_dir.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
    creds = flow.run_local_server(port=0)
    # The primary calendar's id is the account's email.
    email = _authed_get(creds, f"{CAL_API}/users/me/calendarList/primary").get("id", "account")
    out = token_dir / f"{email}.json"
    out.write_text(creds.to_json())
    return email


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Google Calendar auth/probe")
    ap.add_argument("--login", action="store_true", help="Authorize one account (opens a browser).")
    ap.add_argument("--client", default=str(_DEFAULT_CLIENT_FILE),
                    help="OAuth client secrets JSON (Desktop app).")
    args = ap.parse_args()
    if args.login:
        who = login(args.client, _DEFAULT_TOKEN_DIR)
        print(f"Authorized {who} -> {_DEFAULT_TOKEN_DIR / (who + '.json')}")
    else:
        print(json.dumps(fetch(7), indent=2, default=str)[:3000])

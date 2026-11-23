from __future__ import annotations

from fastapi import Header, HTTPException

from app.core.config import settings
from app.database.session import get_db  # noqa: F401  (re-export)


def inspector_allowed(x_inspector_token: str | None = Header(default=None)) -> bool:
    """Ground-truth inspection gate. If INSPECTOR_TOKEN is unset (local dev) inspection is open."""
    if settings.inspector_token is None:
        return True
    return x_inspector_token == settings.inspector_token


def require_inspector(x_inspector_token: str | None = Header(default=None)) -> None:
    if not inspector_allowed(x_inspector_token):
        raise HTTPException(status_code=403, detail="ground-truth inspection requires a valid X-Inspector-Token header")

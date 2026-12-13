"""Boundary between the private engine map and the account catalog."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from engine.app.browser_pool import BrowserEngine, read_pool


def _configured() -> dict[str, BrowserEngine]:
    path = os.getenv("SYMON_BROWSER_POOL")
    if not path:
        return {}
    try:
        return read_pool(Path(path))
    except (ValueError, OSError, RecursionError):
        logging.getLogger(__name__).error("Invalid browser pool, hosted apps disabled.")
        return {}


def remote_apps() -> list[dict[str, str]]:
    return [engine.card() for engine in _configured().values()]


def launch_remote(app_id: str, user: dict[str, Any]) -> dict[str, str]:
    """Called only after the session and the exact app grant are checked."""
    app = _configured().get(app_id)
    if not app or not user.get("session_id"):
        raise HTTPException(404, "Application unavailable.")
    return {"url": app.mount}

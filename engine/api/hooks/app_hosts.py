"""Boundary between the private engine map and the account catalog."""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from engine.app.browser_pool import BrowserEngine, read_pool


@lru_cache(maxsize=4)
def _snapshot(path: Path, signature: tuple[int, ...]) -> dict[str, BrowserEngine]:
    # Cache only the deployment metadata. Always reevaluate the session and its grants.
    return read_pool(path)


def _configured() -> dict[str, BrowserEngine]:
    path = os.getenv("SYMON_BROWSER_POOL")
    if not path:
        return {}
    try:
        source = Path(path)
        stat = source.stat()
        return _snapshot(source, (stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size))
    except (ValueError, OSError, RecursionError):
        logging.getLogger(__name__).error("Invalid browser pool, hosted apps disabled.")
        return {}


def is_hosted(app_id: str) -> bool:
    return app_id in _configured()


def remote_apps() -> list[dict[str, str]]:
    return [engine.card() for engine in _configured().values()]


def launch_remote(app_id: str, user: dict[str, Any]) -> dict[str, str]:
    """Called only after the session and the exact app grant are checked."""
    app = _configured().get(app_id)
    if not app or not user.get("session_id"):
        raise HTTPException(404, "Application unavailable.")
    return {"url": app.mount}

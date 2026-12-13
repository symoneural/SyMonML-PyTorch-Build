"""SyMoNeuRaL Live — his OBS stream, watchable while it runs and after it ends.

    from engine.app import live
    app.include_router(live.router, prefix="/api/live")
    await live.bridge.start()      # in the lifespan, not in a route

Carries #96 (R-166, R-170). Two halves that are deliberately not coupled:

    hls.py    the video. Reads a directory. No credentials, no network, no obs import.
    obs.py    the readings. Holds the obs-websocket password and talks to loopback only.

`hls.py` does not import `obs.py` and must not start to. That import graph is the guarantee
that a wrong password or a stopped OBS takes the telemetry line off the page and leaves the
video playing -- a comment saying so would be an intention, and this is a fact.

## The one-line answer to "do I need to open a router port"

No. Port 28001 is never proxied and never reachable from outside. This process is the
obs-websocket *client*: it holds the password, talks to OBS over loopback, and publishes a
handful of readings. `obs.py`'s docstring has the argument in full.

## Where the video comes from

OBS's **Recording** output, set to Custom Output (FFmpeg) with container `hls`, writing into
`backend/output/live/`. The Stream output is untouched, so his YouTube streaming keeps
working. `README.md` has the exact settings and the reason for each one.
"""
from __future__ import annotations

import os

from . import hls          # noqa: F401  -- the video path; imported so a syntax error in it
from . import obs          # fails the boot loudly rather than at the first request
from .obs import Bridge

LABEL = "SyMoNeuRaL Live"
SPEC = "OBS Recording · HLS on disk · no media server"


def enabled() -> bool:
    """The surface switch, defaulting ON. `SYMONEURAL_LIVE_ENABLED=0` turns it off."""
    return os.environ.get("SYMONEURAL_LIVE_ENABLED", "1").strip() not in ("0", "false", "no")


def public_scene() -> bool:
    return os.environ.get("SYMONEURAL_LIVE_PUBLIC_SCENE", "").strip() in ("1", "true", "yes")


def status() -> dict:
    """The rack unit, read from disk."""
    if not enabled():
        return {
            "id": "live",
            "label": LABEL,
            "slot": "1U",
            "state": "offline",
            "bus": "net",
            "href": "/livestack/live",
            "spec": SPEC,
            "detail": "switched off by SYMONEURAL_LIVE_ENABLED — unset it to switch back on",
        }

    sessions = hls.scan()
    current = next((s for s in sessions if s.state == "live" and s.servable), None)
    watchable = sum(1 for s in sessions if s.state in ("finished", "abandoned") and s.servable)
    unservable = sum(1 for s in sessions if not s.servable)

    if current is not None:
        state_ = "busy"
        detail = f"live now · {current.seconds:.0f} s in {current.segments} segments · {watchable} recorded"
    elif sessions:
        state_ = "ready"
        gb = sum(s.bytes for s in sessions) / 1_000_000_000
        detail = f"{watchable} recording{'' if watchable == 1 else 's'} · {gb:.2f} GB on disk"
    else:
        state_ = "ready"
        detail = f"nothing recorded yet — point OBS's Recording output at {hls.OUTPUT_DIR}"

    if unservable:
        detail = f"{unservable} unservable name · " + detail

    return {
        "id": "live",
        "label": LABEL,
        "slot": "1U",
        "state": state_,
        "bus": "net",
        "href": "/livestack/live",
        "spec": SPEC,
        "detail": detail,
    }


# Constructed cleanly at import; opens no socket until start() is awaited.
bridge = Bridge()

__all__ = ["Bridge", "LABEL", "SPEC", "bridge", "enabled", "hls", "obs", "public_scene", "status"]

"""Compatibility re-export of canonical shared transport state (`shared.ipc.transport_state`)."""
from __future__ import annotations

import sys
from pathlib import Path

_STACK_ROOT = str(Path(__file__).resolve().parents[3])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from shared.ipc.transport_state import (  # noqa: E402
    DEFAULT_UDS_PATH,
    STATE_PATH,
    VALID_MODES,
    get_local_transport,
    get_uds_socket_path,
    set_local_transport,
    transport_status,
)

__all__ = [
    "DEFAULT_UDS_PATH",
    "STATE_PATH",
    "VALID_MODES",
    "get_local_transport",
    "get_uds_socket_path",
    "set_local_transport",
    "transport_status",
]

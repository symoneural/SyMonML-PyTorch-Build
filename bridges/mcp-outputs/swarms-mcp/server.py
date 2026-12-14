#!/usr/bin/env python3
"""Antigravity IDE stdio MCP server exposing `run_swarms_agent` and `get_swarms_run`.

Silent JSON-RPC 2.0 over stdin/stdout (zero banners on stdout; diagnostics go to
stderr). Delegates all execution and persistence strictly to SymonStack's
authenticated `/api/swarms/runs` HTTP endpoints via `client.py`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_MCP_DIR = str(Path(__file__).resolve().parent)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)

from client import SwarmsApiClient, SwarmsApiClientError

SERVER_INFO = {
    "name": "symon-swarms-mcp",
    "version": "1.0.0",
}
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "run_swarms_agent",
        "description": (
            "Start a Swarms AI agent run through the authenticated SymonStack API. "
            "Model selection is enforced server-side via OPENAI_MODEL."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "task": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 16000,
                    "description": "The prompt or task for the Swarms agent to execute.",
                },
                "agent_name": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 120,
                    "default": "symon-swarms-agent",
                    "description": "Display/identifier name for the Swarms agent.",
                },
                "system_prompt": {
                    "type": "string",
                    "maxLength": 8000,
                    "default": "",
                    "description": "Optional system instructions for the agent.",
                },
                "agent_description": {
                    "type": "string",
                    "maxLength": 500,
                    "default": "",
                    "description": "Optional short description of the agent role.",
                },
                "wait": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "When false (default), returns immediately with a queued run ID; "
                        "when true, waits for completion before returning."
                    ),
                },
            },
            "required": ["task"],
        },
    },
    {
        "name": "get_swarms_run",
        "description": (
            "Retrieve the status, result, and timestamps of a Swarms agent run by ID "
            "from the authenticated SymonStack API."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "run_id": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "description": "UUID of the Swarms run returned by run_swarms_agent.",
                },
            },
            "required": ["run_id"],
        },
    },
]

_ALLOWED_RUN_ARGS = frozenset({"task", "agent_name", "system_prompt", "agent_description", "wait"})
_ALLOWED_GET_ARGS = frozenset({"run_id"})


def _negotiate_protocol_version(params: dict[str, Any]) -> str:
    requested = str(params.get("protocolVersion") or "").strip()
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return DEFAULT_PROTOCOL_VERSION


def call_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    api_client: SwarmsApiClient | None = None,
) -> dict[str, Any]:
    """Validate MCP tool arguments and forward the call to SymonStack's API."""
    client = api_client or SwarmsApiClient()
    args = arguments if isinstance(arguments, dict) else {}

    if name == "run_swarms_agent":
        extra = sorted(set(args.keys()) - _ALLOWED_RUN_ARGS)
        if extra:
            raise ValueError(f"Unsupported argument(s) for run_swarms_agent: {', '.join(extra)}")
        raw_task = args.get("task")
        if not isinstance(raw_task, str) or not raw_task.strip():
            raise ValueError("Missing required non-empty string argument: task")

        raw_agent_name = args.get("agent_name", "symon-swarms-agent")
        if not isinstance(raw_agent_name, str) or not raw_agent_name.strip():
            raise ValueError("agent_name must be a non-empty string.")

        raw_system_prompt = args.get("system_prompt", "")
        if not isinstance(raw_system_prompt, str):
            raise ValueError("system_prompt must be a string.")

        raw_agent_desc = args.get("agent_description", "")
        if not isinstance(raw_agent_desc, str):
            raise ValueError("agent_description must be a string.")

        raw_wait = args.get("wait", False)
        if not isinstance(raw_wait, bool):
            raise ValueError("wait must be a boolean.")

        return client.start_run(
            task=raw_task.strip(),
            agent_name=raw_agent_name.strip(),
            system_prompt=raw_system_prompt.strip(),
            agent_description=raw_agent_desc.strip(),
            wait=raw_wait,
        )

    if name == "get_swarms_run":
        extra = sorted(set(args.keys()) - _ALLOWED_GET_ARGS)
        if extra:
            raise ValueError(f"Unsupported argument(s) for get_swarms_run: {', '.join(extra)}")
        raw_run_id = args.get("run_id")
        if not isinstance(raw_run_id, str) or not raw_run_id.strip():
            raise ValueError("Missing required non-empty string argument: run_id")
        return client.get_run(raw_run_id.strip())

    raise KeyError(f"Unknown MCP tool: {name}")


def handle_jsonrpc(
    req: dict[str, Any],
    *,
    api_client: SwarmsApiClient | None = None,
) -> dict[str, Any] | None:
    """Handle a single JSON-RPC 2.0 MCP message (returns None for notifications)."""
    if not isinstance(req, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON object."},
        }

    msg_id = req.get("id")
    method = str(req.get("method") or "")
    raw_params = req.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

    if msg_id is None and method.startswith("notifications/"):
        return None

    try:
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": _negotiate_protocol_version(params),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOL_DEFINITIONS}
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments")
            if tool_args is not None and not isinstance(tool_args, dict):
                raise ValueError("Tool arguments must be a JSON object.")
            payload = call_tool(tool_name, tool_args, api_client=api_client)
            result = {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                "structuredContent": payload,
                "isError": False,
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except (ValueError, KeyError, SwarmsApiClientError) as exc:
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Tool error: {exc}"}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32000, "message": str(exc)},
        }
    except Exception:  # noqa: BLE001 — JSON-RPC boundary must never crash or leak tracebacks
        sys.stderr.write("[symon-swarms-mcp] Unexpected error handling JSON-RPC request\n")
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": "Tool error: unexpected internal failure."}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32603, "message": "Internal error"},
        }


def main() -> None:
    api_client = SwarmsApiClient()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc(req, api_client=api_client)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

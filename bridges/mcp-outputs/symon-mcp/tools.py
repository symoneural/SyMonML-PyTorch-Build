"""
bridges/mcp-outputs/symon-mcp/tools.py — MCP Output Tool Registry & JSON-RPC 2.0 Dispatcher.
Shared ONLY inside bridges/mcp-outputs/symon-mcp/ by both stdio_server.py and http_server.py.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

_MCP_DIR = str(Path(__file__).resolve().parent)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)

from hooks import api_hook, cpp_hook, minio_hook

SERVER_INFO = {
    "name": "symon-mcp",
    "version": "1.0.0",
}
PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "generate",
        "description": "Generate text from a single prompt using the active local SyMoNeuRaL model.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Prompt text to complete."},
                "max_tokens": {"type": "integer", "default": 160},
                "temperature": {"type": "number", "default": 0.7},
                "top_p": {"type": "number", "default": 0.9},
                "backend": {"type": "string", "enum": ["pytorch", "cpp"], "default": "pytorch"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "chat",
        "description": "Run a multi-turn chat completion against the local SyMoNeuRaL API (:9100).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "messages": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "role": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["role", "content"],
                    },
                },
                "max_tokens": {"type": "integer", "default": 160},
                "temperature": {"type": "number", "default": 0.7},
                "backend": {"type": "string", "enum": ["pytorch", "cpp"], "default": "pytorch"},
            },
            "required": ["messages"],
        },
    },
    {
        "name": "teach_correction",
        "description": "Store a verified (prompt, desired_response) correction in persistent memory and optionally run a live weight micro-update.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "desired_response": {"type": "string"},
                "model_reply": {"type": "string", "default": ""},
                "tags": {"type": "string", "default": ""},
                "apply_update": {"type": "boolean", "default": False},
            },
            "required": ["prompt", "desired_response"],
        },
    },
    {
        "name": "search_memory",
        "description": "Search persistent human-taught interactions stored by the local teaching engine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "list_minio_artifacts",
        "description": "List all model checkpoints and dataset shards stored in self-hosted MinIO S3.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sync_minio_artifact",
        "description": "Run a READ-ONLY MinIO sync action (verify or list) for all *.pt/*.bin/*.gguf artifacts. Checkpoint writes (push/pull) are NOT exposed over MCP; use `bash training/sync_artifacts.sh push|pull` directly, from an authenticated operator shell.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["verify", "list"],
                    "default": "verify",
                }
            },
        },
    },
    {
        "name": "gpu_telemetry",
        "description": "Return private sysadmin RTX 5070 Ti GPU/VRAM telemetry, capacity advisories, C++ runtime status, and live port map.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_models",
        "description": "List active SyMoNeuRaL models led by Symon 27B (Qwen3.8-27B Apache-2.0 fine-tune) with runtime & hardware specs.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "readiness_summary",
        "description": "Inspect Symon 27B commercial commissioning gates, QLoRA benchmark status, and release verification.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "check_python_ast",
        "description": "Validate Python syntax deterministically via AST parsing (read-only code workbench tool).",
        "inputSchema": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "Python source snippet to validate."}},
            "required": ["code"],
        },
    },
    {
        "name": "validate_json",
        "description": "Validate strict JSON formatting and return key counts cleanly.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "JSON string to validate."}},
            "required": ["text"],
        },
    },
    {
        "name": "generate_sigil",
        "description": "Render a clean SyMoNeuRaL vector SVG Sigil mark with crisp monochrome/emerald geometry.",
        "inputSchema": {
            "type": "object",
            "properties": {"title": {"type": "string", "default": "Symon 27B"}},
        },
    },
]


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}
    if name == "generate":
        prompt = str(args.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("Missing required argument: prompt")
        return api_hook.chat_completions(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=int(args.get("max_tokens", 160)),
            temperature=float(args.get("temperature", 0.7)),
            top_p=float(args.get("top_p", 0.9)),
            backend=str(args.get("backend", "pytorch")),
        )
    if name == "chat":
        messages = args.get("messages") or []
        if not isinstance(messages, list) or not messages:
            raise ValueError("Missing required non-empty list: messages")
        return api_hook.chat_completions(
            messages=messages,
            max_tokens=int(args.get("max_tokens", 160)),
            temperature=float(args.get("temperature", 0.7)),
            backend=str(args.get("backend", "pytorch")),
        )
    if name == "teach_correction":
        return api_hook.teach_correction(
            prompt=str(args["prompt"]),
            desired_response=str(args["desired_response"]),
            model_reply=str(args.get("model_reply", "")),
            tags=str(args.get("tags", "")),
            apply_update=bool(args.get("apply_update", False)),
        )
    if name == "search_memory":
        return api_hook.search_memory(
            query=str(args.get("query", "")),
            limit=int(args.get("limit", 20)),
        )
    if name == "list_minio_artifacts":
        return minio_hook.list_minio_artifacts()
    if name == "sync_minio_artifact":
        # Keep checkpoint writes OUT of the MCP surface. Even if a future
        # input-schema regression lets "push" or "pull" through, this branch
        # refuses them before the sync_artifacts.sh subprocess is spawned.
        action = str(args.get("action", "verify"))
        if action not in ("verify", "list"):
            return {
                "ok": False,
                "error": f"sync_minio_artifact: action {action!r} is not exposed over MCP; only verify|list.",
                "note": "Checkpoint writes (push/pull) must be run from an authenticated operator shell.",
            }
        return minio_hook.sync_minio_artifact(action=action)
    if name == "gpu_telemetry":
        try:
            data = api_hook.admin_telemetry()
        except Exception as exc:
            data = {"api_error": str(exc), "cpp": cpp_hook.cpp_health(), "minio": minio_hook.list_minio_artifacts()}
        return data
    if name == "list_models":
        reg = Path(_MCP_DIR).resolve().parents[2] / "training" / "registry.json"
        if reg.is_file():
            raw = json.loads(reg.read_text(encoding="utf-8"))
            return {"ok": True, "models": raw.get("models", [])}
        return {"ok": False, "error": "registry.json not found"}
    if name == "readiness_summary":
        rpt = Path(_MCP_DIR).resolve().parents[2] / "training" / "symon-27b" / "commissioning_report.json"
        if rpt.is_file():
            return {"ok": True, "commissioning": json.loads(rpt.read_text(encoding="utf-8"))}
        return {"ok": True, "commissioning": {"status": "in_progress", "model": "symon-27b"}}
    if name == "check_python_ast":
        import ast as _ast

        src = str(args.get("code") or "")
        _ast.parse(src)
        return {"ok": True, "valid": True, "lines": len(src.splitlines())}
    if name == "validate_json":
        parsed = json.loads(str(args.get("text") or ""))
        return {"ok": True, "valid": True, "type": type(parsed).__name__}
    if name == "generate_sigil":
        title = str(args.get("title") or "Symon 27B").strip()[:36] or "Symon 27B"
        safe_title = html.escape(title, quote=True)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240" role="img" aria-label="{safe_title} Sigil">\n'
            '  <rect width="240" height="240" rx="28" fill="#0b0d12"/>\n'
            '  <circle cx="120" cy="120" r="88" fill="none" stroke="#30d158" stroke-width="2" stroke-opacity="0.45"/>\n'
            '  <polygon points="120,38 191,79 191,161 120,202 49,161 49,79" fill="none" stroke="#f5f5f7" stroke-width="2.5"/>\n'
            '  <circle cx="120" cy="120" r="46" fill="none" stroke="#64d2ff" stroke-width="1.75" stroke-dasharray="6 4"/>\n'
            '  <path d="M96 102 L120 88 L144 102 L120 120 L96 138 L120 152 L144 138" fill="none" stroke="#30d158" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>\n'
            f'  <text x="120" y="224" text-anchor="middle" fill="#a1a1aa" font-family="monospace" font-size="11">{safe_title.upper()}</text>\n'
            '</svg>'
        )
        return {"ok": True, "title": title, "svg": svg}
    raise KeyError(f"Unknown MCP tool: {name}")


def handle_jsonrpc(req: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    if not isinstance(req, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON object."},
        }
    msg_id = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}

    # Notifications have no id and expect no reply
    if msg_id is None and method.startswith("notifications/"):
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOL_DEFINITIONS}
        elif method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            payload = call_tool(tool_name, tool_args)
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
    except Exception as exc:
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

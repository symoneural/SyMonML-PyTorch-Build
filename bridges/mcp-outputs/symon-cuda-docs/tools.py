"""Pure MCP JSON-RPC 2.0 tool definitions and dispatcher for symon-cuda-docs."""

from __future__ import annotations

import json
from typing import Any, Callable

from config import (
    DEFAULT_DOC_RETURN_CHARS,
    DEFAULT_REF_READ_LINES,
    DEFAULT_REF_SEARCH_HITS,
    DEFAULT_SEARCH_RESULTS,
    ServerConfig,
    load_config,
)
from indexer import get_cuda_doc, list_cuda_manuals, search_cuda_docs
from refs import list_nvidia_refs, read_nvidia_ref_file, search_nvidia_refs

SERVER_INFO = {"name": "symon-cuda-docs", "version": "1.0.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_cuda_manuals",
        "description": (
            "List all locally indexed official NVIDIA CUDA 13.5 manuals (Blackwell tuning guide, "
            "PTX ISA 9.5, CUDA Programming Guide, Runtime/Driver APIs, cuBLAS, etc.) with page and section counts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {
                    "type": "string",
                    "description": "Optional substring filter over manual slug or title (e.g. 'blackwell', 'ptx', 'runtime').",
                }
            },
        },
    },
    {
        "name": "search_cuda_docs",
        "description": (
            "Fast local SQLite FTS5 BM25 search across all official NVIDIA CUDA 13.5 & PTX ISA 9.5 "
            "documentation sections. Supports exact C++/PTX symbols such as 'ld.global.nc', 'ue8m0x2', "
            "'cudaStreamAttributeAccessPolicyWindow', or '__launch_bounds__'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query or exact CUDA/PTX symbol."},
                "manual": {
                    "type": "string",
                    "description": "Optional exact manual slug to restrict search (from list_cuda_manuals).",
                },
                "limit": {
                    "type": "integer",
                    "default": DEFAULT_SEARCH_RESULTS,
                    "minimum": 1,
                    "maximum": 25,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_cuda_doc",
        "description": (
            "Retrieve the full cleaned text of a CUDA 13.5 documentation section by chunk_id "
            "(returned by search_cuda_docs), optionally including adjacent sections on the same page."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "chunk_id": {"type": "string", "description": "Exact chunk_id returned by search_cuda_docs."},
                "context": {
                    "type": "integer",
                    "default": 0,
                    "minimum": 0,
                    "maximum": 2,
                    "description": "Adjacent sections before and after target chunk (0..2).",
                },
                "max_chars": {
                    "type": "integer",
                    "default": DEFAULT_DOC_RETURN_CHARS,
                    "minimum": 500,
                    "maximum": 16000,
                },
            },
            "required": ["chunk_id"],
        },
    },
    {
        "name": "list_nvidia_refs",
        "description": (
            "List pinned upstream NVIDIA reference source trees (cutlass, cccl, cuda-samples, "
            "TransformerEngine, bitsandbytes, dynamo) with exact commit SHAs and declared licenses."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_nvidia_refs",
        "description": (
            "Bounded read-only source search inside an allowlisted pinned NVIDIA reference tree "
            "(e.g. search CUTLASS or TransformerEngine for Blackwell sm_120 MXFP8/CuTe kernels)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "component": {
                    "type": "string",
                    "description": "Pinned component name from list_nvidia_refs (e.g. 'cutlass', 'cccl', 'cuda-samples').",
                },
                "query": {"type": "string", "description": "Case-insensitive literal substring to search for."},
                "path_prefix": {
                    "type": "string",
                    "description": "Optional relative subdirectory inside the component (e.g. 'include/cute').",
                },
                "file_ext": {
                    "type": "string",
                    "description": "Optional file extension filter (e.g. '.hpp', '.cuh', '.cu').",
                },
                "limit": {
                    "type": "integer",
                    "default": DEFAULT_REF_SEARCH_HITS,
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": ["component", "query"],
        },
    },
    {
        "name": "read_nvidia_ref_file",
        "description": (
            "Read a bounded line range (max 250 lines) from a file inside an allowlisted pinned "
            "NVIDIA reference tree with strict path containment."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "component": {"type": "string", "description": "Pinned component name from list_nvidia_refs."},
                "relative_path": {"type": "string", "description": "Relative file path inside the component tree."},
                "start_line": {"type": "integer", "default": 1, "minimum": 1},
                "end_line": {"type": "integer", "default": DEFAULT_REF_READ_LINES, "minimum": 1},
            },
            "required": ["component", "relative_path"],
        },
    },
]


def _dispatch_tool(cfg: ServerConfig, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ValueError("arguments must be a JSON object.")

    handlers: dict[str, Callable[[], dict[str, Any]]] = {
        "list_cuda_manuals": lambda: list_cuda_manuals(
            cfg, filter_text=str(args.get("filter") or "")
        ),
        "search_cuda_docs": lambda: search_cuda_docs(
            cfg,
            query=str(args.get("query") or ""),
            manual=str(args.get("manual") or ""),
            limit=int(args.get("limit", DEFAULT_SEARCH_RESULTS)),
        ),
        "get_cuda_doc": lambda: get_cuda_doc(
            cfg,
            chunk_id=str(args.get("chunk_id") or ""),
            context=int(args.get("context", 0)),
            max_chars=int(args.get("max_chars", DEFAULT_DOC_RETURN_CHARS)),
        ),
        "list_nvidia_refs": lambda: list_nvidia_refs(cfg),
        "search_nvidia_refs": lambda: search_nvidia_refs(
            cfg,
            component=str(args.get("component") or ""),
            query=str(args.get("query") or ""),
            path_prefix=str(args.get("path_prefix") or ""),
            file_ext=str(args.get("file_ext") or ""),
            limit=int(args.get("limit", DEFAULT_REF_SEARCH_HITS)),
        ),
        "read_nvidia_ref_file": lambda: read_nvidia_ref_file(
            cfg,
            component=str(args.get("component") or ""),
            relative_path=str(args.get("relative_path") or ""),
            start_line=int(args.get("start_line", 1)),
            end_line=int(args.get("end_line", DEFAULT_REF_READ_LINES)),
        ),
    }

    if name not in handlers:
        raise LookupError(f"Unknown tool: {name}")
    return handlers[name]()


def handle_jsonrpc(req: dict[str, Any], cfg: ServerConfig | None = None) -> dict[str, Any] | None:
    """Process one MCP JSON-RPC 2.0 request object and return a response dict (or None for notifications)."""
    if not isinstance(req, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON object."},
        }

    method = str(req.get("method") or "")
    rid = req.get("id")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}

    if rid is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or PROTOCOL_VERSION)
        negotiated = client_ver if client_ver in ("2024-11-05", "2025-03-26") else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOL_DEFINITIONS}}

    if method == "tools/call":
        name = str(params.get("name") or "").strip()
        args = params.get("arguments")
        if args is None:
            args = {}
        active_cfg = cfg or load_config()
        try:
            payload = _dispatch_tool(active_cfg, name, args)
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except LookupError as exc:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32601, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": f"Tool execution error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }

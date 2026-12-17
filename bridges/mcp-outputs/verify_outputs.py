#!/usr/bin/env python3
"""Verify bridges/mcp-outputs server manifest and underlying symon-mcp registry."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SYMON_MCP_DIR = ROOT / "symon-mcp"
CUDA_DOCS_MCP_DIR = ROOT / "symon-cuda-docs"


def _load_module(name: str, module_path: Path):
    spec = importlib.util.spec_from_file_location(name, module_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    cfg = json.loads((ROOT / "servers.json").read_text(encoding="utf-8"))
    assert cfg.get("role") == "mcp_output_server"
    servers = cfg.get("servers") or []
    assert any(s.get("id") == "symon-mcp" and s.get("port") == 9300 for s in servers)
    assert any(s.get("id") == "symon-cuda-docs" and s.get("read_only") is True for s in servers)

    sys.path.insert(0, str(SYMON_MCP_DIR))
    from tools import SERVER_INFO, TOOL_DEFINITIONS  # noqa: E402

    assert SERVER_INFO["name"] == "symon-mcp"
    tool_names = {t["name"] for t in TOOL_DEFINITIONS}
    assert {"generate", "chat", "list_minio_artifacts", "gpu_telemetry"}.issubset(tool_names)
    print(f"OK: verified MCP output server '{SERVER_INFO['name']}' ({len(tool_names)} tools)")

    sys.path.insert(0, str(CUDA_DOCS_MCP_DIR))
    cuda_tools = _load_module("symon_cuda_docs_tools", CUDA_DOCS_MCP_DIR / "tools.py")
    assert cuda_tools.SERVER_INFO["name"] == "symon-cuda-docs"
    cuda_tool_names = {t["name"] for t in cuda_tools.TOOL_DEFINITIONS}
    assert {
        "list_cuda_manuals",
        "search_cuda_docs",
        "get_cuda_doc",
        "list_nvidia_refs",
        "search_nvidia_refs",
        "read_nvidia_ref_file",
    }.issubset(cuda_tool_names)
    print(
        f"OK: verified MCP output server '{cuda_tools.SERVER_INFO['name']}' "
        f"({len(cuda_tool_names)} tools)"
    )


if __name__ == "__main__":
    main()

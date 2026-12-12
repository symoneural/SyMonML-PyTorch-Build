---
name: mcp-server-dev
description: >-
  Build, sanitize, and isolate Model Context Protocol servers across stdio and Streamable HTTP transports.
license: SymonSaysLLC Proprietary License 1.0
---

# mcp-server-dev

## Permissions Required
- **Classification:** Class B (dev) / Class A (Open MCP tests)

## Verified SymonStack References
- `bridges/mcp-inputs/symon-public-intel/stdio_server.py`
- `engine/api/hooks/open_mcp_gateway.py`
- `platform/mcp/engineering-mcp-config.json`

## Procedure
1. Strictly separate internal engineering MCPs (`platform/mcp/`) from keyless public Open MCP (`open_mcp_gateway.py`).
2. Enforce `is_safe_public_url` DNS/CIDR SSRF checks, compact structured JSON outputs, timeouts, and prompt-injection tag stripping.
3. Validate `initialize`, `tools/list`, and real `tools/call` before enabling any endpoint.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_open_mcp_gateway.py
```

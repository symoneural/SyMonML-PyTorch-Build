#!/usr/bin/env python3
"""Print Caddy handles for an operator-reviewed pool. Never edit or reload Caddy."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.app.browser_pool import read_pool


def render(path: Path, auth_port: int = 8000) -> str:
    if not 1 <= auth_port <= 65535:
        raise ValueError("Expected a local portal port")
    blocks = []
    for idx, app in enumerate(read_pool(path).values()):
        # Fail closed even on a surprising 200 HTML fallback at the auth upstream.
        blocks.append(f"""handle {app.mount}* {{
    route {{
        request_header -X-Symon-Account
        request_header -Authorization
        forward_auth 127.0.0.1:{auth_port} {{
            uri /api/apps/{app.id}/authorize
            copy_headers X-Symon-Account
        }}
        @unsigned{idx} not header_regexp account{idx} X-Symon-Account ^[1-9][0-9]*$
        respond @unsigned{idx} 403
        reverse_proxy {app.upstream} {{
            header_up -Cookie
            header_up -Proxy-Authorization
            header_up -X-Forwarded-User
            header_up -Remote-User
            header_up -X-Auth-Request-*
            header_down -Set-Cookie
            header_down -Service-Worker-Allowed
            header_down -Location
            header_down Cache-Control "private, no-store"
            header_down X-Content-Type-Options nosniff
            header_down Referrer-Policy no-referrer
            stream_timeout 5m
            transport http {{
                dial_timeout 3s
                response_header_timeout 15s
            }}
        }}
    }}
}}""")
    blocks.append("handle /run/* {\n    respond 404\n}")
    return "\n\n".join(blocks) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pool", type=Path)
    cli.add_argument("--auth-port", type=int, default=8000)
    args = cli.parse_args()
    print(render(args.pool.resolve(), args.auth_port), end="")

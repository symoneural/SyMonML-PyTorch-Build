"""SSRF URL guard, privacy classification, HTTP/SSE payload parser, and prompt-injection sanitizer for Open MCP."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.parse
from datetime import datetime, timezone
from typing import Any

VALID_CATEGORIES = ("chat", "code", "image")
VALID_PRIVACY_MODES = ("standard", "direct_web", "zero_egress", "offline")
PRIVACY_MODE_ALIASES = {
    "local_only": "direct_web",
    "anonymous": "direct_web",
    "strict_local": "zero_egress",
    "full": "standard",
}

ZERO_EGRESS_TOOL_PAIRS: set[tuple[str, str]] = {
    ("symon_public_intel", "cpu_code_eval_sandbox"),
    ("symon_public_intel", "svg_sigil_compose"),
    ("symon_public_intel", "media_toolchain_status"),
    ("mcp_ref_time", "get_current_time"),
    ("mcp_ref_time", "convert_time"),
    ("mcp_ref_time", "get_time_ago"),
}
ZERO_EGRESS_ADMIN_SERVERS: set[str] = {"mcp_ref_memory", "mcp_ref_git", "mcp_ref_filesystem"}

_CONTROL_INJECT_RE = re.compile(
    r"(?:<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>|<\|tool_call\|>|<tool_call>|</tool_call>|<\|thought\|>|<\/\|thought\|>)"
)
_ROLE_LINE_RE = re.compile(r"(?im)^(?:system|assistant|developer|user)\s*:\s*")


def normalize_privacy_mode(raw: str | None) -> str:
    clean = str(raw or "standard").strip().lower()
    clean = PRIVACY_MODE_ALIASES.get(clean, clean)
    return clean if clean in VALID_PRIVACY_MODES else "standard"


def tool_network_egress(server_id: str, tool_name: str, transport: str) -> str:
    """Classify where a tool sends customer inputs: 'none', 'direct_web', or 'remote_mcp'."""
    sid = str(server_id or "").strip()
    tname = str(tool_name or "").strip()
    if sid in ZERO_EGRESS_ADMIN_SERVERS or (sid, tname) in ZERO_EGRESS_TOOL_PAIRS:
        return "none"
    if str(transport or "").strip().lower() == "stdio":
        return "direct_web"
    return "remote_mcp"


def server_network_egress(srv: dict[str, Any]) -> str:
    sid = str(srv.get("id") or "")
    if sid in ZERO_EGRESS_ADMIN_SERVERS or sid == "mcp_ref_time":
        return "none"
    if sid == "symon_public_intel":
        return "mixed"
    if str(srv.get("transport") or "").strip().lower() == "stdio":
        return "direct_web"
    return "remote_mcp"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ip_blocked(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def is_safe_public_url(raw_url: str) -> tuple[bool, str]:
    """Ensure external URLs target public routable IPs only (SSRF / metadata protection)."""
    url = (raw_url or "").strip()
    if not url:
        return False, "Empty URL"
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as exc:
        return False, f"Malformed URL: {exc}"
    if parsed.scheme not in ("http", "https"):
        return False, f"Scheme {parsed.scheme!r} blocked"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain", "metadata.google.internal") or host.endswith((".local", ".internal")):
        return False, f"Host {host!r} blocked (private/local)"
    try:
        ipaddress.ip_address(host.split("%")[0])
        return (False, f"IP {host} blocked") if _ip_blocked(host) else (True, url)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return False, f"DNS error for {host}: {exc}"
    for _fam, _tp, _pr, _canon, sa in infos:
        if _ip_blocked(sa[0]):
            return False, f"DNS resolved {host} to blocked private IP {sa[0]}"
    return True, url


def sanitize_external_content(text: str, max_chars: int = 2600) -> str:
    """Strip token/role injection markers & control chars from external MCP outputs."""
    clean = _CONTROL_INJECT_RE.sub("", str(text or ""))
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\ufeff]", "", clean)
    clean = _ROLE_LINE_RE.sub("[quoted-role]: ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    if len(clean) > max_chars:
        clean = clean[: max(0, max_chars - 3)].rstrip() + "..."
    return clean


def parse_mcp_http_payload(raw_text: str) -> dict[str, Any]:
    raw = (raw_text or "").strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    last_obj: dict[str, Any] = {}
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("data:"):
            payload = s[5:].strip()
            if payload and payload != "[DONE]":
                try:
                    parsed = json.loads(payload)
                    if isinstance(parsed, dict):
                        last_obj = parsed
                except json.JSONDecodeError:
                    continue
    return last_obj

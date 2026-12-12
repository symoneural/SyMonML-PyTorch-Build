"""
bridges/mcp-inputs/symon-public-intel/common.py
=================================================
Shared SSRF-safe public HTTP fetch helpers, HTML/text compaction, and citation formatters
for CPU-offloaded keyless public MCP tools.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

USER_AGENT = "SymonStack-OpenMCP/1.0 (+https://symoneural.com; keyless-public-intel)"

_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_WS_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_INJECT_MARKERS = (
    "<|im_start|>",
    "<|im_end|>",
    "<|endoftext|>",
    "<|tool_call|>",
    "<tool_call>",
    "</tool_call>",
    "<|thought|>",
    "</|thought|>",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ip_is_blocked(addr_str: str, *, allow_localhost: bool = False) -> bool:
    try:
        ip = ipaddress.ip_address(addr_str.split("%")[0])
    except ValueError:
        return True
    if allow_localhost and ip.is_loopback:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(raw_url: str, *, allow_localhost: bool = False) -> tuple[bool, str]:
    """Validate scheme and resolved IPs against SSRF / private-network access."""
    url = (raw_url or "").strip()
    if not url:
        return False, "Empty URL"
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as exc:
        return False, f"Invalid URL: {exc}"
    if parsed.scheme not in ("http", "https"):
        return False, f"Unsupported scheme {parsed.scheme!r} (http/https only)"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname"
    if not allow_localhost and (
        host in ("localhost", "localhost.localdomain")
        or host.endswith(".local")
        or host.endswith(".internal")
        or host == "metadata.google.internal"
    ):
        return False, f"Blocked private/internal host {host!r}"
    # Literal IP check
    try:
        ipaddress.ip_address(host.split("%")[0])
        if _ip_is_blocked(host, allow_localhost=allow_localhost):
            return False, f"Blocked private/reserved IP {host}"
        return True, url
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return False, f"DNS resolution failed for {host}: {exc}"
    if not infos:
        return False, f"No DNS records for {host}"
    for _fam, _tp, _pr, _canon, sockaddr in infos:
        ip_str = sockaddr[0]
        if _ip_is_blocked(ip_str, allow_localhost=allow_localhost):
            return False, f"DNS resolved {host} to blocked private/local IP {ip_str}"
    return True, url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_localhost: bool = False) -> None:
        super().__init__()
        self.allow_localhost = allow_localhost

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        ok, reason = validate_public_url(abs_url, allow_localhost=self.allow_localhost)
        if not ok:
            raise urllib.error.URLError(f"Blocked unsafe redirect: {reason}")
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def safe_fetch_bytes(
    url: str,
    *,
    timeout: float = 12.0,
    max_bytes: int = 1_500_000,
    headers: dict[str, str] | None = None,
    allow_localhost: bool = False,
) -> tuple[bytes, str, str]:
    """Fetch URL after SSRF DNS check and redirect validation. Returns (data, content_type, final_url)."""
    ok, reason = validate_public_url(url, allow_localhost=allow_localhost)
    if not ok:
        raise ValueError(reason)
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/html, application/xml, text/plain, */*;q=0.8",
    }
    if headers:
        hdrs.update(headers)
    opener = urllib.request.build_opener(_SafeRedirectHandler(allow_localhost=allow_localhost))
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl() or url
        ok_final, reason_final = validate_public_url(final_url, allow_localhost=allow_localhost)
        if not ok_final:
            raise ValueError(f"Blocked final redirect URL: {reason_final}")
        ctype = (resp.headers.get("Content-Type") or "application/octet-stream").lower()
        chunks: list[bytes] = []
        total = 0
        while total < max_bytes:
            block = resp.read(min(65536, max_bytes - total))
            if not block:
                break
            chunks.append(block)
            total += len(block)
        return b"".join(chunks), ctype, final_url


def safe_fetch_json(url: str, **kwargs: Any) -> tuple[Any, str]:
    raw, _ctype, final_url = safe_fetch_bytes(url, **kwargs)
    return json.loads(raw.decode("utf-8", errors="replace")), final_url


def sanitize_text(text: str, max_chars: int = 3200) -> str:
    """Strip model control tokens / excessive whitespace to neutralize indirect prompt injection."""
    clean = str(text or "")
    for marker in _INJECT_MARKERS:
        clean = clean.replace(marker, "")
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\ufeff]", "", clean)
    clean = _MULTI_WS_RE.sub(" ", clean)
    clean = _MULTI_NL_RE.sub("\n\n", clean).strip()
    if len(clean) > max_chars:
        clean = clean[: max(0, max_chars - 3)].rstrip() + "..."
    return clean


def html_to_clean_text(raw_html: str, max_chars: int = 4000) -> tuple[str, str]:
    """Extract (title, clean_text) from HTML using BeautifulSoup when installed."""
    title = ""
    text = ""
    try:
        from bs4 import BeautifulSoup  # type: ignore

        soup = BeautifulSoup(raw_html, "html.parser")
        if soup.title and soup.title.string:
            title = sanitize_text(soup.title.string, max_chars=220)
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "aside"]):
            tag.decompose()
        main = soup.find("main") or soup.find("article") or soup.body or soup
        text = main.get_text("\n", strip=True)
    except Exception:
        stripped = _SCRIPT_STYLE_RE.sub(" ", raw_html)
        text = _HTML_TAG_RE.sub(" ", stripped)
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) > 1]
    return title, sanitize_text("\n".join(lines), max_chars=max_chars)

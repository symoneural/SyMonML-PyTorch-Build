"""
engine/api/hooks/open_mcp_gateway.py
====================================
Unified, CPU-offloaded, SSRF-hardened Open MCP & Internet Intelligence Gateway
for SyMoNeuRaL (shared across Chat, Code, and Image interfaces).

Supports:
  - Remote keyless Streamable HTTP & SSE MCP servers (`Mcp-Session-Id` + SSE decoding)
  - Local `stdio` JSON-RPC 2.0 MCP servers (official & open-source packages + symon-public-intel)
  - SQLite WAL persistent TTL response caching with hit/miss/byte-saved/token-saved metrics
  - Per-server token-bucket rate limiting, timeouts, and execution budgets
  - Strict SSRF private-network blocking & prompt-injection delimiter wrapping
  - Admin registry persistence (`open_mcp_registry.json`) for toggles, categories, and probes
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from engine.api.hooks.nvtx_markers import nvtx_range
from engine.api.hooks.open_mcp_catalog import (
    PLAYWRIGHT_OUT_DIR,
    REPO_ROOT,
    SANDBOX_DIR,
    PersistentStdioSession as _PersistentStdioSession,
    FALLBACK_CHAINS,
    default_open_mcp_servers,
)
from engine.api.hooks.open_mcp_security import (
    PRIVACY_MODE_ALIASES,
    VALID_CATEGORIES,
    VALID_PRIVACY_MODES,
    ZERO_EGRESS_ADMIN_SERVERS,
    ZERO_EGRESS_TOOL_PAIRS,
    _ip_blocked,
    is_safe_public_url,
    normalize_privacy_mode,
    parse_mcp_http_payload as _parse_mcp_http_payload,
    sanitize_external_content,
    server_network_egress,
    tool_network_egress,
    utc_now_iso as _utc_now_iso,
)

DEFAULT_REGISTRY_FILE = REPO_ROOT / "engine" / "api" / "data" / "open_mcp_registry.json"
DEFAULT_CACHE_DB = REPO_ROOT / "engine" / "api" / "data" / "open_mcp_cache.sqlite3"


class OpenMcpGateway:
    """Unified CPU-offloaded registry, transport, cache, and telemetry manager for public MCPs."""

    def __init__(
        self,
        registry_path: Path | None = None,
        cache_db_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path or os.environ.get("SYMON_OPEN_MCP_REGISTRY", str(DEFAULT_REGISTRY_FILE)))
        self.cache_db_path = Path(cache_db_path or os.environ.get("SYMON_OPEN_MCP_CACHE_DB", str(DEFAULT_CACHE_DB)))
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_db_path.parent.mkdir(parents=True, exist_ok=True)

        self._servers: dict[str, dict[str, Any]] = {}
        self._tools_cache: dict[str, list[dict[str, Any]]] = {}
        self._health: dict[str, dict[str, Any]] = {}
        self._stdio_sessions: dict[str, _PersistentStdioSession] = {}
        self._http_sessions: dict[str, str] = {}
        self._rate_windows: dict[str, list[float]] = {}
        self._cooldowns: dict[str, float] = {}
        self._consecutive_errors: dict[str, int] = {}
        self._budgets: dict[str, int] = {
            "max_calls_per_turn": 4,
            "max_exposed_tools": 6,
            "max_chars_per_tool_result": 2600,
            "max_total_evidence_chars": 7200,
        }
        self._stats: dict[str, Any] = {
            "total_calls": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "error_count": 0,
            "blocked_count": 0,
            "fallback_hits": 0,
            "bytes_saved": 0,
            "estimated_gpu_tokens_saved": 0,
            "latency_samples_ms": {},
        }
        self._init_cache_db()
        self._load_registry()

    def _init_cache_db(self) -> None:
        con = sqlite3.connect(self.cache_db_path)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS mcp_cache (
                    cache_key TEXT PRIMARY KEY,
                    server_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_epoch REAL NOT NULL,
                    expires_epoch REAL NOT NULL,
                    byte_len INTEGER NOT NULL
                )
                """
            )
            con.commit()
        finally:
            con.close()

    def _load_registry(self) -> None:
        defaults = {item["id"]: dict(item) for item in default_open_mcp_servers()}
        if self.registry_path.is_file():
            try:
                saved = json.loads(self.registry_path.read_text(encoding="utf-8"))
                if isinstance(saved.get("budgets"), dict):
                    for k in ("max_calls_per_turn", "max_exposed_tools", "max_chars_per_tool_result", "max_total_evidence_chars"):
                        if isinstance(saved["budgets"].get(k), int):
                            self._budgets[k] = max(1, saved["budgets"][k])
                for s in saved.get("servers") or []:
                    sid = str(s.get("id") or "").strip()
                    if sid in defaults:
                        merged = dict(defaults[sid])
                        for fld in ("enabled", "categories", "rate_limit_rpm", "cache_ttl_sec", "timeout_sec"):
                            if fld in s:
                                merged[fld] = s[fld]
                        defaults[sid] = merged
                        if isinstance(s.get("cached_tools"), list) and s["cached_tools"]:
                            self._tools_cache[sid] = s["cached_tools"]
                        if isinstance(s.get("health"), dict):
                            self._health[sid] = s["health"]
            except Exception:
                pass
        self._servers = defaults
        self._persist_registry()

    def _persist_registry(self) -> None:
        payload = {
            "updated_utc": _utc_now_iso(),
            "budgets": dict(self._budgets),
            "servers": [
                {
                    "id": sid,
                    "enabled": bool(srv.get("enabled")),
                    "categories": list(srv.get("categories") or []),
                    "rate_limit_rpm": int(srv.get("rate_limit_rpm") or 30),
                    "cache_ttl_sec": int(srv.get("cache_ttl_sec") or 300),
                    "timeout_sec": int(srv.get("timeout_sec") or 15),
                    "cached_tools": self._tools_cache.get(sid) or [],
                    "health": self._health.get(sid) or {},
                }
                for sid, srv in self._servers.items()
            ],
        }
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.registry_path)

    def _remote_rpc(self, srv: dict[str, Any], method: str, params: dict[str, Any] | None = None, *, timeout: float = 15.0) -> dict[str, Any]:
        url = str(srv.get("endpoint") or "").strip()
        ok_u, reason_u = is_safe_public_url(url)
        if not ok_u:
            raise ValueError(f"Blocked remote endpoint {url}: {reason_u}")
        sid = srv["id"]
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "SymonStack-OpenMCP/1.0 (+https://symoneural.com)",
        }
        sess_id = self._http_sessions.get(sid)
        if method != "initialize" and not sess_id:
            init_req = urllib.request.Request(
                url,
                data=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {"name": "symon-open-mcp", "version": "1.0"},
                        },
                    }
                ).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(init_req, timeout=timeout) as resp:
                resp.read()
                new_sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if new_sid:
                    self._http_sessions[sid] = new_sid
                    sess_id = new_sid
        if sess_id:
            headers["Mcp-Session-Id"] = sess_id
        body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r2:
                parsed = _parse_mcp_http_payload(r2.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404) and sess_id:
                self._http_sessions.pop(sid, None)
            raise RuntimeError(f"HTTP {exc.code} from {url}") from exc
        if "error" in parsed:
            err = parsed["error"]
            raise RuntimeError(f"MCP error {err.get('code')}: {err.get('message')}")
        return parsed.get("result") or {}

    def _raw_rpc(self, srv: dict[str, Any], method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        t_out = float(timeout or srv.get("timeout_sec") or 15.0)
        if srv.get("transport") == "stdio":
            cmd = srv.get("command") or []
            if not cmd:
                raise RuntimeError(f"No command configured for stdio server {srv['id']}")
            with self._lock:
                sess = self._stdio_sessions.get(srv["id"])
                if sess is None:
                    sess = _PersistentStdioSession(cmd)
                    self._stdio_sessions[srv["id"]] = sess
            return sess.rpc(method, params or {}, timeout=t_out)
        return self._remote_rpc(srv, method, params or {}, timeout=t_out)

    def probe_server(self, server_id: str) -> dict[str, Any]:
        """Run a live initialize + tools/list capability discovery test against an MCP server."""
        srv = self._servers.get(server_id)
        if not srv:
            raise KeyError(f"Unknown Open MCP server: {server_id}")
        t0 = time.perf_counter()
        try:
            if srv.get("transport") != "stdio":
                self._remote_rpc(
                    srv,
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "symon-open-mcp", "version": "1.0"},
                    },
                    timeout=float(srv.get("timeout_sec") or 15.0),
                )
            res = self._raw_rpc(srv, "tools/list", {})
            tools_raw = res.get("tools") or []
            allowed = set(srv.get("allowed_tools") or [])
            tools_filtered = []
            for t in tools_raw:
                tname = str(t.get("name") or "")
                if not tname or (allowed and tname not in allowed):
                    continue
                schema = t.get("inputSchema") or {}
                tools_filtered.append(
                    {
                        "name": tname,
                        "description": sanitize_external_content(str(t.get("description") or ""), 240),
                        "params": list((schema.get("properties") or {}).keys())[:10],
                        "required": list(schema.get("required") or []),
                    }
                )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            health = {
                "ok": True,
                "status": "healthy",
                "latency_ms": latency_ms,
                "discovered_count": len(tools_filtered),
                "probed_utc": _utc_now_iso(),
            }
            with self._lock:
                self._tools_cache[server_id] = tools_filtered
                self._health[server_id] = health
                self._cooldowns.pop(server_id, None)
                self._consecutive_errors.pop(server_id, None)
                self._persist_registry()
            return {"ok": True, "server_id": server_id, **health, "tools": tools_filtered}
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            health = {
                "ok": False,
                "status": "error",
                "latency_ms": latency_ms,
                "error": str(exc)[:220],
                "probed_utc": _utc_now_iso(),
            }
            with self._lock:
                self._health[server_id] = health
                self._persist_registry()
            return {"ok": False, "server_id": server_id, **health}

    def update_server(self, server_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            srv = self._servers.get(server_id)
            if not srv:
                raise KeyError(f"Unknown Open MCP server: {server_id}")
            if "enabled" in patch:
                srv["enabled"] = bool(patch["enabled"])
                self._cooldowns.pop(server_id, None)
                self._consecutive_errors.pop(server_id, None)
            if "categories" in patch and isinstance(patch["categories"], list):
                cats = [str(c).strip().lower() for c in patch["categories"] if str(c).strip().lower() in VALID_CATEGORIES]
                srv["categories"] = cats
            if "rate_limit_rpm" in patch:
                srv["rate_limit_rpm"] = max(1, min(int(patch["rate_limit_rpm"]), 600))
            if "cache_ttl_sec" in patch:
                srv["cache_ttl_sec"] = max(0, min(int(patch["cache_ttl_sec"]), 86400))
            if "timeout_sec" in patch:
                srv["timeout_sec"] = max(2, min(int(patch["timeout_sec"]), 60))
            self._persist_registry()
            return self.get_server_summary(server_id)

    def update_budgets(self, patch: dict[str, Any]) -> dict[str, int]:
        with self._lock:
            for k in ("max_calls_per_turn", "max_exposed_tools", "max_chars_per_tool_result", "max_total_evidence_chars"):
                if k in patch:
                    self._budgets[k] = max(1, min(int(patch[k]), 25000))
            self._persist_registry()
            return dict(self._budgets)

    def get_budgets(self) -> dict[str, int]:
        with self._lock:
            return dict(self._budgets)

    def get_server_summary(self, server_id: str) -> dict[str, Any]:
        srv = self._servers[server_id]
        samples = self._stats["latency_samples_ms"].get(server_id) or []
        avg_ms = round(sum(samples) / len(samples), 1) if samples else (self._health.get(server_id) or {}).get("latency_ms")
        cooldown_rem = round(max(0.0, float(self._cooldowns.get(server_id, 0.0) - time.monotonic())), 1)
        return {
            "id": srv["id"],
            "name": srv["name"],
            "transport": srv["transport"],
            "network_egress": server_network_egress(srv),
            "endpoint": srv["endpoint"],
            "auth_required": bool(srv.get("auth_required")),
            "auth_status": srv.get("auth_status"),
            "visibility": srv.get("visibility", "public"),
            "categories": list(srv.get("categories") or []),
            "license": srv.get("license"),
            "rate_limit_rpm": int(srv.get("rate_limit_rpm") or 30),
            "cache_ttl_sec": int(srv.get("cache_ttl_sec") or 300),
            "timeout_sec": int(srv.get("timeout_sec") or 15),
            "read_only": bool(srv.get("read_only", True)),
            "requires_user_approval": bool(srv.get("requires_user_approval", False)),
            "enabled": bool(srv.get("enabled")),
            "description": srv.get("description"),
            "allowed_tools": list(srv.get("allowed_tools") or []),
            "discovered_tools": self._tools_cache.get(server_id) or [],
            "health": self._health.get(server_id) or {"status": "unprobed", "ok": None},
            "avg_latency_ms": avg_ms,
            "circuit_cooldown_sec": cooldown_rem,
            "consecutive_errors": int(self._consecutive_errors.get(server_id) or 0),
        }

    def list_registry(self, *, include_admin: bool = True) -> dict[str, Any]:
        with self._lock:
            servers = [
                self.get_server_summary(sid)
                for sid, srv in self._servers.items()
                if include_admin or srv.get("visibility", "public") == "public"
            ]
            con = sqlite3.connect(self.cache_db_path)
            try:
                row = con.execute("SELECT COUNT(*), COALESCE(SUM(byte_len), 0) FROM mcp_cache").fetchone()
                cached_entries = int(row[0] or 0)
                cached_bytes = int(row[1] or 0)
            finally:
                con.close()
            hits = int(self._stats["cache_hits"])
            misses = int(self._stats["cache_misses"])
            hit_rate = round((hits / max(1, hits + misses)) * 100.0, 1) if (hits + misses) else 0.0
            return {
                "ok": True,
                "servers": servers,
                "budgets": dict(self._budgets),
                "stats": {
                    "total_calls": int(self._stats["total_calls"]),
                    "cache_hits": hits,
                    "cache_misses": misses,
                    "cache_hit_rate_pct": hit_rate,
                    "cached_entries": cached_entries,
                    "cached_bytes": cached_bytes,
                    "fallback_hits": int(self._stats.get("fallback_hits") or 0),
                    "bytes_saved": int(self._stats["bytes_saved"]),
                    "estimated_gpu_tokens_saved": int(self._stats["estimated_gpu_tokens_saved"]),
                    "error_count": int(self._stats["error_count"]),
                    "blocked_count": int(self._stats["blocked_count"]),
                },
            }

    def clear_cache(self) -> int:
        with self._lock:
            con = sqlite3.connect(self.cache_db_path)
            try:
                cur = con.execute("DELETE FROM mcp_cache")
                con.commit()
                return int(cur.rowcount or 0)
            finally:
                con.close()

    def _check_rate_limit(self, server_id: str, rpm: int) -> bool:
        now = time.monotonic()
        with self._lock:
            win = [t for t in (self._rate_windows.get(server_id) or []) if now - t < 60.0]
            if len(win) >= rpm:
                self._rate_windows[server_id] = win
                return False
            win.append(now)
            self._rate_windows[server_id] = win
            return True

    def _check_tool_policy(self, srv: dict[str, Any], tool_name: str, args: dict[str, Any], *, is_admin: bool, approved: bool) -> None:
        if srv.get("visibility") == "admin_only" and not is_admin:
            raise PermissionError(f"Server {srv['id']} requires admin privileges")
        if srv.get("requires_user_approval") and not approved:
            raise PermissionError(f"Tool {srv['id']}.{tool_name} requires explicit user authorization")
        allowed = set(srv.get("allowed_tools") or [])
        if allowed and tool_name not in allowed:
            raise PermissionError(f"Tool {tool_name!r} is not on the security allowlist for {srv['id']}")
        # SSRF validation on any URL arguments
        for key in ("url", "feed_url", "image_url", "uri"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                ok, reason = is_safe_public_url(val)
                if not ok:
                    raise PermissionError(f"SSRF guard blocked {key}: {reason}")
        if isinstance(args.get("urls"), list):
            for u in args["urls"]:
                if isinstance(u, str) and u.strip():
                    ok, reason = is_safe_public_url(u)
                    if not ok:
                        raise PermissionError(f"SSRF guard blocked url: {reason}")

    def _try_fallback_tool(
        self,
        server_id: str,
        tool_name: str,
        args: dict[str, Any],
        *,
        is_admin: bool,
        approved: bool,
        privacy_mode: str,
    ) -> dict[str, Any] | None:
        priv = normalize_privacy_mode(privacy_mode)
        chain = FALLBACK_CHAINS.get((server_id, tool_name)) or []
        for fb_sid, fb_tool, mapper in chain:
            fb_srv = self._servers.get(fb_sid)
            if not fb_srv or not fb_srv.get("enabled"):
                continue
            egress = tool_network_egress(fb_sid, fb_tool, str(fb_srv.get("transport") or ""))
            if priv == "direct_web" and egress == "remote_mcp":
                continue
            if priv == "zero_egress" and egress != "none":
                continue
            try:
                fb_args = mapper(args) if callable(mapper) else dict(args)
                fb_res = self.call_tool(
                    fb_sid,
                    fb_tool,
                    fb_args,
                    is_admin=is_admin,
                    approved=approved,
                    privacy_mode=priv,
                    allow_fallback=False,
                )
                with self._lock:
                    self._stats["fallback_hits"] += 1
                return {**fb_res, "fallback_from": f"{server_id}::{tool_name}"}
            except Exception:
                continue
        return None

    def call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        is_admin: bool = False,
        approved: bool = False,
        privacy_mode: str = "standard",
        allow_fallback: bool = True,
    ) -> dict[str, Any]:
        with nvtx_range(f"symon.tool_call:{server_id}::{tool_name}"):
            return self._call_tool_inner(
                server_id,
                tool_name,
                arguments,
                is_admin=is_admin,
                approved=approved,
                privacy_mode=privacy_mode,
                allow_fallback=allow_fallback,
            )

    def _call_tool_inner(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        is_admin: bool = False,
        approved: bool = False,
        privacy_mode: str = "standard",
        allow_fallback: bool = True,
    ) -> dict[str, Any]:
        """Execute an Open MCP tool call with egress privacy filter, fallback chain, cache, rate-limit & SSRF guard."""
        priv = normalize_privacy_mode(privacy_mode)
        if priv == "offline":
            raise PermissionError("Open MCP disabled by request privacy mode (offline)")

        srv = self._servers.get(server_id)
        if not srv:
            raise KeyError(f"Unknown Open MCP server: {server_id}")
        if not srv.get("enabled"):
            raise PermissionError(f"Open MCP server {server_id} is currently disabled by administrator")
        args = dict(arguments or {})
        try:
            self._check_tool_policy(srv, tool_name, args, is_admin=is_admin, approved=approved)
        except PermissionError:
            with self._lock:
                self._stats["blocked_count"] += 1
            raise

        egress = tool_network_egress(server_id, tool_name, str(srv.get("transport") or ""))
        if priv == "zero_egress" and egress != "none":
            raise PermissionError(
                f"Tool {server_id}::{tool_name} (network_egress={egress}) blocked by zero_egress privacy mode"
            )
        if priv == "direct_web" and egress == "remote_mcp":
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise PermissionError(
                f"Hosted remote MCP {server_id} ({srv.get('transport')}) blocked in direct_web privacy mode"
            )

        ttl = int(srv.get("cache_ttl_sec") or 0)
        cache_key = hashlib.sha256(
            json.dumps({"s": server_id, "t": tool_name, "a": args}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        now_ep = time.time()
        if ttl > 0:
            con = sqlite3.connect(self.cache_db_path)
            try:
                row = con.execute(
                    "SELECT payload_json, expires_epoch, byte_len FROM mcp_cache WHERE cache_key = ?",
                    (cache_key,),
                ).fetchone()
                if row and float(row[1]) > now_ep:
                    cached = json.loads(row[0])
                    with self._lock:
                        self._stats["total_calls"] += 1
                        self._stats["cache_hits"] += 1
                        self._stats["bytes_saved"] += int(row[2] or 0)
                        self._stats["estimated_gpu_tokens_saved"] += max(50, int(row[2] or 0) // 4)
                    return {**cached, "cache_hit": True, "latency_ms": 0.2}
            finally:
                con.close()

        cooldown_exp = float(self._cooldowns.get(server_id) or 0.0)
        if cooldown_exp > time.monotonic():
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise RuntimeError(f"Server {server_id} in temporary circuit-breaker cooldown")

        if not self._check_rate_limit(server_id, int(srv.get("rate_limit_rpm") or 30)):
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise RuntimeError(f"Rate limit exceeded for {server_id} ({srv.get('rate_limit_rpm')} rpm)")

        t0 = time.perf_counter()
        try:
            res = self._raw_rpc(srv, "tools/call", {"name": tool_name, "arguments": args})
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if res.get("isError"):
                raise RuntimeError(str((res.get("content") or [{}])[0].get("text") or "Tool error"))
            parts = []
            for item in res.get("content") or []:
                if isinstance(item, dict) and item.get("text"):
                    parts.append(str(item["text"]))
            raw_text = "\n".join(parts) if parts else json.dumps(res.get("structuredContent") or res)
            max_chars = int(self._budgets["max_chars_per_tool_result"])
            clean_text = sanitize_external_content(raw_text, max_chars=max_chars)
            out = {
                "ok": True,
                "server_id": server_id,
                "server_name": srv["name"],
                "tool_name": tool_name,
                "transport": srv["transport"],
                "network_egress": egress,
                "endpoint": srv["endpoint"],
                "license": srv.get("license"),
                "retrieved_at_utc": _utc_now_iso(),
                "latency_ms": latency_ms,
                "cache_hit": False,
                "text": clean_text,
            }
            with self._lock:
                self._stats["total_calls"] += 1
                self._stats["cache_misses"] += 1
                self._stats["estimated_gpu_tokens_saved"] += max(30, len(clean_text) // 6)
                self._consecutive_errors.pop(server_id, None)
                self._cooldowns.pop(server_id, None)
                buf = self._stats["latency_samples_ms"].setdefault(server_id, [])
                buf.append(latency_ms)
                if len(buf) > 40:
                    del buf[: len(buf) - 40]
                self._health[server_id] = {
                    "ok": True,
                    "status": "healthy",
                    "latency_ms": latency_ms,
                    "probed_utc": _utc_now_iso(),
                }
            if ttl > 0:
                encoded = json.dumps(out, ensure_ascii=False)
                con = sqlite3.connect(self.cache_db_path)
                try:
                    con.execute(
                        "INSERT OR REPLACE INTO mcp_cache (cache_key, server_id, tool_name, payload_json, created_epoch, expires_epoch, byte_len) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (cache_key, server_id, tool_name, encoded, now_ep, now_ep + ttl, len(encoded.encode("utf-8"))),
                    )
                    con.commit()
                finally:
                    con.close()
            return out
        except Exception as exc:
            with self._lock:
                self._stats["total_calls"] += 1
                self._stats["error_count"] += 1
                n_err = int(self._consecutive_errors.get(server_id) or 0) + 1
                self._consecutive_errors[server_id] = n_err
                if n_err >= 2 or "429" in str(exc) or isinstance(exc, TimeoutError) or "timed out" in str(exc).lower() or "timeout" in str(exc).lower():
                    self._cooldowns[server_id] = time.monotonic() + 60.0
                self._health[server_id] = {"ok": False, "status": "error", "probed_utc": _utc_now_iso()}
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise

    def call_tools_parallel(
        self,
        calls: list[dict[str, Any]],
        *,
        is_admin: bool = False,
        approved: bool = False,
        privacy_mode: str = "standard",
    ) -> list[dict[str, Any]]:
        """Execute independent Open MCP tool calls concurrently off the LLM/GPU path."""
        budget = max(1, int(self._budgets["max_calls_per_turn"]))
        bounded = calls[:budget]
        if not bounded:
            return []
        results: list[dict[str, Any] | None] = [None] * len(bounded)
        with ThreadPoolExecutor(max_workers=min(4, len(bounded))) as pool:
            futs = {
                pool.submit(
                    self.call_tool,
                    str(c.get("server_id") or ""),
                    str(c.get("tool_name") or ""),
                    dict(c.get("arguments") or {}),
                    is_admin=is_admin,
                    approved=approved,
                    privacy_mode=privacy_mode,
                ): idx
                for idx, c in enumerate(bounded)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                c = bounded[idx]
                try:
                    results[idx] = fut.result()
                except Exception as exc:
                    results[idx] = {
                        "ok": False,
                        "server_id": str(c.get("server_id") or ""),
                        "tool_name": str(c.get("tool_name") or ""),
                        "error": str(exc),
                        "retrieved_at_utc": _utc_now_iso(),
                    }
        return [r for r in results if r is not None]

    def close(self) -> None:
        """Terminate any persistent stdio MCP child processes cleanly."""
        with self._lock:
            for sess in self._stdio_sessions.values():
                proc = sess._proc
                if proc is not None:
                    if proc.poll() is None:
                        try:
                            proc.terminate()
                            proc.wait(timeout=1.5)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                    for pipe in (proc.stdin, proc.stdout, proc.stderr):
                        try:
                            if pipe is not None:
                                pipe.close()
                        except Exception:
                            pass
                sess._proc = None
            self._stdio_sessions.clear()


_DEFAULT_GATEWAY: OpenMcpGateway | None = None
_GW_INIT_LOCK = threading.Lock()


def get_open_mcp_gateway() -> OpenMcpGateway:
    global _DEFAULT_GATEWAY
    if _DEFAULT_GATEWAY is None:
        with _GW_INIT_LOCK:
            if _DEFAULT_GATEWAY is None:
                _DEFAULT_GATEWAY = OpenMcpGateway()
    return _DEFAULT_GATEWAY

"""User-added remote MCP servers: probing, OAuth connect, tool listing, chat tool selection and execution.

Security model:
  - Servers are private to the user who added them; every operation is scoped by `user_id`.
  - Adding a server requires explicit risk consent, an HTTPS URL without credentials/query/fragment,
    and passes the SSRF guard on every request (see `custom_mcp_oauth.SafeHttp`).
  - Tool descriptions and results from these servers are untrusted: they are sanitized, truncated and
    injected only through the existing untrusted-evidence block.
  - Only tools annotated `readOnlyHint: true` are offered to the model automatically. Any other tool
    (it might create, change or delete something) is offered only when the chat turn is explicitly
    approved (`open_mcp_approved`).
  - Custom servers are remote MCP egress, so they are used only in the `standard` privacy mode.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from engine.api.hooks import custom_mcp_oauth as oauth_mod
from engine.api.hooks.custom_mcp_oauth import OAuthError, SafeHttp
from engine.api.hooks.custom_mcp_store import CustomMcpStore
from engine.api.hooks.open_mcp_security import normalize_privacy_mode, parse_mcp_http_payload, sanitize_external_content

SERVER_ID_PREFIX = "custom_"
MCP_PROTOCOL_VERSION = "2025-06-18"
MAX_TOOLS_PER_SERVER = 100
MAX_CANDIDATES_PER_TURN = 6
MAX_CALLS_PER_TURN = 3
TOKEN_REFRESH_MARGIN_SEC = 60
_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "with", "you", "your", "are", "what", "whats", "how", "can", "get", "list", "use",
    "this", "that", "from", "show", "tell", "please", "about", "any", "all", "has", "have", "into", "returns",
    "optionally", "filtered", "one", "recent",
}


class CustomMcpError(RuntimeError):
    """A user-facing failure (bad input, unreachable server, auth problem)."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(str(text or "").lower()) if w not in _STOPWORDS}


def _split_tool_words(name: str) -> set[str]:
    return _words(re.sub(r"[_.\-]+", " ", name))


def _needs_auth(tool: dict[str, Any]) -> bool | None:
    meta = tool.get("_meta") if isinstance(tool.get("_meta"), dict) else {}
    schemes = meta.get("securitySchemes") or tool.get("securitySchemes")
    if not isinstance(schemes, list) or not schemes:
        return None
    return not any(isinstance(s, dict) and s.get("type") == "noauth" for s in schemes)


def _args_hint(schema: Any) -> dict[str, str]:
    if not isinstance(schema, dict):
        return {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required") or [])
    hint: dict[str, str] = {}
    for key, spec in list(props.items())[:8]:
        if not isinstance(key, str) or not _TOOL_NAME_RE.match(key):
            continue
        typ = spec.get("type", "any") if isinstance(spec, dict) else "any"
        hint[key] = f"{typ if isinstance(typ, str) else 'any'}{' (required)' if key in required else ''}"
    return hint


def normalize_tools(raw_tools: list[Any]) -> list[dict[str, Any]]:
    """Reduce a `tools/list` result to the vetted fields SymonStack stores and shows."""
    out: list[dict[str, Any]] = []
    for t in raw_tools[:MAX_TOOLS_PER_SERVER]:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "")
        if not _TOOL_NAME_RE.match(name):
            continue
        ann = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
        title = str(ann.get("title") or t.get("title") or name)
        out.append(
            {
                "name": name,
                "title": sanitize_external_content(title, max_chars=80),
                "description": sanitize_external_content(str(t.get("description") or ""), max_chars=300),
                "args_hint": _args_hint(t.get("inputSchema")),
                "read_only": ann.get("readOnlyHint") is True,
                "destructive": ann.get("destructiveHint") is True,
                "needs_auth": _needs_auth(t),
            }
        )
    return out


class CustomMcpService:
    def __init__(
        self,
        store: CustomMcpStore | None = None,
        *,
        http: SafeHttp | None = None,
        public_base_url: str | None = None,
    ) -> None:
        self.store = store or CustomMcpStore()
        self.http = http or SafeHttp()
        self.base = (public_base_url or oauth_mod.public_base_url()).rstrip("/")
        self._sessions: dict[tuple[int, str], dict[str, str]] = {}
        self._lock = threading.Lock()

    # ---- views ---------------------------------------------------------------------------------

    def server_view(self, server: dict[str, Any]) -> dict[str, Any]:
        tokens = self.store.get_tokens(server["user_id"], server["id"]) if server["auth_mode"] == "oauth" else None
        connected = tokens is not None
        if server["last_error"]:
            status = "error"
        elif server["auth_mode"] == "oauth":
            status = "connected" if connected else "needs_sign_in"
        else:
            status = "ready"
        return {
            "id": server["id"],
            "server_id": SERVER_ID_PREFIX + server["id"],
            "name": server["name"],
            "description": server["description"],
            "url": server["url"],
            "auth_mode": server["auth_mode"],
            "enabled": server["enabled"],
            "status": status,
            "connected": connected,
            "scopes": (server["oauth"] or {}).get("scopes") or [],
            "tools": [
                {k: t.get(k) for k in ("name", "title", "read_only", "destructive", "needs_auth")} for t in server["tools"]
            ],
            "tools_count": len(server["tools"]),
            "last_error": server["last_error"],
            "created_at": server["created_at"],
        }

    def list_servers(self, user_id: int) -> list[dict[str, Any]]:
        return [self.server_view(s) for s in self.store.list_servers(user_id)]

    def _require_server(self, user_id: int, server_id: str) -> dict[str, Any]:
        sid = server_id[len(SERVER_ID_PREFIX):] if server_id.startswith(SERVER_ID_PREFIX) else server_id
        srv = self.store.get_server(user_id, sid)
        if srv is None:
            raise KeyError("Custom MCP server not found.")
        return srv

    # ---- MCP transport -------------------------------------------------------------------------

    def _post_rpc(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, dict[str, str], dict[str, Any]]:
        status, resp_headers, raw = self.http.request(
            "POST",
            url,
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **headers},
            data=json.dumps(body).encode("utf-8"),
        )
        payload: dict[str, Any] = {}
        if raw and status in (200, 400):
            try:
                payload = parse_mcp_http_payload(raw.decode("utf-8", errors="replace"))
            except Exception:
                payload = {}
        return status, resp_headers, payload

    def _initialize(self, url: str, token: str | None) -> tuple[int, dict[str, str], dict[str, str]]:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        status, resp_headers, payload = self._post_rpc(
            url,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "symonstack-custom-mcp", "version": "1.0"},
                },
            },
            headers,
        )
        session: dict[str, str] = {}
        if status == 200 and isinstance(payload.get("result"), dict):
            session["protocol"] = str(payload["result"].get("protocolVersion") or MCP_PROTOCOL_VERSION)
            if resp_headers.get("mcp-session-id"):
                session["id"] = resp_headers["mcp-session-id"]
            note_headers = {**headers, "MCP-Protocol-Version": session["protocol"]}
            if session.get("id"):
                note_headers["Mcp-Session-Id"] = session["id"]
            try:
                self.http.request(
                    "POST",
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **note_headers},
                    data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8"),
                )
            except OAuthError:
                pass
        return status, resp_headers, session

    def _rpc(
        self,
        user_id: int,
        server: dict[str, Any],
        method: str,
        params: dict[str, Any],
        token: str | None,
        *,
        _retry: bool = True,
    ) -> dict[str, Any]:
        key = (user_id, server["id"])
        with self._lock:
            session = self._sessions.get(key)
        if session is None or session.get("token") != (token or ""):
            status, resp_headers, session = self._initialize(server["url"], token)
            if status == 401:
                raise PermissionError("unauthorized")
            if status != 200 or not session:
                raise CustomMcpError(f"Server did not complete the MCP handshake (HTTP {status}).")
            session["token"] = token or ""
            with self._lock:
                self._sessions[key] = session
        headers = {"MCP-Protocol-Version": session["protocol"]}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if session.get("id"):
            headers["Mcp-Session-Id"] = session["id"]
        status, _h, payload = self._post_rpc(server["url"], {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}, headers)
        if status == 401:
            raise PermissionError("unauthorized")
        if status == 404 and session.get("id") and _retry:
            with self._lock:
                self._sessions.pop(key, None)
            return self._rpc(user_id, server, method, params, token, _retry=False)
        if status != 200:
            raise CustomMcpError(f"Server returned HTTP {status}.")
        if isinstance(payload.get("error"), dict):
            raise CustomMcpError(f"MCP error: {sanitize_external_content(str(payload['error'].get('message') or ''), max_chars=200)}")
        return payload.get("result") or {}

    def _access_token(self, server: dict[str, Any], *, force_refresh: bool = False) -> str | None:
        if server["auth_mode"] != "oauth":
            return None
        tokens = self.store.get_tokens(server["user_id"], server["id"])
        if tokens is None:
            return None
        expired = bool(tokens["expires_at"]) and float(tokens["expires_at"]) < time.time() + TOKEN_REFRESH_MARGIN_SEC
        if not (expired or force_refresh):
            return str(tokens["access_token"])
        if not tokens["refresh_token"]:
            self.store.delete_tokens(server["user_id"], server["id"])
            self.store.update_server(server["user_id"], server["id"], last_error="Sign-in expired. Reconnect this server.")
            return None
        try:
            fresh = oauth_mod.refresh_tokens(self.http, server["oauth"], refresh_token=str(tokens["refresh_token"]), base=self.base)
        except OAuthError as exc:
            self.store.delete_tokens(server["user_id"], server["id"])
            self.store.update_server(server["user_id"], server["id"], last_error=f"Sign-in expired ({exc}). Reconnect this server.")
            return None
        self.store.save_tokens(server["user_id"], server["id"], fresh)
        return str(fresh["access_token"])

    def _call_with_auth(self, server: dict[str, Any], method: str, params: dict[str, Any]) -> dict[str, Any]:
        token = self._access_token(server)
        try:
            return self._rpc(server["user_id"], server, method, params, token)
        except PermissionError:
            if server["auth_mode"] != "oauth" or token is None:
                raise CustomMcpError("This server requires sign-in. Connect it first.") from None
            token = self._access_token(server, force_refresh=True)
            if token is None:
                raise CustomMcpError("Sign-in expired. Reconnect this server.") from None
            try:
                return self._rpc(server["user_id"], server, method, params, token)
            except PermissionError:
                raise CustomMcpError("The server rejected the sign-in. Reconnect this server.") from None

    def _list_tools(self, server: dict[str, Any]) -> list[dict[str, Any]]:
        result = self._call_with_auth(server, "tools/list", {})
        return normalize_tools(list(result.get("tools") or []))

    # ---- add / connect / remove ----------------------------------------------------------------

    def add_server(self, user_id: int, *, name: str, description: str, url: str, consent: bool) -> dict[str, Any]:
        if not consent:
            raise CustomMcpError("Confirm that you trust this server before adding it.")
        clean_name = " ".join(str(name or "").split())[:80]
        if not clean_name:
            raise CustomMcpError("Enter a name.")
        clean_desc = " ".join(str(description or "").split())[:200]
        clean_url = str(url or "").strip()
        parsed = urllib.parse.urlparse(clean_url)
        if parsed.query:
            raise CustomMcpError("The server URL must not contain query parameters (they often carry secrets).")
        try:
            self.http.check_url(clean_url)
        except OAuthError as exc:
            raise CustomMcpError(str(exc)) from exc

        try:
            status, resp_headers, _session = self._initialize(clean_url, None)
        except OAuthError as exc:
            raise CustomMcpError(str(exc)) from exc
        hint = None
        if status == 401:
            hint = oauth_mod.parse_www_authenticate(resp_headers.get("www-authenticate", "")).get("resource_metadata")
        elif status != 200:
            raise CustomMcpError(f"That URL is not responding as an MCP server (HTTP {status}).")
        try:
            oauth_cfg = oauth_mod.discover_oauth(self.http, clean_url, hint)
        except OAuthError as exc:
            raise CustomMcpError(str(exc)) from exc
        if status == 401 and oauth_cfg is None:
            raise CustomMcpError("This server requires a sign-in method other than OAuth, which is not supported.")

        tools: list[dict[str, Any]] = []
        if status == 200:
            probe = {"id": "probe", "user_id": user_id, "url": clean_url, "auth_mode": "none"}
            try:
                tools = normalize_tools(list(self._rpc(user_id, probe, "tools/list", {}, None).get("tools") or []))
            except (CustomMcpError, PermissionError, OAuthError):
                tools = []
            finally:
                with self._lock:
                    self._sessions.pop((user_id, "probe"), None)

        server = self.store.add_server(
            user_id,
            name=clean_name,
            description=clean_desc,
            url=clean_url,
            auth_mode="oauth" if oauth_cfg else "none",
            oauth=oauth_cfg or {},
            tools=tools,
            consent_at=_utc_now_iso(),
        )
        return self.server_view(server)

    def start_connect(self, user_id: int, server_id: str) -> str:
        server = self._require_server(user_id, server_id)
        if server["auth_mode"] != "oauth":
            raise CustomMcpError("This server does not use OAuth sign-in.")
        verifier, challenge = oauth_mod.new_pkce_pair()
        state = self.store.create_state(
            user_id, server["id"], code_verifier=verifier, redirect_uri=oauth_mod.redirect_uri(self.base)
        )
        return oauth_mod.build_authorization_url(server["oauth"], state=state, code_challenge=challenge, base=self.base)

    def finish_connect(self, session_user_id: int, *, state: str, code: str, iss: str | None) -> dict[str, Any]:
        record = self.store.consume_state(state)
        if record is None:
            raise CustomMcpError("This sign-in link expired or was already used. Start the connection again.")
        if int(record["user_id"]) != int(session_user_id):
            raise CustomMcpError("This sign-in was started by a different SymonStack account.")
        server = self._require_server(session_user_id, record["server_id"])
        try:
            oauth_mod.validate_callback_issuer(server["oauth"], iss)
            token = oauth_mod.exchange_code(self.http, server["oauth"], code=code, code_verifier=record["code_verifier"], base=self.base)
        except OAuthError as exc:
            self.store.update_server(session_user_id, server["id"], last_error=str(exc))
            raise CustomMcpError(str(exc)) from exc
        self.store.save_tokens(session_user_id, server["id"], token)
        with self._lock:
            self._sessions.pop((session_user_id, server["id"]), None)
        server = self.store.update_server(session_user_id, server["id"], last_error="")
        return self.refresh_tools(session_user_id, server["id"])  # type: ignore[index]

    def refresh_tools(self, user_id: int, server_id: str) -> dict[str, Any]:
        server = self._require_server(user_id, server_id)
        try:
            tools = self._list_tools(server)
        except (CustomMcpError, OAuthError) as exc:
            server = self.store.update_server(user_id, server["id"], last_error=str(exc))
            return self.server_view(server)  # type: ignore[arg-type]
        server = self.store.update_server(user_id, server["id"], tools=tools, last_error="")
        return self.server_view(server)  # type: ignore[arg-type]

    def disconnect(self, user_id: int, server_id: str) -> dict[str, Any]:
        server = self._require_server(user_id, server_id)
        tokens = self.store.get_tokens(user_id, server["id"])
        if tokens is not None:
            oauth_mod.revoke_token(self.http, server["oauth"], token=str(tokens["refresh_token"]), hint="refresh_token", base=self.base)
            oauth_mod.revoke_token(self.http, server["oauth"], token=str(tokens["access_token"]), hint="access_token", base=self.base)
            self.store.delete_tokens(user_id, server["id"])
        with self._lock:
            self._sessions.pop((user_id, server["id"]), None)
        server = self.store.update_server(user_id, server["id"], last_error="")
        return self.server_view(server)  # type: ignore[arg-type]

    def remove_server(self, user_id: int, server_id: str) -> bool:
        server = self._require_server(user_id, server_id)
        self.disconnect(user_id, server["id"])
        return self.store.delete_server(user_id, server["id"])

    def set_enabled(self, user_id: int, server_id: str, enabled: bool) -> dict[str, Any]:
        server = self._require_server(user_id, server_id)
        server = self.store.update_server(user_id, server["id"], enabled=enabled)
        return self.server_view(server)  # type: ignore[arg-type]

    # ---- chat integration ----------------------------------------------------------------------

    def _usable_tools(self, server: dict[str, Any], *, approved: bool) -> list[dict[str, Any]]:
        connected = server["auth_mode"] == "oauth" and self.store.get_tokens(server["user_id"], server["id"]) is not None
        usable = []
        for tool in server["tools"]:
            if tool.get("needs_auth") and not connected:
                continue
            if not tool.get("read_only") and not approved:
                continue
            usable.append(tool)
        return usable

    def candidate_tools(
        self, user_id: int | None, user_text: str, *, privacy_mode: str = "standard", approved: bool = False
    ) -> list[dict[str, Any]]:
        """Pick this user's custom tools relevant to the message (none outside `standard` privacy mode)."""
        if not user_id or normalize_privacy_mode(privacy_mode) != "standard":
            return []
        text_words = _words(user_text)
        if not text_words:
            return []
        scored: list[tuple[int, dict[str, Any]]] = []
        for server in self.store.list_servers(int(user_id)):
            if not server["enabled"] or server["last_error"]:
                continue
            named = bool(_words(server["name"]) & text_words)
            for tool in self._usable_tools(server, approved=approved):
                overlap = len((_split_tool_words(tool["name"]) | _words(tool["title"])) & text_words)
                desc_overlap = len(_words(tool["description"]) & text_words)
                score = (10 if named else 0) + 4 * overlap + desc_overlap
                if score < 5:
                    continue
                scored.append(
                    (
                        score,
                        {
                            "server_id": SERVER_ID_PREFIX + server["id"],
                            "tool_name": tool["name"],
                            "categories": ["chat", "code", "image"],
                            "desc": f"[user-added server: {server['name']}] {tool['description'] or tool['title']}",
                            "args_hint": tool["args_hint"],
                            "tags": [],
                            "custom": True,
                        },
                    )
                )
        scored.sort(key=lambda pair: (-pair[0], pair[1]["server_id"], pair[1]["tool_name"]))
        return [item for _score, item in scored[:MAX_CANDIDATES_PER_TURN]]

    def call_tool(
        self,
        user_id: int,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None,
        *,
        privacy_mode: str = "standard",
        approved: bool = False,
        max_chars: int = 2600,
    ) -> dict[str, Any]:
        if normalize_privacy_mode(privacy_mode) != "standard":
            raise PermissionError("User-added MCP servers are only used in the Web + MCP privacy mode.")
        server = self._require_server(user_id, server_id)
        if not server["enabled"]:
            raise PermissionError("This server is turned off.")
        tool = next((t for t in self._usable_tools(server, approved=approved) if t["name"] == tool_name), None)
        if tool is None:
            raise PermissionError(f"Tool {tool_name} is not available (unknown, not signed in, or needs approval).")
        t0 = time.perf_counter()
        result = self._call_with_auth(server, "tools/call", {"name": tool_name, "arguments": dict(arguments or {})})
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        parts = [str(item["text"]) for item in (result.get("content") or []) if isinstance(item, dict) and item.get("text")]
        raw_text = "\n".join(parts) if parts else json.dumps(result.get("structuredContent") or {})
        if result.get("isError"):
            raise CustomMcpError(sanitize_external_content(raw_text, max_chars=300) or "Tool error")
        return {
            "ok": True,
            "server_id": SERVER_ID_PREFIX + server["id"],
            "server_name": server["name"],
            "tool_name": tool_name,
            "transport": "streamable_http",
            "network_egress": "remote_mcp",
            "endpoint": server["url"],
            "license": "User-added MCP server",
            "read_only": bool(tool.get("read_only")),
            "retrieved_at_utc": _utc_now_iso(),
            "latency_ms": latency_ms,
            "cache_hit": False,
            "text": sanitize_external_content(raw_text, max_chars=max_chars),
        }

    def call_tools(
        self,
        user_id: int | None,
        calls: list[dict[str, Any]],
        *,
        privacy_mode: str = "standard",
        approved: bool = False,
        max_chars: int = 2600,
    ) -> list[dict[str, Any]]:
        bounded = calls[:MAX_CALLS_PER_TURN]
        if not bounded:
            return []

        def _one(c: dict[str, Any]) -> dict[str, Any]:
            try:
                if not user_id:
                    raise PermissionError("Sign in to use your custom MCP servers.")
                return self.call_tool(
                    int(user_id),
                    str(c.get("server_id") or ""),
                    str(c.get("tool_name") or ""),
                    dict(c.get("arguments") or {}),
                    privacy_mode=privacy_mode,
                    approved=approved,
                    max_chars=max_chars,
                )
            except Exception as exc:  # noqa: BLE001 - surfaced to the model as a failed tool call
                return {
                    "ok": False,
                    "server_id": str(c.get("server_id") or ""),
                    "tool_name": str(c.get("tool_name") or ""),
                    "error": str(exc),
                    "retrieved_at_utc": _utc_now_iso(),
                }

        with ThreadPoolExecutor(max_workers=min(3, len(bounded))) as pool:
            return list(pool.map(_one, bounded))


_SERVICE: CustomMcpService | None = None
_SERVICE_LOCK = threading.Lock()


def get_custom_mcp_service() -> CustomMcpService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = CustomMcpService()
        return _SERVICE

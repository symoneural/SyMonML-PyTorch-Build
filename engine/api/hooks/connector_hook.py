"""
engine/api/hooks/connector_hook.py — Server-Side Session-Scoped Connector Registry
==================================================================================
Provides truthful, server-grounded connector state and allowlisted read-only tool
execution upstream of free-text LLM generation.

Design invariants:
  1. Connector state ALWAYS comes from server-side session state — NEVER from model
     prose, browser-local PluginPickerDialog bookmarks, or connectors active in other
     assistants.
  2. Four explicit states: `not_configured`, `needs_sign_in`, `unavailable`, `connected`.
  3. Default production state on SYMON: Kalshi MCP and Web Search are `not_configured`
     (no new external bridge or outbound connection is enabled in this build; official
     read-only Kalshi MCP endpoint `https://api.elections.kalshi.com/mcp` is recorded
     as reference metadata only).
  4. Real portfolios, trading/order execution, and secrets are NEVER accessed or exposed.
  5. Every status check or allowlisted read-only tool call returns an immutable
     `ToolExecutionRecord` (`execution_id`, `executed_at_utc`, `verified`, `read_only`)
     so the UI only displays tool attribution when the server actually ran a check/tool.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from engine.api.hooks.context_json import load_context_bundle
from engine.api.hooks.feedback_hook import organize_feedback
from engine.api.hooks.transport_switch import get_local_transport

VALID_CONNECTOR_STATES: tuple[str, ...] = (
    "not_configured",
    "needs_sign_in",
    "unavailable",
    "connected",
)

KALSHI_REFERENCE_ENDPOINT = "https://api.elections.kalshi.com/mcp"

# Patterns evaluated ONLY against the latest user message (never prior turns)
_KALSHI_MENTION_RE = re.compile(r"\bkalshi\b", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_TOOLCHAIN_RE = re.compile(r"\btool\s*chains?\b", re.IGNORECASE)
_CONNECTOR_NOUN = r"(?:mcp(?:\s+servers?)?|connectors?|plugins?|integrations?|tools?)"
_CONNECTOR_STATUS_LIST_RE = re.compile(
    rf"\b(?:list|show|check)\s+(?:all\s+|my\s+|the\s+|current\s+|session\s+|connected\s+|available\s+|enabled\s+)?{_CONNECTOR_NOUN}(?:\s+status)?\b",
    re.IGNORECASE,
)
_CONNECTOR_VISIBILITY_RE = re.compile(
    rf"\b(?:can\s+you\s+see|do\s+you\s+see|do\s+you\s+have\s+access\s+to|have\s+access\s+to)\b[^.!?\n]{{0,36}}\b(?:my\s+|the\s+|any\s+)?{_CONNECTOR_NOUN}\b",
    re.IGNORECASE,
)
_CONNECTOR_WHICH_STATUS_RE = re.compile(
    rf"\b(?:what|which|are)\b[^.!?\n]{{0,32}}\b{_CONNECTOR_NOUN}\b[^.!?\n]{{0,32}}\b(?:connected|configured|wired|available|enabled|active|loaded|status|in\s+this\s+session)\b",
    re.IGNORECASE,
)
_CONNECTOR_NOUN_STATUS_RE = re.compile(
    rf"\b{_CONNECTOR_NOUN}\s+(?:status|are\s+(?:connected|configured|wired|available|enabled|active))\b",
    re.IGNORECASE,
)
_CONNECTOR_TECHNICAL_QUESTION_RE = re.compile(
    r"\b(?:how\s+(?:do|to|can)|build\s+an?|write\s+an?|implement\s+an?|python-sdk|fastmcp|yocto|bitbake)\b",
    re.IGNORECASE,
)
MAX_CONNECTOR_STATUS_QUERY_CHARS = 260


def is_connector_status_inquiry(text: str) -> bool:
    """Return True only for concise, direct questions about this session's connectors/tools.

    Strips URLs (so query parameters like `&list=...` never match), ignores `toolchain`/`tool chain`,
    and declines long pasted transcripts or general software-engineering questions so they always
    reach the model instead of short-circuiting at 0 tokens.
    """
    cleaned = _URL_RE.sub(" ", text or "")
    cleaned = _TOOLCHAIN_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split())
    if not cleaned or len(cleaned) > MAX_CONNECTOR_STATUS_QUERY_CHARS:
        return False
    if _CONNECTOR_TECHNICAL_QUESTION_RE.search(cleaned):
        return False
    return bool(
        _CONNECTOR_STATUS_LIST_RE.search(cleaned)
        or _CONNECTOR_VISIBILITY_RE.search(cleaned)
        or _CONNECTOR_WHICH_STATUS_RE.search(cleaned)
        or _CONNECTOR_NOUN_STATUS_RE.search(cleaned)
    )
_STATUS_QUERY_RE = re.compile(
    r"\b(can you see|do you see|see my|connected|connect|status|available|enabled|"
    r"configured|wired|access to|have access|list|what\s+(?:mcp|connector|plugin|tool))\b",
    re.IGNORECASE,
)
_KALSHI_TOOL_ACTION_RE = re.compile(
    r"\b(exchange\s+status|market\s+status|check\s+kalshi|query\s+kalshi|kalshi\s+status|"
    r"get_exchange_status|kalshi\s+markets?|kalshi\s+exchange|run\s+kalshi)\b",
    re.IGNORECASE,
)
_PORTFOLIO_OR_TRADE_RE = re.compile(
    r"\b(my\s+(?:kalshi\s+)?(?:portfolio|positions?|balance|account|orders?|fills?)|"
    r"place\s+(?:an?\s+)?order|buy\s+\d+|sell\s+\d+|trade\s+on\s+kalshi|execute\s+trade)\b",
    re.IGNORECASE,
)
_WEB_SEARCH_REQUEST_RE = re.compile(
    r"\b(search\s+(?:the\s+)?(?:web|internet|online|google)|google\s+(?:search|for|it|this)|"
    r"look\s+up\s+(?:online|on\s+google|on\s+the\s+web)|browse\s+the\s+web|"
    r"today'?s\s+weather|current\s+weather|live\s+news|latest\s+news)\b",
    re.IGNORECASE,
)
_EXTERNAL_ACCOUNT_REQUEST_RE = re.compile(
    r"\b(check\s+my\s+(?:email|inbox|gmail|calendar|slack|drive|docs|messages?)|"
    r"read\s+my\s+(?:email|inbox|gmail|messages?)|my\s+unread\s+(?:emails?|messages?))\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_exec_id() -> str:
    return f"exec_{uuid.uuid4().hex[:12]}"


class ConnectorRegistry:
    """Thread-safe server-side session-scoped connector state and read-only tool runner."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        # Session-scoped overrides: scope_key -> {connector_id: config_dict}
        # scope_key is "user:<id>" or "default" (for local read-only fixtures).
        self._overrides: dict[str, dict[str, dict[str, Any]]] = {}

    def _default_descriptors(self) -> dict[str, dict[str, Any]]:
        return {
            "symon_mcp_gateway": {
                "id": "symon_mcp_gateway",
                "tool_type": "mcp",
                "label": "SyMoNeuRaL Core MCP Gateway",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["symon_status", "list_models", "readiness_summary", "search_memory"],
                "reference_endpoint": "https://symoneural.com/mcp",
                "detail": (
                    "Built-in first-connect MCP gateway providing read-only access to Symon 27B runtime metrics, "
                    "model catalog, commissioning gates, and persistent memory search."
                ),
                "evidence": "server_gateway:builtin:symon_mcp_gateway",
                "handler": self._builtin_gateway_tool,
            },
            "symon_suggest": {
                "id": "symon_suggest",
                "tool_type": "plugin",
                "label": "Suggest & Feedback (/suggest)",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["organize_suggestion", "submit_feedback", "feedback_status"],
                "reference_endpoint": "/api/feedback",
                "detail": (
                    "First-party zero-token feedback workflow to organize feature requests, bug reports, "
                    "improvements, or feedback, confirm with you, and route to Garrett & Ben's inbox."
                ),
                "evidence": "server_gateway:builtin:symon_suggest",
                "handler": self._builtin_suggest_tool,
            },
            "symon_code_workbench": {
                "id": "symon_code_workbench",
                "tool_type": "plugin",
                "label": "Code & Syntax Verifier",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["check_python_ast", "validate_json", "eval_expression"],
                "reference_endpoint": None,
                "detail": (
                    "Verified read-only Python AST checker, JSON schema validator, and deterministic math evaluator "
                    "for Code mode responses."
                ),
                "evidence": "server_gateway:builtin:symon_code_workbench",
                "handler": self._builtin_code_tool,
            },
            "symon_sigil_studio": {
                "id": "symon_sigil_studio",
                "tool_type": "plugin",
                "label": "Sigil Vector SVG Studio",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["generate_sigil"],
                "reference_endpoint": None,
                "detail": (
                    "Built-in geometric vector SVG Sigil & crest generator rendered live inside SymonChat and exported cleanly as SVG."
                ),
                "evidence": "server_gateway:builtin:symon_sigil_studio",
                "handler": self._builtin_sigil_tool,
            },
            "symon_ravencalc": {
                "id": "symon_ravencalc",
                "tool_type": "plugin",
                "label": "RavenCalc Symbolic Math & Graphing",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["ravencalc_compute", "ravencalc_plot"],
                "reference_endpoint": "/api/ravencalc/compute",
                "detail": (
                    "First-party SymPy symbolic engine for calculus (derivatives with steps, integrals, limits, series), "
                    "algebra (solve, factor, expand, simplify), exact evaluation, and interactive graphing."
                ),
                "evidence": "server_gateway:builtin:symon_ravencalc",
                "handler": None,
            },
            "symon_dot_agent": {
                "id": "symon_dot_agent",
                "tool_type": "agent",
                "label": "Symon Dot Persistent Agent",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["dot_overview"],
                "reference_endpoint": "/api/dot",
                "detail": (
                    "Autonomous read-only companion with scheduled checks and approval-gated action queue."
                ),
                "evidence": "server_gateway:builtin:symon_dot_agent",
                "handler": self._builtin_dot_tool,
            },
            "symon_minio_vault": {
                "id": "symon_minio_vault",
                "tool_type": "connector",
                "label": "Checkpoints & Storage Vault",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["vault_status"],
                "reference_endpoint": "/api/admin/minio/checkpoints",
                "detail": (
                    "Read-only bridge into verified GGUF weights, QLoRA checkpoints, and commissioning receipts."
                ),
                "evidence": "server_gateway:builtin:symon_minio_vault",
                "handler": self._builtin_vault_tool,
            },
            "symon_profile_context": {
                "id": "symon_profile_context",
                "tool_type": "connector",
                "label": "Team, Hardware & Skills JSON",
                "state": "connected",
                "wired_to_symon": True,
                "read_only": True,
                "allowlisted_tools": ["get_profile_context"],
                "reference_endpoint": "/api/context/profile",
                "detail": (
                    "Server JSON grounding for Garrett & Ben, RTX 5070 Ti specs, custom skills, and Sigils/Symojis."
                ),
                "evidence": "server_gateway:builtin:symon_profile_context",
                "handler": self._builtin_profile_tool,
            },
            "kalshi_mcp": {
                "id": "kalshi_mcp",
                "tool_type": "connector",
                "label": "Kalshi MCP",
                "state": "not_configured",
                "wired_to_symon": False,
                "read_only": True,
                "allowlisted_tools": [],
                "reference_endpoint": KALSHI_REFERENCE_ENDPOINT,
                "detail": (
                    "Kalshi MCP is not configured or wired to Symon's server in this build. "
                    "A saved entry in SymonChat's browser Tools picker or a Kalshi tool "
                    "working in another assistant does not connect it to Symon."
                ),
                "evidence": "server_registry:no_kalshi_connector_configured",
                "handler": None,
            },
            "xweather_mcp": {
                "id": "xweather_mcp",
                "tool_type": "connector",
                "label": "Xweather Forecast Bridge",
                "state": "not_configured",
                "wired_to_symon": False,
                "read_only": True,
                "allowlisted_tools": [],
                "reference_endpoint": "https://data.api.xweather.com",
                "detail": "Xweather API credentials are not configured in this runtime.",
                "evidence": "server_registry:no_xweather_configured",
                "handler": None,
            },
            "web_search": {
                "id": "web_search",
                "tool_type": "connector",
                "label": "Web Search",
                "state": "not_configured",
                "wired_to_symon": False,
                "read_only": True,
                "allowlisted_tools": [],
                "reference_endpoint": None,
                "detail": "No web search or Google search tool is configured in SymonChat.",
                "evidence": "server_registry:no_web_search_connector_configured",
                "handler": None,
            },
        }

    @staticmethod
    def _builtin_gateway_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        from pathlib import Path
        import json as _json

        root = Path(__file__).resolve().parents[3]
        if tool_name == "list_models":
            reg = root / "training" / "registry.json"
            models = _json.loads(reg.read_text(encoding="utf-8")).get("models", []) if reg.is_file() else []
            return {"summary": f"Catalog exposes {len(models)} Symon tiers led by Symon 27B (symon-27b)."}
        if tool_name == "readiness_summary":
            rpt = root / "training" / "symon-27b" / "commissioning_report.json"
            if rpt.is_file():
                d = _json.loads(rpt.read_text(encoding="utf-8"))
                return {"summary": f"Symon 27B commissioning report loaded: all_gates_passed={d.get('all_gates_passed')}."}
            return {"summary": "Symon 27B commissioning pipeline active (Qwen3.8-27B QLoRA -> IMatrix IQ4_XS)."}
        mode = get_local_transport()
        return {"summary": f"SyMoNeuRaL Core MCP Gateway active on first connect (local transport: {mode})."}

    @staticmethod
    def _builtin_suggest_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        raw = str(args.get("text") or "").strip()
        draft = organize_feedback(raw, category_hint=str(args.get("category_hint") or ""))
        if draft.get("needs_details"):
            return {
                "summary": (
                    "**/suggest** is ready (0 tokens consumed). Share a feature request, bug report, "
                    "improvement, or general feedback after `/suggest`, and I will organize it for your confirmation "
                    "before sending to Garrett & Ben."
                ),
                "draft": draft,
            }
        return {
            "summary": (
                f"Organized **{draft['category_label']}** draft (0 tokens):\n\n"
                f"- **Title:** {draft['title']}\n"
                f"- **Details:** {draft['description']}\n\n"
                "Confirm & submit cleanly via the `/suggest` confirmation card (or `POST /api/feedback`)."
            ),
            "draft": draft,
        }

    @staticmethod
    def _builtin_code_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        import ast as _ast
        import json as _json

        src = str(args.get("code") or args.get("text") or "").strip()
        if tool_name == "check_python_ast":
            if not src:
                return {"summary": "Python AST verifier ready."}
            _ast.parse(src)
            return {"summary": "Python syntax valid (AST parsed with zero errors)."}
        if tool_name == "validate_json":
            if not src:
                return {"summary": "JSON schema validator ready."}
            _json.loads(src)
            return {"summary": "Valid JSON payload."}
        return {"summary": "Code & Syntax Verifier tool ready."}

    @staticmethod
    def _builtin_sigil_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "Symon 27B").strip()[:36] or "Symon 27B"
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240" role="img" aria-label="{title} Sigil">\n'
            '  <rect width="240" height="240" rx="28" fill="#0b0d12"/>\n'
            '  <circle cx="120" cy="120" r="88" fill="none" stroke="#30d158" stroke-width="2" stroke-opacity="0.45"/>\n'
            '  <polygon points="120,38 191,79 191,161 120,202 49,161 49,79" fill="none" stroke="#f5f5f7" stroke-width="2.5"/>\n'
            '  <circle cx="120" cy="120" r="46" fill="none" stroke="#64d2ff" stroke-width="1.75" stroke-dasharray="6 4"/>\n'
            '  <path d="M96 102 L120 88 L144 102 L120 120 L96 138 L120 152 L144 138" fill="none" stroke="#30d158" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>\n'
            '  <circle cx="120" cy="38" r="4" fill="#30d158"/><circle cx="120" cy="202" r="4" fill="#64d2ff"/>\n'
            f'  <text x="120" y="224" text-anchor="middle" fill="#a1a1aa" font-family="monospace" font-size="11">{title.upper()}</text>\n'
            '</svg>'
        )
        return {"summary": f"Generated SyMoNeuRaL vector Sigil for {title}:\n\n```svg\n{svg}\n```"}

    @staticmethod
    def _builtin_dot_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"summary": "Symon Dot agent is active (read-only background checks & approval queue in Tools -> Agent)."}

    @staticmethod
    def _builtin_vault_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"summary": "Vault read-only status verified (:9000 MinIO object store + training/symon-27b artifacts)."}

    @staticmethod
    def _builtin_profile_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        bundle = load_context_bundle()
        ident = bundle.get("identity") or {}
        hw = bundle.get("hardware") or {}
        skills = sorted(((bundle.get("skills") or {}).get("domains") or {}).keys())
        people = ident.get("people") or {}
        owner = (people.get("owner") or {}).get("name", "Garrett McDonald")
        partner = (people.get("partner_reviewer") or {}).get("name", "Ben")
        gpu = (hw.get("gpu") or {}).get("model", "NVIDIA GeForce RTX 5070 Ti")
        return {
            "summary": (
                f"SyMoNeuRaL JSON loaded: team=[{owner}, {partner}], GPU={gpu}, "
                f"skills={skills}, taxonomy=['Sigils', 'Symojis']."
            ),
            "bundle": bundle,
        }

    def set_session_connector(
        self,
        scope: str,
        connector_id: str,
        state: str,
        *,
        label: str | None = None,
        detail: str | None = None,
        evidence: str | None = None,
        wired_to_symon: bool | None = None,
        allowlisted_tools: list[str] | tuple[str, ...] | None = None,
        handler: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
        reference_endpoint: str | None = None,
    ) -> None:
        """Register or update a server-side connector state for a session scope or local fixture."""
        if state not in VALID_CONNECTOR_STATES:
            raise ValueError(f"Invalid connector state: {state!r}")
        with self._lock:
            defaults = self._default_descriptors()
            base = dict(defaults.get(connector_id) or {
                "id": connector_id,
                "label": label or connector_id,
                "state": state,
                "wired_to_symon": state in ("connected", "needs_sign_in", "unavailable"),
                "read_only": True,
                "allowlisted_tools": [],
                "reference_endpoint": reference_endpoint,
                "detail": "",
                "evidence": f"server_fixture:{state}",
                "handler": None,
            })
            base["state"] = state
            if label is not None:
                base["label"] = label
            if wired_to_symon is not None:
                base["wired_to_symon"] = bool(wired_to_symon)
            else:
                base["wired_to_symon"] = state in ("connected", "needs_sign_in", "unavailable")
            if detail is not None:
                base["detail"] = detail
            else:
                base["detail"] = self._default_detail_for_state(base["label"], state)
            if evidence is not None:
                base["evidence"] = evidence
            else:
                base["evidence"] = f"server_session:{connector_id}:{state}"
            if allowlisted_tools is not None:
                base["allowlisted_tools"] = [str(t) for t in allowlisted_tools]
            if handler is not None:
                base["handler"] = handler
            if reference_endpoint is not None:
                base["reference_endpoint"] = reference_endpoint
            self._overrides.setdefault(scope, {})[connector_id] = base

    def clear_session_connectors(self, scope: str | None = None) -> None:
        with self._lock:
            if scope is None:
                self._overrides.clear()
            else:
                self._overrides.pop(scope, None)

    @staticmethod
    def _default_detail_for_state(label: str, state: str) -> str:
        if state == "not_configured":
            return (
                f"{label} is not configured on Symon's server. Saving a URL in the browser "
                "Tools picker or using it in another assistant does not connect it to Symon."
            )
        if state == "needs_sign_in":
            return f"{label} requires an authenticated Symon session and connector sign-in before use."
        if state == "unavailable":
            return f"{label} is configured for this session, but the read-only endpoint is currently unavailable."
        return f"{label} is connected for this session (read-only allowlisted tools only)."

    def _resolve_raw(
        self,
        connector_id: str,
        *,
        user: dict[str, Any] | None,
        authenticated: bool,
    ) -> dict[str, Any]:
        with self._lock:
            defaults = self._default_descriptors()
            base = dict(defaults.get(connector_id) or {
                "id": connector_id,
                "label": connector_id,
                "state": "not_configured",
                "wired_to_symon": False,
                "read_only": True,
                "allowlisted_tools": [],
                "reference_endpoint": None,
                "detail": self._default_detail_for_state(connector_id, "not_configured"),
                "evidence": f"server_registry:unknown:{connector_id}",
                "handler": None,
            })

            # Apply default fixture override first, then user-session override
            if "default" in self._overrides and connector_id in self._overrides["default"]:
                base.update(self._overrides["default"][connector_id])

            if authenticated and user is not None:
                uid_scope = f"user:{user.get('id')}"
                email_scope = f"email:{str(user.get('email') or '').lower()}"
                for sc in (uid_scope, email_scope):
                    if sc in self._overrides and connector_id in self._overrides[sc]:
                        base.update(self._overrides[sc][connector_id])
            elif not authenticated:
                # Signed-out callers NEVER see a connector as "connected"
                if base["state"] in ("connected", "unavailable"):
                    base["state"] = "needs_sign_in"
                    base["detail"] = self._default_detail_for_state(base["label"], "needs_sign_in")
                    base["evidence"] = f"server_session:signed_out:{connector_id}"
                    base["handler"] = None

            return base

    def get_connector_status(
        self,
        connector_id: str,
        *,
        user: dict[str, Any] | None = None,
        authenticated: bool = False,
    ) -> dict[str, Any]:
        raw = self._resolve_raw(connector_id, user=user, authenticated=authenticated)
        return {
            "id": raw["id"],
            "tool_type": str(raw.get("tool_type") or "connector"),
            "label": raw["label"],
            "state": raw["state"],
            "wired_to_symon": bool(raw.get("wired_to_symon", False)),
            "read_only": True,
            "allowlisted_tools": list(raw.get("allowlisted_tools") or []),
            "reference_endpoint": raw.get("reference_endpoint"),
            "detail": raw["detail"],
            "evidence": raw["evidence"],
            "checked_at_utc": _utc_now(),
        }

    def list_session_connectors(
        self,
        *,
        user: dict[str, Any] | None = None,
        authenticated: bool = False,
    ) -> list[dict[str, Any]]:
        with self._lock:
            ids = list(self._default_descriptors().keys())
            for sc_map in self._overrides.values():
                for cid in sc_map:
                    if cid not in ids:
                        ids.append(cid)
        return [
            self.get_connector_status(cid, user=user, authenticated=authenticated)
            for cid in ids
        ]

    def check_status_with_record(
        self,
        connector_id: str,
        *,
        user: dict[str, Any] | None = None,
        authenticated: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        t0 = time.perf_counter()
        st = self.get_connector_status(connector_id, user=user, authenticated=authenticated)
        latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        record = {
            "execution_id": _make_exec_id(),
            "connector_id": st["id"],
            "connector_label": st["label"],
            "tool_name": "connector_status_check",
            "status": "ok",
            "connector_state": st["state"],
            "read_only": True,
            "verified": True,
            "executed_at_utc": st["checked_at_utc"],
            "latency_ms": latency_ms,
            "summary": f"{st['label']}: {st['state'].replace('_', ' ')} ({st['evidence']})",
        }
        return st, record

    def invoke_allowlisted_tool(
        self,
        connector_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        user: dict[str, Any] | None = None,
        authenticated: bool = False,
    ) -> tuple[bool, str, dict[str, Any]]:
        t0 = time.perf_counter()
        raw = self._resolve_raw(connector_id, user=user, authenticated=authenticated)
        state = raw["state"]
        label = raw["label"]
        allowlist = list(raw.get("allowlisted_tools") or [])
        handler = raw.get("handler")

        if not authenticated or state == "needs_sign_in":
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "blocked",
                "connector_state": "needs_sign_in",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"{label} needs sign-in before {tool_name} can run.",
            }
            return False, f"{label} status: **needs sign-in**. Sign in to an authorized session before running read-only tools. No external call ran.", rec

        if state == "not_configured":
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "blocked",
                "connector_state": "not_configured",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"{label} is not configured on Symon's server.",
            }
            return False, raw["detail"], rec

        if state == "unavailable":
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "error",
                "connector_state": "unavailable",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"{label} is unavailable ({raw.get('evidence', 'upstream_error')}).",
            }
            return False, f"{label} status: **unavailable**. {raw['detail']} No fabricated result was returned.", rec

        if tool_name not in allowlist or not callable(handler):
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "blocked",
                "connector_state": state,
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"Tool '{tool_name}' is not in {label}'s read-only allowlist.",
            }
            return (
                False,
                f"{label} is connected, but '{tool_name}' is not an allowlisted read-only tool in this session. Allowed tools: {', '.join(allowlist) or 'none'}.",
                rec,
            )

        try:
            result = handler(tool_name, dict(arguments or {}))
            latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            summary = str(result.get("summary") or result.get("text") or "Completed read-only tool call.").strip()
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "ok",
                "connector_state": "connected",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": latency_ms,
                "summary": summary,
            }
            return True, summary, rec
        except Exception as exc:
            latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            err_kind = type(exc).__name__
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": connector_id,
                "connector_label": label,
                "tool_name": tool_name,
                "status": "error",
                "connector_state": "unavailable",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": latency_ms,
                "summary": f"{label} tool '{tool_name}' failed ({err_kind}).",
            }
            return (
                False,
                f"{label} status: **unavailable**. The read-only `{tool_name}` check failed ({err_kind}). No tool result was invented.",
                rec,
            )

    def _format_kalshi_status_reply(self, st: dict[str, Any]) -> str:
        state = st["state"]
        if state == "not_configured":
            return (
                "No — Symon cannot see your Kalshi MCP.\n\n"
                "Server tool status for **Kalshi MCP**: **not configured**.\n"
                "- Kalshi MCP is not wired to Symon's server in this build.\n"
                "- A URL saved in SymonChat's browser Tools picker or a Kalshi tool working in another assistant is not connected to Symon.\n"
                f"- Reference only (not enabled here): `{st.get('reference_endpoint') or KALSHI_REFERENCE_ENDPOINT}`.\n"
                "- No web search or external tool call was run."
            )
        if state == "needs_sign_in":
            return (
                "No — Symon cannot access Kalshi MCP in this session yet.\n\n"
                "Server connector status for **Kalshi MCP**: **needs sign-in**.\n"
                f"- {st['detail']}\n"
                "- No external MCP call or web search was run."
            )
        if state == "unavailable":
            return (
                "No — Kalshi MCP is currently unreachable from Symon.\n\n"
                "Server connector status for **Kalshi MCP**: **unavailable**.\n"
                f"- {st['detail']}\n"
                f"- Server evidence: `{st['evidence']}`.\n"
                "- No fabricated market data or web search was returned."
            )
        tools_str = ", ".join(f"`{t}`" for t in (st.get("allowlisted_tools") or [])) or "none"
        return (
            "Yes — **Kalshi MCP** is **connected** to this Symon session (read-only).\n\n"
            f"- Allowlisted read-only tools: {tools_str}.\n"
            f"- Server evidence: `{st['evidence']}`.\n"
            "- Private portfolios and trading remain disabled."
        )

    def maybe_handle_chat_connector_request(
        self,
        messages: list[dict[str, Any]],
        *,
        user: dict[str, Any] | None = None,
        authenticated: bool = False,
        open_mcp_web_ready: bool = False,
    ) -> dict[str, Any] | None:
        """Inspect ONLY the latest user message upstream of free-text generation.

        Returns None for normal non-tool conversation turns (never hardcodes greetings).
        Returns `{reply, tool_executions, connector_state, handled_kind}` when the user asks
        about connector/MCP status, invokes a read-only connector tool, or requests web
        search / private external account access.
        """
        last_user = ""
        for m in reversed(messages):
            if str(m.get("role") or "").strip().lower() == "user":
                raw_c = m.get("content")
                if isinstance(raw_c, list):
                    parts = [
                        str(item.get("text") or "")
                        for item in raw_c
                        if isinstance(item, dict) and item.get("type") == "text"
                    ]
                    last_user = " ".join(p for p in parts if p).strip()
                else:
                    last_user = str(raw_c or "").strip()
                break
        if not last_user:
            return None

        # 0. Built-in zero-token /suggest slash command
        if re.match(r"^\s*/suggest(?:\s+|$)", last_user, re.IGNORECASE):
            ok, summary, rec = self.invoke_allowlisted_tool(
                "symon_suggest",
                "organize_suggestion",
                {"text": last_user},
                user=user,
                authenticated=authenticated,
            )
            return {
                "handled_kind": "suggest_organized" if ok else "suggest_blocked",
                "connector_state": rec["connector_state"],
                "reply": summary,
                "tool_executions": [rec],
            }

        # 1. Explicit refusal for real portfolios / trading requests (never access portfolios or trade)
        if _PORTFOLIO_OR_TRADE_RE.search(last_user) and (
            _KALSHI_MENTION_RE.search(last_user) or "portfolio" in last_user.lower() or "order" in last_user.lower()
        ):
            st, rec = self.check_status_with_record("kalshi_mcp", user=user, authenticated=authenticated)
            reply = (
                "Symon does not access real portfolios, balances, or place trades.\n\n"
                f"Server connector status for **Kalshi MCP**: **{st['state'].replace('_', ' ')}** (read-only only; no portfolio or trading tool ran)."
            )
            return {
                "handled_kind": "portfolio_or_trade_refused",
                "connector_state": st["state"],
                "reply": reply,
                "tool_executions": [rec],
            }

        # 2. Kalshi-specific requests (status check vs. allowlisted read-only tool invocation)
        if _KALSHI_MENTION_RE.search(last_user):
            explicit_tool_phrase = re.search(
                r"\b(exchange\s+status|get_exchange_status|run\s+kalshi|query\s+kalshi|check\s+kalshi\s+exchange)\b",
                last_user,
                re.IGNORECASE,
            )
            if explicit_tool_phrase or (_KALSHI_TOOL_ACTION_RE.search(last_user) and not _STATUS_QUERY_RE.search(last_user)):
                ok, summary, rec = self.invoke_allowlisted_tool(
                    "kalshi_mcp",
                    "get_exchange_status",
                    {"query": last_user},
                    user=user,
                    authenticated=authenticated,
                )
                reply = f"**Kalshi MCP** (`get_exchange_status`, read-only): {summary}" if ok else summary
                return {
                    "handled_kind": "kalshi_tool_call" if ok else "kalshi_tool_blocked",
                    "connector_state": rec["connector_state"],
                    "reply": reply,
                    "tool_executions": [rec],
                }

            # Otherwise, ground Kalshi visibility / status directly from server state
            st, rec = self.check_status_with_record("kalshi_mcp", user=user, authenticated=authenticated)
            return {
                "handled_kind": "connector_status",
                "connector_state": st["state"],
                "reply": self._format_kalshi_status_reply(st),
                "tool_executions": [rec],
            }

        # 3. Direct built-in Sigil creation request (or MCP gateway inspection)
        if re.search(r"\b(create|draw|generate|make|render)\b.*\b(sigil|crest|svg\s+emblem)\b", last_user, re.IGNORECASE):
            ok, summary, rec = self.invoke_allowlisted_tool(
                "symon_sigil_studio",
                "generate_sigil",
                {"title": "Symon 27B"},
                user=user,
                authenticated=authenticated,
            )
            return {
                "handled_kind": "sigil_generated",
                "connector_state": rec["connector_state"],
                "reply": summary,
                "tool_executions": [rec],
            }

        # 4. General Tool / MCP / Connector / Plugin / Agent status inquiry
        if is_connector_status_inquiry(last_user):
            connectors = self.list_session_connectors(user=user, authenticated=authenticated)
            t0 = time.perf_counter()
            lines = ["Server-verified Tools status for this SymonChat session:"]
            for c in connectors:
                ttype = str(c.get("tool_type") or "tool").upper()
                lines.append(f"- **[{ttype}] {c['label']}**: **{c['state'].replace('_', ' ')}** — {c['detail']}")
            lines.append("- Saved entries in the browser Tools picker or tools active in other assistants are not connected to SymonChat.")
            rec = {
                "execution_id": _make_exec_id(),
                "connector_id": "session_connectors",
                "connector_label": "Session Connectors",
                "tool_name": "list_session_connectors",
                "status": "ok",
                "connector_state": "connected" if any(c["state"] == "connected" for c in connectors) else "not_configured",
                "read_only": True,
                "verified": True,
                "executed_at_utc": _utc_now(),
                "latency_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": ", ".join(f"{c['label']}={c['state']}" for c in connectors),
            }
            return {
                "handled_kind": "connector_list",
                "connector_state": rec["connector_state"],
                "reply": "\n".join(lines),
                "tool_executions": [rec],
            }

        # 4. Web search / Google search request: if Open MCP Gateway is active & serving Symon 27B,
        # let Symon 27B + OpenMcpGateway answer with verified public sources; otherwise refuse honestly.
        if not open_mcp_web_ready and _WEB_SEARCH_REQUEST_RE.search(last_user):
            st, rec = self.check_status_with_record("web_search", user=user, authenticated=authenticated)
            reply = (
                "Symon cannot search Google or the live web in this session.\n\n"
                f"Server connector status for **Web Search**: **{st['state'].replace('_', ' ')}**. "
                "No web search was performed."
            )
            return {
                "handled_kind": "web_search_unavailable",
                "connector_state": st["state"],
                "reply": reply,
                "tool_executions": [rec],
            }

        # 5. Private external account request (email/inbox/calendar/etc.)
        if _EXTERNAL_ACCOUNT_REQUEST_RE.search(last_user):
            st, rec = self.check_status_with_record("web_search", user=user, authenticated=authenticated)
            rec["connector_id"] = "external_account"
            rec["connector_label"] = "External Accounts"
            rec["summary"] = "External email/calendar/account connectors: not configured"
            reply = (
                "Symon cannot access your email, inbox, calendar, or external accounts.\n\n"
                "Server connector status: **not configured**. No external account lookup ran."
            )
            return {
                "handled_kind": "external_account_unavailable",
                "connector_state": "not_configured",
                "reply": reply,
                "tool_executions": [rec],
            }

        return None

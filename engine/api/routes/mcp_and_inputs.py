"""Admin model/transport settings, Open MCP Gateway management, and upstream API Input proxy routes."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request

from engine.api.hooks.auth_hook import SETTING_CUSTOMER_CHAT_ENABLED
from engine.api.hooks.transport_switch import get_local_transport, set_local_transport, transport_status
from engine.api.schemas import (
    AdminCustomerChatSwitchRequest,
    AdminModelActivationRequest,
    AdminTransportRequest,
    ApiInputPromptRequest,
    OpenMcpBudgetUpdateRequest,
    OpenMcpServerUpdateRequest,
)

_HF_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/models")
    def admin_list_models(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        """List every Symon model with commissioning enable/disable status and activation audit history."""
        return {
            "ok": True,
            "models": rt._merged_models_with_activations(),
            "audit": rt.auth_hook.list_model_activation_audit(limit=30),
        }

    @router.put("/api/admin/models/{model_id}")
    def admin_set_model_activation(
        model_id: str,
        req: AdminModelActivationRequest,
        admin: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Admin/Owner-only commissioning switch for activating or disabling a Symon model."""
        known = {m["id"] for m in rt.training_hook.discover_models()}
        if model_id not in known:
            raise HTTPException(status_code=404, detail=f"Unknown model_id: {model_id}")
        change = rt.auth_hook.set_model_activation(
            model_id,
            req.enabled,
            actor_user_id=int(admin["id"]),
            actor_email=str(admin.get("email") or ""),
            note=req.note or (f"Commissioned & activated {model_id}" if req.enabled else f"Disabled {model_id}"),
        )
        return {
            "ok": True,
            "change": change,
            "models": rt._merged_models_with_activations(),
            "audit": rt.auth_hook.list_model_activation_audit(limit=30),
        }

    @router.get("/api/admin/settings")
    def admin_list_settings(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        """Returns every known site-wide setting plus recent audit history."""
        return {
            "ok": True,
            "settings": rt.auth_hook.list_settings(),
            "audit": rt.auth_hook.list_settings_audit(limit=20),
            "customer_chat_status": rt._customer_chat_status_payload(),
            "transport": transport_status(),
        }

    @router.get("/api/admin/transport")
    def admin_get_transport(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, **transport_status()}

    @router.put("/api/admin/transport")
    def admin_set_transport(
        req: AdminTransportRequest,
        admin: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Runtime stdio <-> http local transport switch."""
        try:
            prev = get_local_transport()
            doc = set_local_transport(req.mode, updated_by=str(admin.get("email") or "admin"))
            if prev != doc["local_transport"]:
                try:
                    rt.get_stdio_engine().shutdown()
                except Exception:
                    pass
            return {"ok": True, "changed": prev != doc["local_transport"], **transport_status()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/api/admin/settings/customer_chat_enabled")
    def admin_set_customer_chat_enabled(
        req: AdminCustomerChatSwitchRequest,
        admin: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Admin-only toggle for the Customer Chat server-side switch."""
        note = (req.note or "").strip()[:280]
        result = rt.auth_hook.set_setting(
            SETTING_CUSTOMER_CHAT_ENABLED,
            req.enabled,
            actor_user_id=int(admin["id"]),
            actor_email=str(admin.get("email") or ""),
            note=note or ("admin toggled customer chat ON" if req.enabled else "admin toggled customer chat OFF"),
        )
        return {
            "ok": True,
            "change": result,
            "customer_chat_status": rt._customer_chat_status_payload(),
        }

    @router.get("/api/mcp/architecture", dependencies=[Depends(rt.require_admin_auth)])
    def mcp_architecture(
        request: Request,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Return clearly separated MCP Inputs (Symon as Client) vs MCP Outputs (Symon as Server)."""
        stack_root = Path(rt._STACK_ROOT)
        user = rt._extract_session_user(request, symon_session)

        connectors_list = rt.connector_hook.list_session_connectors(user=user, authenticated=True)
        clients_meta_path = stack_root / "bridges/mcp-inputs/clients.json"
        clients_meta = {}
        if clients_meta_path.is_file():
            try:
                clients_meta = json.loads(clients_meta_path.read_text(encoding="utf-8"))
            except Exception:
                clients_meta = {}

        outputs_meta_path = stack_root / "bridges/mcp-outputs/servers.json"
        outputs_meta = {}
        if outputs_meta_path.is_file():
            try:
                outputs_meta = json.loads(outputs_meta_path.read_text(encoding="utf-8"))
            except Exception:
                outputs_meta = {}

        mcp_port_file = stack_root / "bridges/mcp-outputs/symon-mcp/PORT"
        mcp_port = mcp_port_file.read_text(encoding="utf-8").strip() if mcp_port_file.is_file() else "9300"
        explicit_mcp = os.environ.get("MCP_BASE_URL", "").strip()
        local_mode = get_local_transport()

        if local_mode != "http" and not explicit_mcp:
            bridge_health: dict[str, Any] = {"status": "offline", "transport": "stdio"}
            output_tools: list[dict[str, Any]] = []
            try:
                mcp_client = rt.get_symon_mcp_stdio()
                output_tools = mcp_client.list_tools(timeout=5.0)
                bridge_health = {
                    "status": "ok",
                    "service": "bridges/mcp-outputs/symon-mcp",
                    "transport": "stdio",
                    "tool_count": len(output_tools),
                }
            except Exception as exc:
                bridge_health["detail"] = str(exc)
        else:
            mcp_base = (explicit_mcp or f"http://127.0.0.1:{mcp_port}").rstrip("/")
            bridge_health = {"status": "offline", "transport": "http", "url": mcp_base}
            output_tools = []
            try:
                with urllib.request.urlopen(f"{mcp_base}/health", timeout=0.8) as resp:
                    bridge_health = json.loads(resp.read().decode("utf-8"))
                with urllib.request.urlopen(f"{mcp_base}/mcp/tools", timeout=0.8) as resp:
                    output_tools = (json.loads(resp.read().decode("utf-8")).get("tools") or [])
            except Exception as exc:
                bridge_health["detail"] = str(exc)

        return {
            "ok": True,
            "inputs": {
                "role": "Symon as MCP Client (consumes external tools)",
                "directory": "bridges/mcp-inputs/",
                "connectors": connectors_list,
                "catalog": clients_meta.get("clients") or [],
            },
            "outputs": {
                "role": "Symon as MCP Server (exposes Symon tools to clients/IDEs)",
                "directory": "bridges/mcp-outputs/symon-mcp/",
                "port": int(mcp_port) if mcp_port.isdigit() else 9300,
                "health": bridge_health,
                "tools": output_tools,
                "servers": outputs_meta.get("servers") or [],
            },
            "open_mcp": rt.get_open_mcp_gateway().list_registry(include_admin=True),
        }

    @router.get("/api/chat/open-mcp/catalog")
    def chat_open_mcp_catalog(_: dict[str, Any] = Depends(rt._require_session_or_customer_bearer)) -> dict[str, Any]:
        """Return user-visible keyless public Open MCP servers/capabilities (private/admin tools excluded)."""
        reg = rt.get_open_mcp_gateway().list_registry(include_admin=False)
        public_servers = [
            {
                "id": s["id"],
                "name": s["name"],
                "transport": s["transport"],
                "categories": s["categories"],
                "enabled": s["enabled"],
                "license": s["license"],
                "auth_status": s["auth_status"],
                "description": s["description"],
                "health": s["health"],
                "tools_count": len(s.get("allowed_tools") or s.get("discovered_tools") or []),
            }
            for s in reg["servers"]
        ]
        return {"ok": True, "servers": public_servers, "stats": reg["stats"]}

    @router.get("/api/admin/open-mcp/registry", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_open_mcp_registry() -> dict[str, Any]:
        """Return full Open MCP server registry, categories, rate limits, cache metrics, and execution budgets."""
        return rt.get_open_mcp_gateway().list_registry(include_admin=True)

    @router.put("/api/admin/open-mcp/servers/{server_id}", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_open_mcp_update_server(server_id: str, req: OpenMcpServerUpdateRequest) -> dict[str, Any]:
        patch = {k: v for k, v in req.model_dump().items() if v is not None}
        try:
            srv = rt.get_open_mcp_gateway().update_server(server_id, patch)
            return {"ok": True, "server": srv, **rt.get_open_mcp_gateway().list_registry(include_admin=True)}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/admin/open-mcp/servers/{server_id}/probe", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_open_mcp_probe_server(server_id: str) -> dict[str, Any]:
        try:
            res = rt.get_open_mcp_gateway().probe_server(server_id)
            return {**res, "registry": rt.get_open_mcp_gateway().list_registry(include_admin=True)}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.put("/api/admin/open-mcp/budgets", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_open_mcp_update_budgets(req: OpenMcpBudgetUpdateRequest) -> dict[str, Any]:
        patch = {k: v for k, v in req.model_dump().items() if v is not None}
        budgets = rt.get_open_mcp_gateway().update_budgets(patch)
        return {"ok": True, "budgets": budgets}

    @router.post("/api/admin/open-mcp/cache/clear", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_open_mcp_clear_cache() -> dict[str, Any]:
        cleared = rt.get_open_mcp_gateway().clear_cache()
        return {"ok": True, "cleared_entries": cleared}

    @router.get("/api/apis/architecture", dependencies=[Depends(rt.require_admin_auth)])
    def apis_architecture() -> dict[str, Any]:
        """Return clearly separated API Inputs (upstream REST APIs) vs API Outputs (served by Symon)."""
        return {
            "ok": True,
            "inputs": {
                "role": "Symon as HTTP API Client (consumes external REST APIs; secrets from env only)",
                "directory": "engine/api/inputs/",
                "clients": rt.api_input_registry.list_inputs(),
            },
            "outputs": rt.api_output_registry.summary(),
        }

    @router.post("/api/inputs/{client_id}/probe", dependencies=[Depends(rt.require_admin_auth)])
    def probe_api_input(client_id: str) -> dict[str, Any]:
        """Run a live connectivity/readiness probe against an external API Input adapter."""
        try:
            return rt.api_input_registry.probe(client_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/inputs/weather/forecast", dependencies=[Depends(rt.require_admin_auth)])
    def api_input_weather_forecast(
        latitude: float = Query(default=40.7128, ge=-90.0, le=90.0),
        longitude: float = Query(default=-74.0060, ge=-180.0, le=180.0),
    ) -> dict[str, Any]:
        """Live Open-Meteo Weather API Input route."""
        try:
            client = rt.api_input_registry.get("weather_api")
            data = client.get_forecast(latitude=latitude, longitude=longitude)  # type: ignore[attr-defined]
            return {"ok": True, "client_id": "weather_api", "forecast": data}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Weather API error: {exc}") from exc

    @router.get("/api/inputs/kalshi/markets", dependencies=[Depends(rt.require_admin_auth)])
    def api_input_kalshi_markets(
        limit: int = Query(default=10, ge=1, le=50),
        status: str = Query(default="open"),
    ) -> dict[str, Any]:
        """Live read-only Kalshi market feed route (never orders or trades)."""
        try:
            client = rt.api_input_registry.get("kalshi_api")
            ex_status = client.get_exchange_status()  # type: ignore[attr-defined]
            markets = client.list_markets(limit=limit, status=status)  # type: ignore[attr-defined]
            return {"ok": True, "client_id": "kalshi_api", "read_only": True, "exchange": ex_status, "markets": markets}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Kalshi API error: {exc}") from exc

    @router.get("/api/inputs/huggingface/model/{repo_id:path}", dependencies=[Depends(rt.require_admin_auth)])
    def api_input_hf_model(repo_id: str) -> dict[str, Any]:
        """Live read-only HuggingFace Hub model card lookup for commissioning."""
        clean = repo_id.strip("/")
        if not _HF_REPO_RE.match(clean):
            raise HTTPException(status_code=400, detail="repo_id must be '<owner>/<model>'")
        try:
            client = rt.api_input_registry.get("huggingface_api")
            info = client.get_model_info(clean)  # type: ignore[attr-defined]
            return {"ok": True, "client_id": "huggingface_api", "model": info}
        except urllib.error.HTTPError as exc:
            raise HTTPException(status_code=exc.code if exc.code in (400, 404) else 502, detail=f"HuggingFace HTTP {exc.code}") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"HuggingFace API error: {exc}") from exc

    @router.post("/api/inputs/anthropic/messages", dependencies=[Depends(rt.require_admin_auth)])
    def api_input_anthropic_messages(req: ApiInputPromptRequest) -> dict[str, Any]:
        """Admin-only gateway to external Anthropic Messages API (requires ANTHROPIC_API_KEY env)."""
        client = rt.api_input_registry.get("anthropic_api")
        if not client.key_present():
            raise HTTPException(status_code=503, detail="ANTHROPIC_API_KEY is not configured in service environment.")
        try:
            msgs = [{"role": m.role, "content": m.content} for m in req.messages]
            res = client.create_message(msgs, model=req.model or "claude-3-7-sonnet-latest", max_tokens=req.max_tokens)  # type: ignore[attr-defined]
            return {"ok": True, "client_id": "anthropic_api", "response": res}
        except urllib.error.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Anthropic HTTP {exc.code}") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Anthropic API error: {exc}") from exc

    @router.post("/api/inputs/openai/chat", dependencies=[Depends(rt.require_admin_auth)])
    def api_input_openai_chat(req: ApiInputPromptRequest) -> dict[str, Any]:
        """Admin-only gateway to external OpenAI Chat Completions API (requires OPENAI_API_KEY env)."""
        client = rt.api_input_registry.get("openai_api")
        if not client.key_present():
            raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured in service environment.")
        try:
            msgs = [{"role": m.role, "content": m.content} for m in req.messages]
            res = client.chat_completion(msgs, model=req.model or "gpt-4.1-mini", max_tokens=req.max_tokens)  # type: ignore[attr-defined]
            return {"ok": True, "client_id": "openai_api", "response": res}
        except urllib.error.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"OpenAI HTTP {exc.code}") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"OpenAI API error: {exc}") from exc

    return router

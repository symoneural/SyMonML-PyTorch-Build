"""Authenticated FastAPI routes for Swarms AI agent runs persisted in Neon Postgres."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from engine.api.hooks.swarms_runner import SwarmsConfigurationError
from engine.api.hooks.swarms_store import SwarmsStoreConfigError, SwarmsStoreError
from engine.api.schemas import SwarmsRunCreateRequest, SwarmsRunResponse


def build_router(rt: Any) -> APIRouter:
    router = APIRouter(prefix="/api/swarms", tags=["swarms"])
    auth_dep = Depends(rt._require_session_or_customer_bearer)

    @router.post("/runs", response_model=SwarmsRunResponse)
    async def create_swarms_run(
        req: SwarmsRunCreateRequest,
        background_tasks: BackgroundTasks,
        response: Response,
        user: dict[str, Any] = auth_dep,
    ) -> SwarmsRunResponse:
        """Start a Swarms agent run using server-side OpenAI configuration."""
        response.headers["Cache-Control"] = "no-store"
        try:
            run = await rt.swarms_service.start_run(
                owner_user_id=int(user["id"]),
                owner_email=str(user.get("email") or ""),
                task=req.task,
                agent_name=req.agent_name,
                system_prompt=req.system_prompt,
            )
        except SwarmsConfigurationError as exc:
            raise HTTPException(
                status_code=503,
                detail="Swarms agent service is not configured.",
            ) from exc
        except SwarmsStoreConfigError as exc:
            raise HTTPException(
                status_code=503,
                detail="Swarms persistence store is not configured.",
            ) from exc
        except SwarmsStoreError as exc:
            raise HTTPException(
                status_code=503,
                detail="Swarms persistence store is temporarily unavailable.",
            ) from exc

        if req.wait:
            completed = await rt.swarms_service.execute_run_async(
                run_id=run["id"],
                task=req.task,
                agent_name=req.agent_name,
                system_prompt=req.system_prompt,
                agent_description=req.agent_description,
            )
            response.status_code = 200
            return SwarmsRunResponse(ok=True, **(completed or run))

        background_tasks.add_task(
            rt.swarms_service.execute_run_async,
            run_id=run["id"],
            task=req.task,
            agent_name=req.agent_name,
            system_prompt=req.system_prompt,
            agent_description=req.agent_description,
        )
        response.status_code = 202
        return SwarmsRunResponse(ok=True, **run)

    @router.get("/runs/{run_id}", response_model=SwarmsRunResponse)
    async def get_swarms_run(
        run_id: str,
        response: Response,
        user: dict[str, Any] = auth_dep,
    ) -> SwarmsRunResponse:
        """Retrieve a Swarms agent run by ID (enforcing per-user ownership unless admin)."""
        response.headers["Cache-Control"] = "no-store"
        is_admin = str(user.get("role") or "") in ("owner", "admin")
        try:
            run = await rt.swarms_service.get_run(
                run_id,
                owner_user_id=int(user["id"]),
                is_admin=is_admin,
            )
        except SwarmsStoreConfigError as exc:
            raise HTTPException(
                status_code=503,
                detail="Swarms persistence store is not configured.",
            ) from exc
        except SwarmsStoreError as exc:
            raise HTTPException(
                status_code=503,
                detail="Swarms persistence store is temporarily unavailable.",
            ) from exc

        if run is None:
            raise HTTPException(status_code=404, detail="Swarms run not found.")
        return SwarmsRunResponse(ok=True, **run)

    return router

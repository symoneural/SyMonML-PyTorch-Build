"""Symon Dot companion and Owner IDE Bridge / attachment endpoints."""
from __future__ import annotations

import base64
import binascii
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from engine.api.hooks.chat_guard import format_symon_prompt
from engine.api.hooks.ide_hook import IdeWorkspaceLockedError
from engine.api.schemas import (
    DotApprovalDecisionRequest,
    DotCreateTaskRequest,
    DotTaskPatchRequest,
    DotTickRequest,
    DotUpdateRequest,
    IdeAttachmentUploadRequest,
    IdeDispatchRequest,
)


def dot_infer(rt: Any, messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
    backend = rt.CHAT_DEFAULT_BACKEND if rt.CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    if backend == "cpp":
        res = rt.cpp_chat_completion(
            {"messages": messages, "max_tokens": max_tokens, "temperature": 0.25, "top_p": 0.9, "_connector_verified": True}
        )
        msg = (res.get("choices") or [{}])[0].get("message") or {}
        usage = res.get("usage") or {}
        return {
            "content": str(msg.get("content") or ""),
            "prompt_tokens": int(usage.get("prompt_tokens") or 1),
            "completion_tokens": int(usage.get("completion_tokens") or 1),
        }
    prompt_str = format_symon_prompt(messages)
    out = rt.model_hook.generate(prompt_str, max_tokens=max_tokens, temperature=0.25, top_p=0.9)
    return {
        "content": str(out.get("text") or ""),
        "prompt_tokens": int(out.get("prompt_tokens") or 1),
        "completion_tokens": int(out.get("completion_tokens") or 1),
    }


def decode_attachment_base64(raw_b64: str) -> bytes:
    text = (raw_b64 or "").strip()
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1].strip()
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 attachment payload.") from exc


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/dot")
    def dot_overview(user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer)) -> dict[str, Any]:
        snap = rt.dot_hook.get_snapshot(int(user["id"]))
        bal = rt.billing_hook.get_balance(int(user["id"]), user["email"])
        return {
            "ok": True,
            "balance_tokens": bal,
            "customer_chat_enabled": rt._customer_chat_enabled(),
            **snap,
        }

    @router.put("/api/dot")
    def dot_update_profile(
        req: DotUpdateRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        dot = rt.dot_hook.update_dot(
            int(user["id"]),
            name=req.name,
            color=req.color,
            persona=req.persona,
            proactive_enabled=req.proactive_enabled,
            interval_minutes=req.interval_minutes,
        )
        return {"ok": True, "dot": dot}

    @router.post("/api/dot/tasks")
    def dot_add_task(
        req: DotCreateTaskRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        try:
            task = rt.dot_hook.create_task(
                int(user["id"]),
                title=req.title,
                instructions=req.instructions,
                target_url=req.target_url,
                cadence_minutes=req.cadence_minutes,
            )
            return {"ok": True, "task": task}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/api/dot/tasks/{task_id}")
    def dot_patch_task(
        task_id: int,
        req: DotTaskPatchRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        try:
            task = rt.dot_hook.set_task_status(int(user["id"]), task_id, req.status)
            return {"ok": True, "task": task}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/dot/tasks/{task_id}")
    def dot_delete_task(
        task_id: int,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        if not rt.dot_hook.delete_task(int(user["id"]), task_id):
            raise HTTPException(status_code=404, detail="Task not found.")
        return {"ok": True}

    @router.post("/api/dot/approvals/{approval_id}/decide")
    def dot_decide_approval(
        approval_id: int,
        req: DotApprovalDecisionRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        try:
            appr = rt.dot_hook.decide_approval(int(user["id"]), approval_id, req.decision)
            return {"ok": True, "approval": appr}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/dot/tick")
    def dot_manual_tick(
        req: DotTickRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        lock = rt._get_user_chat_lock(int(user["id"]))
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Another Symon Dot or chat request is already running.")
        try:
            res = rt.dot_hook.run_tick(
                user_id=int(user["id"]),
                email=user["email"],
                role=user["role"],
                billing_hook=rt.billing_hook,
                customer_chat_enabled_fn=rt._customer_chat_enabled,
                infer_fn=rt._dot_infer,
                task_id=req.task_id,
                manual_prompt=req.prompt,
            )
            return res
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Symon Dot inference error: {exc}") from exc
        finally:
            lock.release()

    @router.get("/api/admin/ide/status", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_status() -> dict[str, Any]:
        return {
            "ok": True,
            "remote_control": rt.ide_hook.remote_control_status(),
            "workspace_lock": rt.ide_hook.workspace_lock_status(),
            "conversations": rt.ide_hook.list_brain_conversations(limit=15),
            "jobs": rt.ide_hook.list_jobs(limit=20),
            "attachments": rt.ide_hook.list_attachments(limit=20),
        }

    @router.get("/api/admin/ide/attachments", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_attachments(limit: int = Query(default=20, ge=1, le=50)) -> dict[str, Any]:
        return {"ok": True, "attachments": rt.ide_hook.list_attachments(limit=limit)}

    @router.post("/api/admin/ide/attachments", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_upload_attachment(
        req: IdeAttachmentUploadRequest,
        request: Request,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Store an uploaded screenshot, photo, document, or log inside the owner IDE workspace."""
        user = rt._extract_session_user(request, symon_session)
        who = user["email"] if user else "owner-token"
        raw_bytes = decode_attachment_base64(req.data_base64)
        try:
            att = rt.ide_hook.save_attachment(
                filename=req.filename,
                raw_bytes=raw_bytes,
                mime_type=req.mime_type,
                uploaded_by=who,
            )
            return {"ok": True, "attachment": att}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/admin/ide/attachments/{att_id}/download", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_download_attachment(att_id: str) -> FileResponse:
        """Download a stored owner IDE attachment by ID."""
        att = rt.ide_hook.get_attachment(att_id)
        if not att:
            raise HTTPException(status_code=404, detail="Attachment not found.")
        return FileResponse(att["abs_path"], filename=att["filename"], media_type=att["mime_type"])

    @router.delete("/api/admin/ide/attachments/{att_id}", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_delete_attachment(att_id: str) -> dict[str, Any]:
        """Delete an uploaded owner IDE attachment by ID."""
        if not rt.ide_hook.delete_attachment(att_id):
            raise HTTPException(status_code=404, detail="Attachment not found.")
        return {"ok": True, "deleted": att_id}

    @router.get("/api/admin/ide/conversations/{conversation_id}/messages", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_messages(conversation_id: str, limit: int = Query(default=30, ge=1, le=80)) -> dict[str, Any]:
        try:
            msgs = rt.ide_hook.read_transcript(conversation_id, limit=limit)
            return {"ok": True, "conversation_id": conversation_id, "messages": msgs}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/admin/ide/dispatch", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_dispatch(
        req: IdeDispatchRequest,
        request: Request,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        user = rt._extract_session_user(request, symon_session)
        who = user["email"] if user else "owner-token"
        try:
            job = rt.ide_hook.dispatch_prompt(
                prompt=req.prompt,
                conversation_id=req.conversation_id,
                mode=req.mode,
                requested_by=who,
                attachment_ids=req.attachment_ids,
            )
            return {"ok": True, "job": job}
        except IdeWorkspaceLockedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/admin/ide/jobs/{job_id}", dependencies=[Depends(rt.require_admin_auth)])
    def admin_ide_job(job_id: str) -> dict[str, Any]:
        job = rt.ide_hook.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="IDE job not found.")
        return {"ok": True, "job": job}

    return router

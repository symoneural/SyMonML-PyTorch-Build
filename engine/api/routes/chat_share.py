"""Shared SymonChat links: a signed-in owner shares a read-only copy; anyone with the link can read it.

Signed-in endpoints (the owner):
  POST   /api/chat/shares            create a link for a cleaned snapshot of one conversation
  PUT    /api/chat/shares/{id}       replace the snapshot behind an existing link (same link)
  DELETE /api/chat/shares/{id}       stop sharing (the link then returns 404)
  GET    /api/chat/shares            the owner's active links
Public endpoint (no session):
  GET    /api/public/chat-shares/{id}  the snapshot: title, dates, messages. Never the owner.
Public reads are `no-store` (stopping sharing takes effect at once) and `noindex`.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from engine.api.hooks.chat_share_store import ChatShareError, get_chat_share_store

SHARE_PATH = "/share/{id}/"
PUBLIC_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}


class ChatShareRequest(BaseModel):
    title: str = Field(default="", max_length=400)
    messages: list[dict[str, Any]] = Field(default_factory=list)


def _is_admin(user: dict[str, Any]) -> bool:
    return str(user.get("role") or "") in ("owner", "admin")


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    def _with_url(doc: dict[str, Any]) -> dict[str, Any]:
        return {**doc, "url": SHARE_PATH.format(id=doc["id"])}

    def _owner_errors(fn):  # noqa: ANN001, ANN202
        try:
            return fn()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="That shared link doesn't exist or was stopped.") from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Only the person who shared this chat can change it.") from exc
        except ChatShareError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/chat/shares")
    def chat_share_create(req: ChatShareRequest, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        store = get_chat_share_store()
        return _with_url(_owner_errors(lambda: store.create(int(user["id"]), title=req.title, messages=req.messages)))

    @router.put("/api/chat/shares/{share_id}")
    def chat_share_update(
        share_id: str, req: ChatShareRequest, user: dict[str, Any] = Depends(rt.require_logged_in_user)
    ) -> dict[str, Any]:
        store = get_chat_share_store()
        return _with_url(_owner_errors(lambda: store.update(
            share_id, int(user["id"]), title=req.title, messages=req.messages, is_admin=_is_admin(user))))

    @router.delete("/api/chat/shares/{share_id}")
    def chat_share_revoke(share_id: str, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        store = get_chat_share_store()
        _owner_errors(lambda: store.revoke(share_id, int(user["id"]), is_admin=_is_admin(user)))
        return {"ok": True, "id": share_id}

    @router.get("/api/chat/shares")
    def chat_share_list(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return {"shares": [_with_url(s) for s in get_chat_share_store().list_owned(int(user["id"]))]}

    @router.get("/api/public/chat-shares/{share_id}")
    def chat_share_public(share_id: str) -> JSONResponse:
        doc = get_chat_share_store().get_public(share_id)
        if doc is None:
            return JSONResponse({"detail": "This shared chat doesn't exist or is no longer shared."},
                                status_code=404, headers=PUBLIC_HEADERS)
        return JSONResponse(doc, headers=PUBLIC_HEADERS)

    return router

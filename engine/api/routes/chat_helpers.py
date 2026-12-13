"""Shared prompt formatting, caller auth, and atomic billing helpers for chat routes."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import HTTPException, Request

from engine.api.dependencies import CUSTOMER_CHAT_OFF_MESSAGE
from engine.api.hooks.billing_hook import InsufficientTokensError
from engine.api.hooks.chat_guard import format_symon_prompt
from engine.api.schemas import ChatMessage


def content_to_text(content: Any) -> str:
    """Extract plain text from string or multimodal OpenAI message content."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return str(content or "")


def format_messages(messages: list[ChatMessage]) -> str:
    """Format chat messages into the canonical Symon prompt template."""
    return format_symon_prompt([{"role": m.role, "content": content_to_text(m.content)} for m in messages])


def extract_last_user_text(messages: list[ChatMessage]) -> str:
    """Return the most recent user message text, ignoring non-text parts."""
    for msg in reversed(messages):
        if str(msg.role or "").strip().lower() != "user":
            continue
        if isinstance(msg.content, list):
            return " ".join(
                str(it.get("text") or "") for it in msg.content if isinstance(it, dict) and it.get("type") == "text"
            ).strip()
        return str(msg.content or "").strip()
    return ""


def extract_latest_attached_image_url(messages: list[Any]) -> str:
    """Return the latest user-attached image data URL or remote image URL."""
    for msg in reversed(messages):
        content = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
        role = getattr(msg, "role", None) if not isinstance(msg, dict) else msg.get("role")
        if str(role or "").strip().lower() == "user" and isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and str(part.get("type") or "").lower() == "image_url":
                    img = part.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else img
                    if isinstance(url, str) and url.strip():
                        return url.strip()
    return ""


class ChatBillingSession:
    """Manages per-user chat mutex, initial token hold, settlement, and safe release."""

    def __init__(
        self,
        rt: Any,
        *,
        user: dict[str, Any] | None,
        is_free_turn: bool,
        max_tokens: int | None,
        idempotency_key: str,
    ) -> None:
        self.rt = rt
        self.meter_user: dict[str, Any] | None = None
        self.user_lock: threading.Lock | None = None
        self.reservation_id = ""
        self.idempotency_key = idempotency_key or ""
        self.debited = False

        if not is_free_turn and user is not None and user["role"] not in ("owner", "admin"):
            lock = rt._get_user_chat_lock(int(user["id"]))
            lock.acquire()
            self.user_lock = lock
            try:
                hold_budget = max(1, min(int(max_tokens or 128), 256))
                hold_res = rt.billing_hook.reserve_tokens(
                    user_id=user["id"],
                    email=user["email"],
                    tokens=hold_budget,
                    kind="chat_usage",
                    note="chat:hold",
                    idempotency_key=self.idempotency_key,
                    allow_partial=True,
                )
                if hold_res.get("duplicate"):
                    raise HTTPException(
                        status_code=409,
                        detail="Duplicate chat completion request blocked by idempotency_key.",
                    )
                self.reservation_id = str(hold_res["reservation_id"])
                self.meter_user = user
            except InsufficientTokensError:
                lock.release()
                self.user_lock = None
                raise HTTPException(
                    status_code=402,
                    detail="Insufficient SymonChat tokens (balance: 0). Purchase a token pack to continue.",
                ) from None
            except Exception:
                lock.release()
                self.user_lock = None
                raise

    def release_hold_only(self, reason: str) -> None:
        if reason and self.reservation_id:
            try:
                self.rt.billing_hook.release_reservation(reservation_id=self.reservation_id, reason=reason)
            except Exception:
                pass
            self.reservation_id = ""

    def release(self, release_hold_reason: str = "") -> None:
        self.release_hold_only(release_hold_reason)
        if self.user_lock is not None and self.user_lock.locked():
            self.user_lock.release()

    def settle(self, tokens: int, *, note: str) -> int | None:
        if self.debited or self.meter_user is None:
            return None
        if self.reservation_id:
            wallet = self.rt.billing_hook.settle_reservation(
                reservation_id=self.reservation_id,
                actual_tokens=tokens,
                note=note,
            )
            self.reservation_id = ""
        else:
            wallet = self.rt.billing_hook.deduct_tokens(
                user_id=self.meter_user["id"],
                email=self.meter_user["email"],
                tokens=tokens,
                note=note,
                idempotency_key=self.idempotency_key,
            )
        self.debited = True
        return int(wallet["balance_tokens"])


def authenticate_chat_caller(
    rt: Any,
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    """Resolve session/bearer chat identity and enforce customer chat kill-switch."""
    user = rt._extract_session_user(request, symon_session)
    bearer_admin = False
    if user is None and authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN) or (
            rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            bearer_admin = True
        else:
            cust_tok = rt.auth_hook.verify_customer_api_token(provided)
            if cust_tok is not None:
                user = rt.auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if user is None:
                raise HTTPException(status_code=401, detail="Invalid or revoked Bearer token.")

    if user is None and not bearer_admin:
        raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to chat with Symon.")

    is_admin_caller = bearer_admin or (user is not None and user["role"] in ("owner", "admin"))
    if not is_admin_caller and not rt._customer_chat_enabled():
        raise HTTPException(status_code=503, detail=CUSTOMER_CHAT_OFF_MESSAGE)
    return user, is_admin_caller


def studio_usage_from_media(m_out: dict[str, Any], phase1_prompt_tokens: int) -> dict[str, Any]:
    """Build normalized OpenAI-style usage metadata for unified studio media responses."""
    u_out = {
        "prompt_tokens": phase1_prompt_tokens,
        "completion_tokens": 0,
        "total_tokens": m_out["billed_tokens"],
        "billed_tokens": m_out["billed_tokens"],
        "reasoning_multiplier": 1.0,
    }
    if m_out.get("remaining_tokens") is not None:
        u_out["remaining_tokens"] = m_out["remaining_tokens"]
    return u_out

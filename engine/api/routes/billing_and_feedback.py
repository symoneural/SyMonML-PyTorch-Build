"""Commercial billing, Stripe checkout/webhook, customer API tokens, inquiries, and `/suggest` feedback routes."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from engine.api.hooks.feedback_hook import (
    DuplicateFeedbackError,
    FeedbackValidationError,
    RateLimitFeedbackError,
    VALID_CATEGORIES as FEEDBACK_CATEGORIES,
    VALID_STATUSES as FEEDBACK_STATUSES,
    organize_feedback,
)
from engine.api.schemas import (
    AdminFeedbackUpdateRequest,
    AdminGrantTokensRequest,
    CheckoutRequest,
    CommercialInquiryRequest,
    CreateCustomerTokenRequest,
    FeedbackOrganizeRequest,
    FeedbackSubmitRequest,
    VerifyCheckoutRequest,
)


def _resolve_public_origin(request: Request) -> str:
    """Resolve an allow-listed public origin to prevent open redirects in Stripe redirects."""
    allow = [
        o.strip().rstrip("/")
        for o in os.environ.get(
            "SYMON_PUBLIC_ORIGINS",
            "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000",
        ).split(",")
        if o.strip()
    ]
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "127.0.0.1:8000").split(",")[0].strip()
    candidate = f"{proto}://{host}".rstrip("/")
    if candidate in allow:
        return candidate
    return next((o for o in allow if o.startswith("https://")), allow[0] if allow else "https://symoneural.com")


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/billing/tokens")
    def list_customer_tokens(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return {"ok": True, "tokens": rt.auth_hook.list_customer_api_tokens(int(user["id"]))}

    @router.post("/api/billing/tokens")
    def create_customer_token(
        req: CreateCustomerTokenRequest,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        try:
            tok = rt.auth_hook.create_customer_api_token(int(user["id"]), req.label)
            return {"ok": True, "token": tok}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/billing/tokens/{token_id}")
    def delete_customer_token(
        token_id: int,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        revoked = rt.auth_hook.revoke_customer_api_token(int(user["id"]), token_id)
        if not revoked:
            raise HTTPException(status_code=404, detail="API key not found or already revoked.")
        return {"ok": True}

    @router.get("/api/billing/packs")
    def billing_packs() -> dict[str, Any]:
        st = rt.billing_hook.stripe_status()
        return {
            "ok": True,
            "stripe": {k: v for k, v in st.items() if k != "env_file"},
            "packs": rt.billing_hook.list_packs(),
        }

    @router.get("/api/billing/balance")
    def billing_balance(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        unlimited = user["role"] in ("owner", "admin")
        wallet = rt.billing_hook.get_wallet(user["id"], user["email"])
        return {
            "ok": True,
            "unlimited": unlimited,
            "role": user["role"],
            "email": user["email"],
            "balance_tokens": wallet["balance_tokens"],
            "lifetime_purchased": wallet["lifetime_purchased"],
            "lifetime_spent": wallet["lifetime_spent"],
            "subscription": rt.billing_hook.get_active_subscription(user["id"]),
            "ledger": rt.billing_hook.get_ledger(user_id=user["id"], limit=30),
            **rt._active_chat_meta(),
        }

    @router.post("/api/billing/verify-session")
    def billing_verify_session(
        req: VerifyCheckoutRequest,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        try:
            res = rt.billing_hook.verify_and_fulfill_session(req.session_id, expected_user_id=user["id"])
            return {
                **res,
                "ledger": rt.billing_hook.get_ledger(user_id=user["id"], limit=30),
            }
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/api/billing/checkout")
    def billing_checkout(
        req: CheckoutRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        origin = _resolve_public_origin(request)
        try:
            session = rt.billing_hook.create_checkout_session(
                user_id=user["id"],
                email=user["email"],
                pack_id=req.pack_id,
                success_url=f"{origin}/?checkout=success",
                cancel_url=f"{origin}/?checkout=cancelled",
            )
            return {"ok": True, **session}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/api/billing/portal")
    def billing_portal(
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        origin = _resolve_public_origin(request)
        try:
            portal = rt.billing_hook.create_portal_session(user_id=user["id"], return_url=f"{origin}/pricing/")
            return {"ok": True, **portal}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/api/billing/webhook")
    async def billing_webhook(
        request: Request,
        stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    ) -> dict[str, Any]:
        payload = await request.body()
        try:
            return rt.billing_hook.process_webhook_event(payload, stripe_signature)
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/api/admin/billing/summary")
    def admin_billing_summary(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, **rt.billing_hook.admin_summary()}

    @router.get("/api/admin/billing/stripe-readiness")
    def admin_stripe_readiness(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return rt.billing_hook.stripe_readiness_audit()

    @router.post("/api/admin/billing/grant")
    def admin_billing_grant(
        req: AdminGrantTokensRequest,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        users = {u["id"]: u for u in rt.auth_hook.list_users()}
        if req.user_id not in users:
            raise HTTPException(status_code=404, detail=f"User not found: {req.user_id}")
        target = users[req.user_id]
        wallet = rt.billing_hook.credit_tokens(
            user_id=target["id"],
            email=target["email"],
            tokens=req.tokens,
            kind="admin_grant",
            note=req.note,
        )
        return {"ok": True, "wallet": wallet}

    @router.post("/api/commercial/inquiries")
    def create_commercial_inquiry(req: CommercialInquiryRequest) -> dict[str, Any]:
        try:
            inq = rt.billing_hook.create_inquiry(
                name=req.name,
                email=req.email,
                company=req.company,
                tier=req.tier,
                notes=req.notes,
            )
            return {"ok": True, "inquiry": inq}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/admin/commercial/inquiries")
    def admin_list_inquiries(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, "inquiries": rt.billing_hook.list_inquiries()}

    @router.post("/api/feedback/organize")
    def feedback_organize(
        req: FeedbackOrganizeRequest,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        """Organize raw /suggest text into category/title/details for confirmation (0 tokens)."""
        _ = user
        draft = organize_feedback(
            req.text,
            category_hint=req.category_hint,
            conversation_title=req.conversation_title,
        )
        return {"ok": True, "zero_tokens": True, "draft": draft}

    @router.post("/api/feedback")
    def feedback_submit(
        req: FeedbackSubmitRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        """Submit confirmed customer feedback to Ben & Garrett's admin inbox (0 tokens)."""
        xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        client_ip = xff or (request.client.host if request.client else "")
        try:
            item = rt.feedback_hook.submit_feedback(
                user_id=int(user["id"]),
                user_email=str(user.get("email") or ""),
                category=req.category,
                title=req.title,
                description=req.description,
                conversation_consent=bool(req.conversation_consent),
                conversation_id=req.conversation_id,
                conversation_title=req.conversation_title,
                conversation_excerpt=req.conversation_excerpt,
                source=req.source,
                idempotency_key=req.idempotency_key,
                client_ip=client_ip,
            )
            return {"ok": True, "zero_tokens": True, "feedback": item}
        except DuplicateFeedbackError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RateLimitFeedbackError as exc:
            raise HTTPException(
                status_code=429,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc
        except FeedbackValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/feedback/mine")
    def feedback_list_mine(
        limit: int = Query(default=25, ge=1, le=100),
        user: dict[str, Any] = Depends(rt._require_session_or_customer_bearer),
    ) -> dict[str, Any]:
        """List only the authenticated user's submitted feedback and live status (0 tokens)."""
        return {
            "ok": True,
            "items": rt.feedback_hook.list_user_feedback(int(user["id"]), limit=limit),
            "categories": [{"id": k, "label": v} for k, v in FEEDBACK_CATEGORIES.items()],
            "statuses": [{"id": k, "label": v} for k, v in FEEDBACK_STATUSES.items()],
        }

    @router.get("/api/admin/feedback")
    def admin_list_feedback(
        status: str = Query(default=""),
        category: str = Query(default=""),
        q: str = Query(default=""),
        limit: int = Query(default=200, ge=1, le=500),
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Admin-only centralized feedback inbox for Garrett & Ben."""
        data = rt.feedback_hook.list_admin_feedback(status=status, category=category, query=q, limit=limit)
        return {
            "ok": True,
            **data,
            "categories": [{"id": k, "label": v} for k, v in FEEDBACK_CATEGORIES.items()],
            "statuses": [{"id": k, "label": v} for k, v in FEEDBACK_STATUSES.items()],
        }

    @router.patch("/api/admin/feedback/{feedback_id}")
    def admin_update_feedback(
        feedback_id: int,
        req: AdminFeedbackUpdateRequest,
        admin: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Update triage status or internal team note on a customer feedback submission."""
        try:
            item = rt.feedback_hook.update_admin_feedback(
                feedback_id,
                status=req.status,
                admin_note=req.admin_note,
                reviewer_email=str(admin.get("email") or ""),
            )
            return {"ok": True, "feedback": item}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FeedbackValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router

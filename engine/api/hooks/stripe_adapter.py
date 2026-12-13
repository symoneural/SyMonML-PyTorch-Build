"""Pure-stdlib Stripe REST API v1 client, env config loader, and HMAC webhook verifier."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

STRIPE_ENV_FILE = Path(os.environ.get("SYMON_STRIPE_ENV", str(Path.home() / ".config/symon/stripe.env")))
STRIPE_API_VERSION = "2026-11-18.endive"
# Finalized via Stripe Implementation Planner (guide_id: iguide_61VtUaf2ZlWYg0imj41D3FFhxdqYt)
CHECKOUT_INTEGRATION_SHAPE: dict[str, str] = {
    "integration_identifier": "hosted_web_0001",
    "ui_mode": "hosted_page",
    "origin_context": "web",
}
STRIPE_DEFAULT_TAX_CODE = os.environ.get("STRIPE_PRODUCT_TAX_CODE", "txcd_10105001").strip() or "txcd_10105001"
STRIPE_PRICE_LOOKUP_CACHE: dict[str, str] = {}

_ENV_OVERRIDE_KEYS = (
    "STRIPE_API_KEY",
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "STRIPE_PRICE_STARTER",
    "STRIPE_PRICE_PRO",
    "STRIPE_PRICE_POWER",
    "STRIPE_PRICE_PRO_MONTHLY",
    "STRIPE_PRICE_SCHEMA",
    "STRIPE_AUTOMATIC_TAX",
)


def load_stripe_env(env_file: Path | None = None) -> dict[str, str]:
    """Load Stripe keys from process env first, falling back to ~/.config/symon/stripe.env."""
    cfg: dict[str, str] = {}
    path = env_file or STRIPE_ENV_FILE
    if path.is_file():
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    for key in _ENV_OVERRIDE_KEYS:
        if os.environ.get(key):
            cfg[key] = os.environ[key].strip()
    return cfg


def resolve_api_key(cfg: dict[str, str]) -> str:
    """Prefer Restricted API Key (rk_*) over Secret Key (sk_*)."""
    return (cfg.get("STRIPE_API_KEY") or cfg.get("STRIPE_SECRET_KEY") or "").strip()


def stripe_mode(api_key: str) -> str:
    if api_key.startswith(("rk_live_", "sk_live_")):
        return "live"
    if api_key.startswith(("rk_test_", "sk_test_")):
        return "test"
    return "unconfigured"


def verify_stripe_webhook_signature(
    payload: bytes,
    sig_header: str | None,
    webhook_secret: str,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Stripe's `Stripe-Signature: t=...,v1=...` HMAC-SHA256 header."""
    if not sig_header or not webhook_secret:
        return False
    timestamp: int | None = None
    v1_sigs: list[str] = []
    for part in sig_header.split(","):
        if "=" not in part:
            continue
        k, v = part.strip().split("=", 1)
        if k == "t":
            try:
                timestamp = int(v)
            except ValueError:
                return False
        elif k == "v1":
            v1_sigs.append(v)
    if timestamp is None or not v1_sigs:
        return False
    if abs(int(time.time()) - timestamp) > tolerance_seconds:
        return False

    signed_payload = f"{timestamp}.".encode("utf-8") + payload
    expected = hmac.new(webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in v1_sigs)


def stripe_request_json(
    method: str,
    url: str,
    *,
    api_key: str,
    form: dict[str, str] | None = None,
    timeout: int = 20,
    error_prefix: str = "Stripe API error",
) -> dict[str, Any]:
    """Execute one authenticated request against Stripe REST API v1."""
    auth_b64 = base64.b64encode(f"{api_key}:".encode("utf-8")).decode("ascii")
    headers: dict[str, str] = {
        "Authorization": f"Basic {auth_b64}",
        "Stripe-Version": STRIPE_API_VERSION,
    }
    data: bytes | None = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{error_prefix} ({exc.code}): {err_body[:300]}") from exc


def resolve_stripe_price_id(cfg: dict[str, str], api_key: str, pack: dict[str, Any]) -> str:
    """Resolve explicit env price_id, active lookup_key via Stripe API, or live fallback."""
    use_v2 = cfg.get("STRIPE_PRICE_SCHEMA") == "v2" or pack.get("billing_mode") == "subscription"
    configured = cfg.get(pack["price_env"], "").strip() if use_v2 else ""
    if configured:
        return configured
    lookup_key = str(pack.get("lookup_key") or "").strip()
    mode_tag = "live" if api_key.startswith(("rk_live_", "sk_live_")) else "test"
    if lookup_key:
        cache_key = f"{mode_tag}:{lookup_key}"
        if cache_key in STRIPE_PRICE_LOOKUP_CACHE:
            return STRIPE_PRICE_LOOKUP_CACHE[cache_key]
        try:
            q = urllib.parse.urlencode([("lookup_keys[]", lookup_key), ("active", "true"), ("limit", "1")])
            pdata = stripe_request_json(
                "GET",
                f"https://api.stripe.com/v1/prices?{q}",
                api_key=api_key,
                timeout=8,
            )
            items = pdata.get("data") or []
            if items and items[0].get("id"):
                pid = str(items[0]["id"])
                STRIPE_PRICE_LOOKUP_CACHE[cache_key] = pid
                return pid
        except Exception:
            pass
    if mode_tag == "live" and pack.get("live_price_id"):
        return str(pack["live_price_id"])
    return ""


def build_stripe_status(cfg: dict[str, str], *, env_file: Path) -> dict[str, Any]:
    key = resolve_api_key(cfg)
    wh = cfg.get("STRIPE_WEBHOOK_SECRET", "")
    return {
        "configured": bool(key),
        "key_kind": "restricted" if key.startswith("rk_") else ("secret" if key.startswith("sk_") else "none"),
        "api_version": STRIPE_API_VERSION,
        "webhook_configured": bool(wh),
        "mode": stripe_mode(key),
        "env_file": str(env_file),
    }


def build_stripe_readiness_audit(
    cfg: dict[str, str],
    st: dict[str, Any],
    token_packs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Return concrete production Stripe live-switch readiness status and blockers."""
    public_origins = [
        o.strip()
        for o in os.environ.get(
            "SYMON_PUBLIC_ORIGINS",
            "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000",
        ).split(",")
        if o.strip()
    ]
    https_origin_pinned = any(o.startswith("https://") for o in public_origins) and "*" not in public_origins
    v2_prices = cfg.get("STRIPE_PRICE_SCHEMA") == "v2" and all(cfg.get(p["price_env"]) for p in token_packs.values())
    auto_tax = cfg.get("STRIPE_AUTOMATIC_TAX") == "1"
    blockers: list[str] = []
    if st["mode"] != "live":
        blockers.append("STRIPE_API_KEY is currently in test/sandbox mode (needs rk_live_... restricted key).")
    if not st["webhook_configured"]:
        blockers.append("STRIPE_WEBHOOK_SECRET missing (needs live webhook endpoint signing secret whsec_...).")
    if not https_origin_pinned:
        blockers.append("SYMON_PUBLIC_ORIGINS must explicitly pin https://symoneural.com without wildcards.")
    return {
        "ok": True,
        "ready_for_live": len(blockers) == 0,
        "mode": st["mode"],
        "key_kind": st["key_kind"],
        "webhook_configured": st["webhook_configured"],
        "price_schema_v2_configured": v2_prices,
        "dynamic_price_data_fallback": not v2_prices,
        "automatic_tax_enabled": auto_tax,
        "https_origin_pinned": https_origin_pinned,
        "refund_dispute_clawback_supported": True,
        "blocking_prerequisites": blockers,
        "recommended_checklist": [
            "Complete Stripe business verification, payout bank account, and statement descriptor (SYMONEURAL).",
            "Create a live webhook destination in Stripe Dashboard pointing to https://symoneural.com/api/billing/webhook for checkout.session.completed, checkout.session.async_payment_succeeded, charge.refunded, and charge.dispute.created.",
            "Run `bash ~/SymonStack/engine/api/stripe_setup.sh --live` (or set STRIPE_API_KEY=rk_live_... + STRIPE_WEBHOOK_SECRET=whsec_... in ~/.config/symon/stripe.env chmod 600).",
            "Enable Stripe Tax registrations + set STRIPE_AUTOMATIC_TAX=1 once tax nexus is configured.",
            "Publish public /terms/ and /privacy/ pages linked from checkout/footer and execute one real $9 Starter live smoke purchase + refund test.",
        ],
    }


def create_checkout_session_remote(
    *,
    cfg: dict[str, str],
    api_key: str,
    user_id: int,
    email: str,
    pack: dict[str, Any],
    prior_cust_id: str,
    success_url: str,
    cancel_url: str,
) -> dict[str, Any]:
    """Create a Stripe Hosted Checkout Session using the pinned integration shape."""
    billing_mode = str(pack.get("billing_mode") or "one_time")
    is_sub = billing_mode == "subscription"

    final_success_url = success_url
    if "{CHECKOUT_SESSION_ID}" not in final_success_url:
        sep = "&" if "?" in final_success_url else "?"
        final_success_url = f"{final_success_url}{sep}session_id={{CHECKOUT_SESSION_ID}}"

    # Omit payment_method_types so Stripe Dynamic Payment Methods work automatically
    form: dict[str, str] = {
        "mode": "subscription" if is_sub else "payment",
        **CHECKOUT_INTEGRATION_SHAPE,
        "success_url": final_success_url,
        "cancel_url": cancel_url,
        "client_reference_id": str(user_id),
        "metadata[user_id]": str(user_id),
        "metadata[email]": email,
        "metadata[pack_id]": pack["id"],
        "metadata[tokens]": str(pack["tokens"]),
        "metadata[billing_mode]": billing_mode,
        "line_items[0][quantity]": "1",
    }
    if prior_cust_id:
        form["customer"] = prior_cust_id
    else:
        form["customer_email"] = email

    if is_sub:
        form["subscription_data[metadata][user_id]"] = str(user_id)
        form["subscription_data[metadata][email]"] = email
        form["subscription_data[metadata][pack_id]"] = pack["id"]
        form["subscription_data[metadata][tokens]"] = str(pack["tokens"])

    configured_price = resolve_stripe_price_id(cfg, api_key, pack)
    if configured_price:
        form["line_items[0][price]"] = configured_price
    else:
        form["line_items[0][price_data][currency]"] = "usd"
        form["line_items[0][price_data][unit_amount]"] = str(pack["price_cents"])
        form["line_items[0][price_data][product_data][name]"] = (
            f"SyMoNeuRaL {pack['name']} ({pack['tokens']:,} tokens{'/mo' if is_sub else ''})"
        )
        form["line_items[0][price_data][product_data][description]"] = pack["description"]
        form["line_items[0][price_data][product_data][tax_code]"] = (
            cfg.get("STRIPE_PRODUCT_TAX_CODE") or STRIPE_DEFAULT_TAX_CODE
        )
        if is_sub:
            form["line_items[0][price_data][recurring][interval]"] = str(pack.get("interval") or "month")
            form["line_items[0][price_data][tax_behavior]"] = "exclusive"
    if cfg.get("STRIPE_AUTOMATIC_TAX") == "1":
        form["automatic_tax[enabled]"] = "true"

    data = stripe_request_json(
        "POST",
        "https://api.stripe.com/v1/checkout/sessions",
        api_key=api_key,
        form=form,
        timeout=20,
    )
    return {
        "session_id": data["id"],
        "checkout_url": data["url"],
        "pack": pack["id"],
        "tokens": pack["tokens"],
        "billing_mode": billing_mode,
        "mode": "live" if stripe_mode(api_key) == "live" else "test",
    }


def create_portal_session_remote(*, api_key: str, customer_id: str, return_url: str) -> dict[str, Any]:
    return stripe_request_json(
        "POST",
        "https://api.stripe.com/v1/billing_portal/sessions",
        api_key=api_key,
        form={"customer": customer_id, "return_url": return_url},
        timeout=20,
        error_prefix="Stripe Billing Portal error",
    )


def fetch_checkout_session_remote(*, api_key: str, session_id: str) -> dict[str, Any]:
    return stripe_request_json(
        "GET",
        f"https://api.stripe.com/v1/checkout/sessions/{session_id}",
        api_key=api_key,
        timeout=20,
    )

"""
engine/api/hooks/billing_hook.py — Pure-Stdlib Stripe Checkout, Webhook & Token Ledger Hook
===========================================================================================
Zero third-party SDK bloat: talks directly to Stripe REST API v1 via HTTPS, verifies
`Stripe-Signature` webhooks with HMAC-SHA256 + timestamp replay protection, and tracks
every customer's token balance atomically in SQLite (`engine/api/data/symon_billing.sqlite3`).

Token Packs (Commercial Pricing):
  - starter : $9.00  ->   350,000 tokens  ($25.71 / 1M)
  - pro     : $24.00 -> 1,200,000 tokens  ($20.00 / 1M)
  - power   : $59.00 -> 3,500,000 tokens  ($16.86 / 1M)

Environment / Secrets (stored outside git in ~/.config/symon/stripe.env):
  - STRIPE_API_KEY          (Recommended: Restricted API Key rk_test_... / rk_live_..., falls back to STRIPE_SECRET_KEY)
  - STRIPE_WEBHOOK_SECRET   (whsec_... from `stripe listen` or Stripe Dashboard)
  - STRIPE_PRICE_SCHEMA     (set to "v2" when STRIPE_PRICE_* reflect $9/$24/$59 packs)
  - STRIPE_PRICE_STARTER    (optional price_... from `stripe_setup.sh`)
  - STRIPE_PRICE_PRO        (optional price_... from `stripe_setup.sh`)
  - STRIPE_PRICE_POWER      (optional price_... from `stripe_setup.sh`)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

class InsufficientTokensError(Exception):
    """Raised cleanly when a wallet lacks enough available tokens for atomic reservation."""

    def __init__(self, balance: int, required: int) -> None:
        self.balance = int(balance)
        self.required = int(required)
        super().__init__(f"Insufficient tokens (balance={self.balance}, required={self.required})")


API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
BILLING_DB_PATH = Path(os.environ.get("SYMON_BILLING_DB", str(API_DATA_DIR / "symon_billing.sqlite3")))
STRIPE_ENV_FILE = Path(os.environ.get("SYMON_STRIPE_ENV", str(Path.home() / ".config/symon/stripe.env")))
STRIPE_API_VERSION = "2026-11-18.endive"
# Finalized via Stripe Implementation Planner (guide_id: iguide_61VtUaf2ZlWYg0imj41D3FFhxdqYt)
CHECKOUT_INTEGRATION_SHAPE: dict[str, str] = {
    "integration_identifier": "hosted_web_0001",
    "ui_mode": "hosted_page",
    "origin_context": "web",
}

STANDARD_IMAGE_TOKENS = 500
HD_IMAGE_TOKENS = 750
ULTRA_TOKEN_MULTIPLIER = 1.5
STRIPE_DEFAULT_TAX_CODE = os.environ.get("STRIPE_PRODUCT_TAX_CODE", "txcd_10105001").strip() or "txcd_10105001"

TOKEN_PACKS: dict[str, dict[str, Any]] = {
    "starter": {
        "id": "starter",
        "name": "Starter",
        "price_cents": 900,
        "price_display": "$9",
        "tokens": 350_000,
        "billing_mode": "one_time",
        "interval": "",
        "rate_display": "$25.71 / 1M",
        "price_env": "STRIPE_PRICE_STARTER",
        "description": "350,000 SymonChat tokens (one-time purchase).",
    },
    "pro": {
        "id": "pro",
        "name": "Pro",
        "price_cents": 2400,
        "price_display": "$24",
        "tokens": 1_200_000,
        "billing_mode": "one_time",
        "interval": "",
        "rate_display": "$20.00 / 1M",
        "price_env": "STRIPE_PRICE_PRO",
        "description": "1,200,000 SymonChat tokens (one-time purchase).",
    },
    "power": {
        "id": "power",
        "name": "Studio",
        "price_cents": 5900,
        "price_display": "$59",
        "tokens": 3_500_000,
        "billing_mode": "one_time",
        "interval": "",
        "rate_display": "$16.86 / 1M",
        "price_env": "STRIPE_PRICE_POWER",
        "description": "3,500,000 SymonChat tokens (one-time purchase).",
    },
    "pro_monthly": {
        "id": "pro_monthly",
        "name": "Pro Monthly",
        "price_cents": 1900,
        "price_display": "$19/mo",
        "tokens": 900_000,
        "billing_mode": "subscription",
        "interval": "month",
        "rate_display": "$21.11 / 1M",
        "price_env": "STRIPE_PRICE_PRO_MONTHLY",
        "lookup_key": "symon_pro_monthly_v2",
        "live_price_id": "price_1Um385DFRnzx8wxjMlEtuFPe",
        "description": "900,000 SymonChat tokens/mo recurring subscription.",
    },
}

_STRIPE_PRICE_LOOKUP_CACHE: dict[str, str] = {}


def image_token_cost(size: int = 768, steps: int = 10) -> int:
    """Meter CUDA diffusion renders proportionally to GPU time + disc-swap cost."""
    return HD_IMAGE_TOKENS if (int(size or 768) > 768 or int(steps or 10) > 12) else STANDARD_IMAGE_TOKENS


def apply_reasoning_multiplier(
    raw_tokens: int,
    *,
    reasoning_enabled: bool | None = None,
    reasoning_effort: str | None = None,
) -> tuple[int, float]:
    """Apply 1.5x billing weight for Ultra reasoning lanes due to GPU occupancy."""
    raw = max(1, int(raw_tokens))
    effort = str(reasoning_effort or "").strip().lower()
    if reasoning_enabled is not False and effort in ("ultra", "xhigh"):
        return max(1, int(round(raw * ULTRA_TOKEN_MULTIPLIER))), ULTRA_TOKEN_MULTIPLIER
    return raw, 1.0


def _load_stripe_env() -> dict[str, str]:
    """Load Stripe keys from process env first, falling back to ~/.config/symon/stripe.env."""
    cfg: dict[str, str] = {}
    if STRIPE_ENV_FILE.is_file():
        for raw in STRIPE_ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    for key in (
        "STRIPE_API_KEY",
        "STRIPE_SECRET_KEY",
        "STRIPE_WEBHOOK_SECRET",
        "STRIPE_PRICE_STARTER",
        "STRIPE_PRICE_PRO",
        "STRIPE_PRICE_POWER",
        "STRIPE_PRICE_PRO_MONTHLY",
        "STRIPE_PRICE_SCHEMA",
        "STRIPE_AUTOMATIC_TAX",
    ):
        if os.environ.get(key):
            cfg[key] = os.environ[key].strip()
    return cfg


def _resolve_api_key(cfg: dict[str, str]) -> str:
    """Prefer Restricted API Key (rk_*) over Secret Key (sk_*)."""
    return (cfg.get("STRIPE_API_KEY") or cfg.get("STRIPE_SECRET_KEY") or "").strip()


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


class BillingLedgerHook:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or BILLING_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def _tx(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._tx() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS token_wallets (
                    user_id INTEGER PRIMARY KEY,
                    email TEXT NOT NULL DEFAULT '',
                    balance_tokens INTEGER NOT NULL DEFAULT 0,
                    lifetime_purchased INTEGER NOT NULL DEFAULT 0,
                    lifetime_spent INTEGER NOT NULL DEFAULT 0,
                    updated_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS token_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    delta_tokens INTEGER NOT NULL,
                    balance_after INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    pack_id TEXT DEFAULT '',
                    amount_cents INTEGER DEFAULT 0,
                    stripe_ref TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    created_utc TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_ledger_purchase_ref
                ON token_ledger(stripe_ref)
                WHERE kind = 'purchase' AND stripe_ref != '';

                CREATE TABLE IF NOT EXISTS stripe_events (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT DEFAULT '',
                    event_type TEXT NOT NULL,
                    processed_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS commercial_inquiries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    company TEXT DEFAULT '',
                    tier TEXT DEFAULT 'Private AI Appliance',
                    notes TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    created_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_ledger_user_id
                    ON token_ledger(user_id, created_utc DESC);

                CREATE INDEX IF NOT EXISTS idx_stripe_events_session_id
                    ON stripe_events(session_id);

                CREATE TABLE IF NOT EXISTS token_reservations (
                    reservation_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    reserved_tokens INTEGER NOT NULL,
                    actual_tokens INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'held',
                    kind TEXT NOT NULL DEFAULT 'chat_usage',
                    idempotency_key TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    expires_epoch REAL NOT NULL,
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_reservations_user_idem
                    ON token_reservations(user_id, idempotency_key)
                    WHERE idempotency_key != '';

                CREATE TABLE IF NOT EXISTS user_subscriptions (
                    subscription_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    stripe_customer_id TEXT NOT NULL DEFAULT '',
                    pack_id TEXT NOT NULL DEFAULT 'pro_monthly',
                    status TEXT NOT NULL DEFAULT 'active',
                    cancel_at_period_end INTEGER NOT NULL DEFAULT 0,
                    current_period_end TEXT NOT NULL DEFAULT '',
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_subs_user
                    ON user_subscriptions(user_id, updated_utc DESC);
                CREATE INDEX IF NOT EXISTS idx_subs_cust
                    ON user_subscriptions(stripe_customer_id);
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(token_ledger)").fetchall()}
            if "idempotency_key" not in cols:
                conn.execute("ALTER TABLE token_ledger ADD COLUMN idempotency_key TEXT DEFAULT ''")
            if "payment_intent" not in cols:
                conn.execute("ALTER TABLE token_ledger ADD COLUMN payment_intent TEXT NOT NULL DEFAULT ''")
            ev_cols = {r[1] for r in conn.execute("PRAGMA table_info(stripe_events)").fetchall()}
            if "payment_intent" not in ev_cols:
                conn.execute("ALTER TABLE stripe_events ADD COLUMN payment_intent TEXT NOT NULL DEFAULT ''")
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_ledger_usage_idem
                    ON token_ledger(user_id, idempotency_key)
                    WHERE idempotency_key != '';
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_pi ON token_ledger(payment_intent);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_stripe_events_pi ON stripe_events(payment_intent);")
            conn.commit()

    def stripe_status(self) -> dict[str, Any]:
        cfg = _load_stripe_env()
        key = _resolve_api_key(cfg)
        wh = cfg.get("STRIPE_WEBHOOK_SECRET", "")
        if key.startswith(("rk_live_", "sk_live_")):
            mode = "live"
        elif key.startswith(("rk_test_", "sk_test_")):
            mode = "test"
        else:
            mode = "unconfigured"
        return {
            "configured": bool(key),
            "key_kind": "restricted" if key.startswith("rk_") else ("secret" if key.startswith("sk_") else "none"),
            "api_version": STRIPE_API_VERSION,
            "webhook_configured": bool(wh),
            "mode": mode,
            "env_file": str(STRIPE_ENV_FILE),
        }

    def stripe_readiness_audit(self) -> dict[str, Any]:
        """Return concrete production Stripe live-switch readiness status and blockers."""
        cfg = _load_stripe_env()
        st = self.stripe_status()
        public_origins = [
            o.strip()
            for o in os.environ.get(
                "SYMON_PUBLIC_ORIGINS",
                "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000",
            ).split(",")
            if o.strip()
        ]
        https_origin_pinned = any(o.startswith("https://") for o in public_origins) and "*" not in public_origins
        v2_prices = cfg.get("STRIPE_PRICE_SCHEMA") == "v2" and all(cfg.get(p["price_env"]) for p in TOKEN_PACKS.values())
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

    def list_packs(self) -> list[dict[str, Any]]:
        cfg = _load_stripe_env()
        st = self.stripe_status()
        use_v2_ids = cfg.get("STRIPE_PRICE_SCHEMA") == "v2"
        out = []
        for p in TOKEN_PACKS.values():
            has_price = bool(
                (use_v2_ids and cfg.get(p["price_env"]))
                or (st["mode"] == "live" and p.get("live_price_id"))
            )
            out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "price_cents": p["price_cents"],
                    "price_display": p["price_display"],
                    "tokens": p["tokens"],
                    "billing_mode": p.get("billing_mode", "one_time"),
                    "interval": p.get("interval", ""),
                    "rate_display": p.get("rate_display", ""),
                    "description": p["description"],
                    "stripe_price_configured": has_price,
                }
            )
        return out

    def get_active_subscription(self, user_id: int) -> dict[str, Any] | None:
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT * FROM user_subscriptions
                WHERE user_id = ?
                ORDER BY
                    CASE WHEN status IN ('active', 'trialing', 'past_due') THEN 0 ELSE 1 END,
                    updated_utc DESC
                LIMIT 1
                """,
                (int(user_id),),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            rec["cancel_at_period_end"] = bool(rec.get("cancel_at_period_end"))
            rec["active"] = str(rec.get("status") or "").lower() in ("active", "trialing")
            return rec

    def _resolve_stripe_price_id(self, cfg: dict[str, str], api_key: str, pack: dict[str, Any]) -> str:
        use_v2 = cfg.get("STRIPE_PRICE_SCHEMA") == "v2" or pack.get("billing_mode") == "subscription"
        configured = cfg.get(pack["price_env"], "").strip() if use_v2 else ""
        if configured:
            return configured
        lookup_key = str(pack.get("lookup_key") or "").strip()
        mode_tag = "live" if api_key.startswith(("rk_live_", "sk_live_")) else "test"
        if lookup_key:
            cache_key = f"{mode_tag}:{lookup_key}"
            if cache_key in _STRIPE_PRICE_LOOKUP_CACHE:
                return _STRIPE_PRICE_LOOKUP_CACHE[cache_key]
            try:
                auth_b64 = base64.b64encode(f"{api_key}:".encode("utf-8")).decode("ascii")
                q = urllib.parse.urlencode([("lookup_keys[]", lookup_key), ("active", "true"), ("limit", "1")])
                req = urllib.request.Request(
                    f"https://api.stripe.com/v1/prices?{q}",
                    headers={"Authorization": f"Basic {auth_b64}", "Stripe-Version": STRIPE_API_VERSION},
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    pdata = json.loads(resp.read().decode("utf-8"))
                    items = pdata.get("data") or []
                    if items and items[0].get("id"):
                        pid = str(items[0]["id"])
                        _STRIPE_PRICE_LOOKUP_CACHE[cache_key] = pid
                        return pid
            except Exception:
                pass
        if mode_tag == "live" and pack.get("live_price_id"):
            return str(pack["live_price_id"])
        return ""

    def get_wallet(self, user_id: int, email: str = "") -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO token_wallets
                        (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                    VALUES (?, ?, 0, 0, 0, ?)
                    """,
                    (user_id, email, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            return dict(row)

    def get_balance(self, user_id: int, email: str = "") -> int:
        return int(self.get_wallet(user_id, email)["balance_tokens"])

    def credit_tokens(
        self,
        *,
        user_id: int,
        email: str,
        tokens: int,
        kind: str = "purchase",
        pack_id: str = "",
        amount_cents: int = 0,
        stripe_ref: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        if tokens <= 0:
            raise ValueError("Credit tokens must be > 0.")
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT OR IGNORE INTO token_wallets
                    (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                VALUES (?, ?, 0, 0, 0, ?)
                """,
                (user_id, email, now),
            )
            conn.execute(
                """
                UPDATE token_wallets
                SET email = COALESCE(NULLIF(?, ''), email),
                    balance_tokens = balance_tokens + ?,
                    lifetime_purchased = lifetime_purchased + ?,
                    updated_utc = ?
                WHERE user_id = ?
                """,
                (email, int(tokens), int(tokens) if kind == "purchase" else 0, now, user_id),
            )
            row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            new_bal = int(row["balance_tokens"])
            conn.execute(
                """
                INSERT INTO token_ledger
                    (user_id, email, delta_tokens, balance_after, kind, pack_id, amount_cents, stripe_ref, note, created_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, row["email"], int(tokens), new_bal, kind, pack_id, int(amount_cents), stripe_ref, note, now),
            )
            conn.commit()
            return dict(row)

    def _expire_stale_holds_locked(self, conn: sqlite3.Connection) -> int:
        now_ep = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        stale = conn.execute(
            """
            SELECT reservation_id, user_id, reserved_tokens
            FROM token_reservations
            WHERE status = 'held' AND expires_epoch <= ?
            """,
            (now_ep,),
        ).fetchall()
        for r in stale:
            conn.execute(
                """
                UPDATE token_wallets
                SET balance_tokens = balance_tokens + ?, updated_utc = ?
                WHERE user_id = ?
                """,
                (int(r["reserved_tokens"]), now_iso, int(r["user_id"])),
            )
            conn.execute(
                """
                UPDATE token_reservations
                SET status = 'expired_refunded', updated_utc = ?
                WHERE reservation_id = ?
                """,
                (now_iso, r["reservation_id"]),
            )
        return len(stale)

    def reserve_tokens(
        self,
        *,
        user_id: int,
        email: str,
        tokens: int,
        kind: str = "chat_usage",
        note: str = "",
        idempotency_key: str = "",
        allow_partial: bool = False,
        ttl_sec: int = 900,
    ) -> dict[str, Any]:
        """Atomically verify & lock tokens BEFORE running GPU inference or image generation."""
        req_tok = max(1, int(tokens))
        idem = (idempotency_key or "").strip()[:120]
        now_iso = datetime.now(timezone.utc).isoformat()
        exp_ep = time.time() + max(60, int(ttl_sec))
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT OR IGNORE INTO token_wallets
                    (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                VALUES (?, ?, 0, 0, 0, ?)
                """,
                (user_id, email, now_iso),
            )
            self._expire_stale_holds_locked(conn)
            if idem:
                prev = conn.execute(
                    "SELECT * FROM token_reservations WHERE user_id = ? AND idempotency_key = ?",
                    (user_id, idem),
                ).fetchone()
                if prev is not None:
                    w_row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
                    conn.commit()
                    return {
                        **dict(prev),
                        "held_tokens": int(prev["reserved_tokens"]),
                        "balance_after_hold": int(w_row["balance_tokens"]),
                        "duplicate": True,
                    }

            row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            cur_bal = int(row["balance_tokens"])
            if cur_bal <= 0 or (not allow_partial and cur_bal < req_tok):
                conn.commit()
                raise InsufficientTokensError(cur_bal, req_tok)
            hold = min(cur_bal, req_tok) if allow_partial else req_tok
            new_bal = cur_bal - hold
            rid = f"res_{uuid.uuid4().hex[:14]}"
            conn.execute(
                """
                UPDATE token_wallets
                SET email = COALESCE(NULLIF(?, ''), email),
                    balance_tokens = ?,
                    updated_utc = ?
                WHERE user_id = ?
                """,
                (email, new_bal, now_iso, user_id),
            )
            conn.execute(
                """
                INSERT INTO token_reservations
                    (reservation_id, user_id, email, reserved_tokens, actual_tokens, status, kind, idempotency_key, note, expires_epoch, created_utc, updated_utc)
                VALUES (?, ?, ?, ?, 0, 'held', ?, ?, ?, ?, ?, ?)
                """,
                (rid, user_id, row["email"], hold, kind, idem, note, exp_ep, now_iso, now_iso),
            )
            conn.commit()
            return {
                "reservation_id": rid,
                "user_id": user_id,
                "held_tokens": hold,
                "balance_after_hold": new_bal,
                "status": "held",
                "duplicate": False,
            }

    def settle_reservation(
        self,
        *,
        reservation_id: str,
        actual_tokens: int,
        note: str = "",
    ) -> dict[str, Any]:
        """Settle a held token reservation into ONE immutable net ledger entry, refunding any surplus."""
        spend = max(1, int(actual_tokens))
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            res = conn.execute(
                "SELECT * FROM token_reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if res is None:
                raise KeyError(f"Unknown reservation {reservation_id}")
            uid = int(res["user_id"])
            if res["status"] != "held":
                w_row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
                conn.commit()
                return dict(w_row)

            w_row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
            cur_bal = int(w_row["balance_tokens"])
            held = int(res["reserved_tokens"])
            if spend <= held:
                refund = held - spend
                new_bal = cur_bal + refund
                final_spend = spend
            else:
                extra = min(cur_bal, spend - held)
                new_bal = cur_bal - extra
                final_spend = held + extra

            conn.execute(
                """
                UPDATE token_wallets
                SET balance_tokens = ?,
                    lifetime_spent = lifetime_spent + ?,
                    updated_utc = ?
                WHERE user_id = ?
                """,
                (new_bal, final_spend, now_iso, uid),
            )
            conn.execute(
                """
                INSERT INTO token_ledger
                    (user_id, email, delta_tokens, balance_after, kind, idempotency_key, note, created_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uid,
                    w_row["email"],
                    -final_spend,
                    new_bal,
                    res["kind"] or "chat_usage",
                    res["idempotency_key"] or "",
                    note or res["note"] or "symonchat",
                    now_iso,
                ),
            )
            conn.execute(
                """
                UPDATE token_reservations
                SET actual_tokens = ?, status = 'settled', note = COALESCE(NULLIF(?, ''), note), updated_utc = ?
                WHERE reservation_id = ?
                """,
                (final_spend, note, now_iso, reservation_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
            return dict(updated)

    def release_reservation(self, *, reservation_id: str, reason: str = "aborted") -> dict[str, Any]:
        """Refund a held token reservation completely when GPU work fails before producing output."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            res = conn.execute(
                "SELECT * FROM token_reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if res is None:
                return {"ok": False, "reason": "not_found"}
            uid = int(res["user_id"])
            if res["status"] != "held":
                w_row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
                conn.commit()
                return dict(w_row)

            held = int(res["reserved_tokens"])
            conn.execute(
                """
                UPDATE token_wallets
                SET balance_tokens = balance_tokens + ?, updated_utc = ?
                WHERE user_id = ?
                """,
                (held, now_iso, uid),
            )
            conn.execute(
                """
                UPDATE token_reservations
                SET status = 'released', note = ?, updated_utc = ?
                WHERE reservation_id = ?
                """,
                (f"released:{reason}"[:160], now_iso, reservation_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
            return dict(updated)

    def deduct_tokens(
        self,
        *,
        user_id: int,
        email: str,
        tokens: int,
        note: str = "symonchat",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        spend = max(1, int(tokens))
        idem = (idempotency_key or "").strip()[:120]
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT OR IGNORE INTO token_wallets
                    (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                VALUES (?, ?, 0, 0, 0, ?)
                """,
                (user_id, email, now),
            )
            if idem:
                existing = conn.execute(
                    "SELECT 1 FROM token_ledger WHERE user_id = ? AND idempotency_key = ?",
                    (user_id, idem),
                ).fetchone()
                if existing is not None:
                    updated = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
                    conn.commit()
                    return dict(updated)
            row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            cur_bal = int(row["balance_tokens"])
            new_bal = max(0, cur_bal - spend)
            actual_delta = new_bal - cur_bal
            actual_spend = -actual_delta
            conn.execute(
                """
                UPDATE token_wallets
                SET email = COALESCE(NULLIF(?, ''), email),
                    balance_tokens = ?,
                    lifetime_spent = lifetime_spent + ?,
                    updated_utc = ?
                WHERE user_id = ?
                """,
                (email, new_bal, actual_spend, now, user_id),
            )
            conn.execute(
                """
                INSERT INTO token_ledger
                    (user_id, email, delta_tokens, balance_after, kind, idempotency_key, note, created_utc)
                VALUES (?, ?, ?, ?, 'chat_usage', ?, ?, ?)
                """,
                (user_id, row["email"], actual_delta, new_bal, idem, note, now),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
            return dict(updated)

    def get_ledger(self, user_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(int(limit), 200))
        with self._tx() as conn:
            if user_id is not None:
                rows = conn.execute(
                    "SELECT * FROM token_ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                    (user_id, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM token_ledger ORDER BY id DESC LIMIT ?",
                    (lim,),
                ).fetchall()
            return [dict(r) for r in rows]

    def admin_summary(self) -> dict[str, Any]:
        with self._tx() as conn:
            wallets = [
                dict(r)
                for r in conn.execute("SELECT * FROM token_wallets ORDER BY updated_utc DESC").fetchall()
            ]
            totals = conn.execute(
                """
                SELECT
                    COALESCE(SUM(amount_cents), 0) AS revenue_cents,
                    COALESCE(SUM(CASE WHEN kind='purchase' THEN delta_tokens ELSE 0 END), 0) AS tokens_sold,
                    COALESCE(SUM(CASE WHEN kind='chat_usage' THEN -delta_tokens ELSE 0 END), 0) AS tokens_consumed
                FROM token_ledger
                """
            ).fetchone()
            inq_count = conn.execute("SELECT COUNT(*) AS cnt FROM commercial_inquiries").fetchone()["cnt"]
        rev_usd = round(int(totals["revenue_cents"]) / 100.0, 2)
        hw_target_usd = 3000.0
        return {
            "stripe": self.stripe_status(),
            "packs": self.list_packs(),
            "revenue_usd": rev_usd,
            "tokens_sold": int(totals["tokens_sold"]),
            "tokens_consumed": int(totals["tokens_consumed"]),
            "wallets": wallets,
            "recent_ledger": self.get_ledger(user_id=None, limit=40),
            "inquiries_count": int(inq_count),
            "hardware_goal": {
                "target_usd": hw_target_usd,
                "progress_pct": round(min(100.0, (rev_usd / hw_target_usd) * 100.0), 2),
                "label": "Dedicated Inference Server Fund (RTX PRO / Dual-GPU Node)",
                "founder_compute_contribution": True,
            },
        }

    def create_inquiry(
        self,
        *,
        name: str,
        email: str,
        company: str = "",
        tier: str = "Private AI Appliance ($500–$2,500)",
        notes: str = "",
    ) -> dict[str, Any]:
        """Store a B2B commercial inquiry for private SymonStack hardware/software setup."""
        clean_name = (name or "").strip()[:120]
        clean_email = (email or "").strip()[:160]
        if not clean_name or "@" not in clean_email:
            raise ValueError("Valid name and email are required.")
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO commercial_inquiries (name, email, company, tier, notes, status, created_utc)
                VALUES (?, ?, ?, ?, ?, 'new', ?)
                """,
                (
                    clean_name,
                    clean_email,
                    (company or "").strip()[:120],
                    (tier or "").strip()[:120] or "Private AI Appliance",
                    (notes or "").strip()[:1500],
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM commercial_inquiries WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_inquiries(self, limit: int = 50) -> list[dict[str, Any]]:
        """List B2B commercial inquiries newest-first (owner/admin only)."""
        lim = max(1, min(int(limit), 200))
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM commercial_inquiries ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Stripe API v1 Checkout Session Creation ---
    def create_checkout_session(
        self,
        *,
        user_id: int,
        email: str,
        pack_id: str,
        success_url: str,
        cancel_url: str,
    ) -> dict[str, Any]:
        if pack_id not in TOKEN_PACKS:
            raise ValueError(f"Unknown token pack: {pack_id}")
        pack = TOKEN_PACKS[pack_id]
        billing_mode = str(pack.get("billing_mode") or "one_time")
        is_sub = billing_mode == "subscription"
        if is_sub:
            existing_sub = self.get_active_subscription(user_id)
            if existing_sub and existing_sub.get("active"):
                raise ValueError(
                    "Pro Monthly is already active on this account. Use Manage Subscription to cancel or update billing."
                )
        cfg = _load_stripe_env()
        api_key = _resolve_api_key(cfg)
        if not api_key:
            raise RuntimeError(
                "Stripe is not configured on this server yet. Run `bash ~/SymonStack/engine/api/stripe_setup.sh` first."
            )

        # Ensure Stripe substitutes the real Checkout Session ID on redirect so client reconciliation is atomic
        final_success_url = success_url
        if "{CHECKOUT_SESSION_ID}" not in final_success_url:
            sep = "&" if "?" in final_success_url else "?"
            final_success_url = f"{final_success_url}{sep}session_id={{CHECKOUT_SESSION_ID}}"

        prior_cust_id = ""
        with self._tx() as conn:
            row = conn.execute(
                "SELECT stripe_customer_id FROM user_subscriptions WHERE user_id = ? AND stripe_customer_id != '' ORDER BY updated_utc DESC LIMIT 1",
                (int(user_id),),
            ).fetchone()
            if row:
                prior_cust_id = str(row["stripe_customer_id"] or "")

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

        configured_price = self._resolve_stripe_price_id(cfg, api_key, pack)
        if configured_price:
            form["line_items[0][price]"] = configured_price
        else:
            form["line_items[0][price_data][currency]"] = "usd"
            form["line_items[0][price_data][unit_amount]"] = str(pack["price_cents"])
            form["line_items[0][price_data][product_data][name]"] = f"SyMoNeuRaL {pack['name']} ({pack['tokens']:,} tokens{'/mo' if is_sub else ''})"
            form["line_items[0][price_data][product_data][description]"] = pack["description"]
            form["line_items[0][price_data][product_data][tax_code]"] = (
                cfg.get("STRIPE_PRODUCT_TAX_CODE") or STRIPE_DEFAULT_TAX_CODE
            )
            if is_sub:
                form["line_items[0][price_data][recurring][interval]"] = str(pack.get("interval") or "month")
                form["line_items[0][price_data][tax_behavior]"] = "exclusive"
        if cfg.get("STRIPE_AUTOMATIC_TAX") == "1":
            form["automatic_tax[enabled]"] = "true"

        encoded = urllib.parse.urlencode(form).encode("utf-8")
        auth_b64 = base64.b64encode(f"{api_key}:".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            "https://api.stripe.com/v1/checkout/sessions",
            data=encoded,
            headers={
                "Authorization": f"Basic {auth_b64}",
                "Stripe-Version": STRIPE_API_VERSION,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Stripe API error ({exc.code}): {err_body[:300]}") from exc

        return {
            "session_id": data["id"],
            "checkout_url": data["url"],
            "pack": pack["id"],
            "tokens": pack["tokens"],
            "billing_mode": billing_mode,
            "mode": "live" if api_key.startswith(("rk_live_", "sk_live_")) else "test",
        }

    def create_portal_session(self, *, user_id: int, return_url: str) -> dict[str, Any]:
        sub = self.get_active_subscription(user_id)
        cust_id = str((sub or {}).get("stripe_customer_id") or "").strip()
        if not cust_id:
            raise ValueError("No active Stripe subscription customer found for this account.")
        cfg = _load_stripe_env()
        api_key = _resolve_api_key(cfg)
        if not api_key:
            raise RuntimeError("Stripe is not configured on this server.")
        encoded = urllib.parse.urlencode({"customer": cust_id, "return_url": return_url}).encode("utf-8")
        auth_b64 = base64.b64encode(f"{api_key}:".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            "https://api.stripe.com/v1/billing_portal/sessions",
            data=encoded,
            headers={
                "Authorization": f"Basic {auth_b64}",
                "Stripe-Version": STRIPE_API_VERSION,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Stripe Billing Portal error ({exc.code}): {err_body[:300]}") from exc
        return {"portal_url": data["url"], "subscription_id": sub["subscription_id"]}

    # --- Atomic Single-Transaction Stripe Checkout Fulfillment (Webhook + Redirect Reconcile) ---
    @staticmethod
    def _epoch_iso(ts: Any) -> str:
        try:
            n = int(ts or 0)
            if n > 0:
                return datetime.fromtimestamp(n, tz=timezone.utc).isoformat()
        except Exception:
            pass
        return ""

    def _upsert_subscription_tx(
        self,
        conn: sqlite3.Connection,
        *,
        subscription_id: str,
        user_id: int,
        email: str = "",
        stripe_customer_id: str = "",
        pack_id: str = "pro_monthly",
        status: str = "active",
        cancel_at_period_end: bool = False,
        current_period_end: str = "",
        now: str,
    ) -> None:
        if not subscription_id or user_id <= 0:
            return
        conn.execute(
            """
            INSERT INTO user_subscriptions
                (subscription_id, user_id, email, stripe_customer_id, pack_id, status, cancel_at_period_end, current_period_end, created_utc, updated_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(subscription_id) DO UPDATE SET
                user_id = COALESCE(NULLIF(excluded.user_id, 0), user_subscriptions.user_id),
                email = COALESCE(NULLIF(excluded.email, ''), user_subscriptions.email),
                stripe_customer_id = COALESCE(NULLIF(excluded.stripe_customer_id, ''), user_subscriptions.stripe_customer_id),
                pack_id = COALESCE(NULLIF(excluded.pack_id, ''), user_subscriptions.pack_id),
                status = excluded.status,
                cancel_at_period_end = excluded.cancel_at_period_end,
                current_period_end = COALESCE(NULLIF(excluded.current_period_end, ''), user_subscriptions.current_period_end),
                updated_utc = excluded.updated_utc
            """,
            (
                subscription_id,
                int(user_id),
                email,
                stripe_customer_id,
                pack_id or "pro_monthly",
                status,
                1 if cancel_at_period_end else 0,
                current_period_end,
                now,
                now,
            ),
        )

    def fulfill_checkout_session_object(
        self,
        obj: dict[str, Any],
        *,
        event_id: str = "",
        event_type: str = "checkout.session.completed",
    ) -> dict[str, Any]:
        session_id = str(obj.get("id") or "").strip()
        invoice_id = str(obj.get("invoice") or "").strip()
        sub_id = str(obj.get("subscription") or "").strip()
        cust_id = str(obj.get("customer") or "").strip()
        pi_id = str(obj.get("payment_intent") or "").strip()
        # Use invoice_id as the canonical purchase reference whenever a subscription Checkout generates an invoice,
        # preventing double-credit when checkout.session.completed, verify-session, and initial invoice.paid all fire.
        stripe_ref = (invoice_id if (sub_id and invoice_id) else session_id) or event_id
        now = datetime.now(timezone.utc).isoformat()
        payment_status = str(obj.get("payment_status") or "").strip().lower()
        is_paid_event = event_type in (
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
            "checkout.session.verify",
        )

        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                seen = conn.execute("SELECT event_id FROM stripe_events WHERE event_id = ?", (event_id,)).fetchone()
                if seen:
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "session_id": session_id, "credited": None}

            dedup_refs = [r for r in dict.fromkeys([stripe_ref, session_id, invoice_id]) if r]
            if dedup_refs and is_paid_event:
                placeholders = ",".join("?" for _ in dedup_refs)
                fulfilled = conn.execute(
                    f"SELECT 1 FROM token_ledger WHERE kind = 'purchase' AND stripe_ref IN ({placeholders})",
                    dedup_refs,
                ).fetchone()
                if fulfilled:
                    if sub_id:
                        meta = obj.get("metadata") or {}
                        self._upsert_subscription_tx(
                            conn,
                            subscription_id=sub_id,
                            user_id=int(meta.get("user_id") or obj.get("client_reference_id") or 0),
                            email=str(meta.get("email") or obj.get("customer_email") or ""),
                            stripe_customer_id=cust_id,
                            pack_id=str(meta.get("pack_id") or "pro_monthly"),
                            status="active",
                            now=now,
                        )
                    if event_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                            (event_id, session_id, event_type, now, pi_id),
                        )
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "session_id": session_id, "credited": None}

            credited: dict[str, Any] | None = None
            if is_paid_event and payment_status and payment_status != "unpaid":
                meta = obj.get("metadata") or {}
                user_id = int(meta.get("user_id") or obj.get("client_reference_id") or 0)
                email = str(meta.get("email") or obj.get("customer_email") or "")
                pack_id = str(meta.get("pack_id") or ("pro_monthly" if sub_id else ""))
                tokens = int(meta.get("tokens") or (TOKEN_PACKS.get(pack_id, {}).get("tokens", 0)))
                amount_cents = int(obj.get("amount_total") or TOKEN_PACKS.get(pack_id, {}).get("price_cents", 0))
                if sub_id and user_id > 0:
                    self._upsert_subscription_tx(
                        conn,
                        subscription_id=sub_id,
                        user_id=user_id,
                        email=email,
                        stripe_customer_id=cust_id,
                        pack_id=pack_id or "pro_monthly",
                        status="active",
                        now=now,
                    )
                if user_id > 0 and tokens > 0:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO token_wallets
                            (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                        VALUES (?, ?, 0, 0, 0, ?)
                        """,
                        (user_id, email, now),
                    )
                    conn.execute(
                        """
                        UPDATE token_wallets
                        SET email = COALESCE(NULLIF(?, ''), email),
                            balance_tokens = balance_tokens + ?,
                            lifetime_purchased = lifetime_purchased + ?,
                            updated_utc = ?
                        WHERE user_id = ?
                        """,
                        (email, tokens, tokens, now, user_id),
                    )
                    row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
                    new_bal = int(row["balance_tokens"])
                    conn.execute(
                        """
                        INSERT INTO token_ledger
                            (user_id, email, delta_tokens, balance_after, kind, pack_id, amount_cents, stripe_ref, payment_intent, note, created_utc)
                        VALUES (?, ?, ?, ?, 'purchase', ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            user_id,
                            row["email"],
                            tokens,
                            new_bal,
                            pack_id,
                            amount_cents,
                            stripe_ref,
                            pi_id,
                            f"Stripe Checkout {pack_id or 'pack'} ({session_id or invoice_id or event_id})",
                            now,
                        ),
                    )
                    credited = dict(row)

            if event_id:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (event_id, session_id, event_type, now, pi_id),
                )
            conn.commit()

        return {
            "ok": True,
            "duplicate": False,
            "event_id": event_id,
            "event_type": event_type,
            "session_id": session_id,
            "payment_status": payment_status,
            "credited": credited,
        }

    def verify_and_fulfill_session(self, session_id: str, *, expected_user_id: int) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        if not sid.startswith("cs_") or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in sid):
            raise ValueError("Invalid Stripe Checkout session id.")
        cfg = _load_stripe_env()
        api_key = _resolve_api_key(cfg)
        if not api_key:
            raise RuntimeError("Stripe is not configured on this server.")

        auth_b64 = base64.b64encode(f"{api_key}:".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            f"https://api.stripe.com/v1/checkout/sessions/{sid}",
            headers={
                "Authorization": f"Basic {auth_b64}",
                "Stripe-Version": STRIPE_API_VERSION,
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Stripe API error ({exc.code}): {err_body[:300]}") from exc

        meta = data.get("metadata") or {}
        owner_id = int(meta.get("user_id") or data.get("client_reference_id") or 0)
        if owner_id != int(expected_user_id):
            raise PermissionError("Checkout session does not belong to the signed-in account.")

        res = self.fulfill_checkout_session_object(data, event_id="", event_type="checkout.session.verify")
        paid = str(data.get("payment_status") or "").lower() not in ("", "unpaid")
        wallet = self.get_wallet(expected_user_id)
        return {
            "ok": True,
            "session_id": sid,
            "payment_status": data.get("payment_status") or "",
            "paid": paid,
            "duplicate": bool(res.get("duplicate")),
            "credited": res.get("credited"),
            "wallet": wallet,
        }

    def _fulfill_invoice_paid(self, obj: dict[str, Any], *, event_id: str) -> dict[str, Any]:
        """Credit monthly subscription tokens on `invoice.paid` cleanly without duplicating Checkout credits."""
        invoice_id = str(obj.get("id") or "").strip()
        pi_id = str(obj.get("payment_intent") or "").strip()
        cust_id = str(obj.get("customer") or "").strip()
        parent_sub = ((obj.get("parent") or {}).get("subscription_details") or {})
        sub_details = obj.get("subscription_details") or {}
        sub_id = str(obj.get("subscription") or parent_sub.get("subscription") or "").strip()
        lines = ((obj.get("lines") or {}).get("data") or [])
        line0_meta = (lines[0].get("metadata") if lines and isinstance(lines[0], dict) else {}) or {}
        meta = {**(obj.get("metadata") or {}), **line0_meta, **(sub_details.get("metadata") or {}), **(parent_sub.get("metadata") or {})}
        now = datetime.now(timezone.utc).isoformat()
        period_end = ""
        if lines and isinstance(lines[0], dict):
            period_end = self._epoch_iso(((lines[0].get("period") or {}).get("end")))

        paid_flag = obj.get("paid") is True or str(obj.get("status") or "").lower() == "paid"
        stripe_ref = invoice_id or event_id

        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                seen = conn.execute("SELECT event_id FROM stripe_events WHERE event_id = ?", (event_id,)).fetchone()
                if seen:
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "invoice_id": invoice_id, "credited": None}

            # Resolve customer & subscription ownership from DB object-graph first, then metadata fallback.
            sub_row = None
            if sub_id:
                sub_row = conn.execute("SELECT * FROM user_subscriptions WHERE subscription_id = ?", (sub_id,)).fetchone()
            if sub_row is None and cust_id:
                sub_row = conn.execute("SELECT * FROM user_subscriptions WHERE stripe_customer_id = ? ORDER BY updated_utc DESC LIMIT 1", (cust_id,)).fetchone()

            user_id = int((sub_row["user_id"] if sub_row else 0) or meta.get("user_id") or 0)
            email = str((sub_row["email"] if sub_row else "") or meta.get("email") or obj.get("customer_email") or "")
            pack_id = str((sub_row["pack_id"] if sub_row else "") or meta.get("pack_id") or "pro_monthly")
            pack_def = TOKEN_PACKS.get(pack_id) or TOKEN_PACKS["pro_monthly"]
            tokens = int(meta.get("tokens") or pack_def.get("tokens", 900_000))
            amount_cents = int(obj.get("amount_paid") or obj.get("amount_due") or pack_def.get("price_cents", 1900))

            if stripe_ref:
                dup = conn.execute(
                    "SELECT 1 FROM token_ledger WHERE kind = 'purchase' AND stripe_ref = ?",
                    (stripe_ref,),
                ).fetchone()
                if dup:
                    if sub_id and user_id > 0:
                        self._upsert_subscription_tx(
                            conn,
                            subscription_id=sub_id,
                            user_id=user_id,
                            email=email,
                            stripe_customer_id=cust_id,
                            pack_id=pack_id,
                            status="active",
                            current_period_end=period_end,
                            now=now,
                        )
                    if event_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                            (event_id, invoice_id, "invoice.paid", now, pi_id),
                        )
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "invoice_id": invoice_id, "credited": None}

            credited: dict[str, Any] | None = None
            if paid_flag and user_id > 0 and tokens > 0:
                if sub_id:
                    self._upsert_subscription_tx(
                        conn,
                        subscription_id=sub_id,
                        user_id=user_id,
                        email=email,
                        stripe_customer_id=cust_id,
                        pack_id=pack_id,
                        status="active",
                        current_period_end=period_end,
                        now=now,
                    )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO token_wallets
                        (user_id, email, balance_tokens, lifetime_purchased, lifetime_spent, updated_utc)
                    VALUES (?, ?, 0, 0, 0, ?)
                    """,
                    (user_id, email, now),
                )
                conn.execute(
                    """
                    UPDATE token_wallets
                    SET email = COALESCE(NULLIF(?, ''), email),
                        balance_tokens = balance_tokens + ?,
                        lifetime_purchased = lifetime_purchased + ?,
                        updated_utc = ?
                    WHERE user_id = ?
                    """,
                    (email, tokens, tokens, now, user_id),
                )
                row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (user_id,)).fetchone()
                new_bal = int(row["balance_tokens"])
                reason = str(obj.get("billing_reason") or "subscription")
                conn.execute(
                    """
                    INSERT INTO token_ledger
                        (user_id, email, delta_tokens, balance_after, kind, pack_id, amount_cents, stripe_ref, payment_intent, note, created_utc)
                    VALUES (?, ?, ?, ?, 'purchase', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        row["email"],
                        tokens,
                        new_bal,
                        pack_id,
                        amount_cents,
                        stripe_ref,
                        pi_id,
                        f"Stripe {pack_id} ({reason}: {invoice_id or event_id})",
                        now,
                    ),
                )
                credited = dict(row)

            if event_id:
                conn.execute(
                    "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                    (event_id, invoice_id, "invoice.paid", now, pi_id),
                )
            conn.commit()
            return {"ok": True, "duplicate": False, "event_id": event_id, "event_type": "invoice.paid", "invoice_id": invoice_id, "credited": credited}

    def _sync_subscription_event(self, obj: dict[str, Any], *, event_id: str, event_type: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        is_invoice_fail = event_type == "invoice.payment_failed"
        parent_sub = ((obj.get("parent") or {}).get("subscription_details") or {})
        sub_id = str(obj.get("subscription") or parent_sub.get("subscription") or obj.get("id") or "").strip()
        cust_id = str(obj.get("customer") or "").strip()
        meta = {**(obj.get("metadata") or {}), **(parent_sub.get("metadata") or {})}
        status = "past_due" if is_invoice_fail else str(obj.get("status") or ("canceled" if event_type == "customer.subscription.deleted" else "active")).lower()
        cancel_end = bool(obj.get("cancel_at_period_end"))
        period_end = self._epoch_iso(obj.get("current_period_end"))
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                seen = conn.execute("SELECT event_id FROM stripe_events WHERE event_id = ?", (event_id,)).fetchone()
                if seen:
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "event_type": event_type}
            row = conn.execute("SELECT * FROM user_subscriptions WHERE subscription_id = ?", (sub_id,)).fetchone() if sub_id else None
            if row is None and cust_id:
                row = conn.execute("SELECT * FROM user_subscriptions WHERE stripe_customer_id = ? ORDER BY updated_utc DESC LIMIT 1", (cust_id,)).fetchone()
            uid = int((row["user_id"] if row else 0) or meta.get("user_id") or 0)
            if sub_id and uid > 0:
                self._upsert_subscription_tx(
                    conn,
                    subscription_id=sub_id,
                    user_id=uid,
                    email=str((row["email"] if row else "") or meta.get("email") or ""),
                    stripe_customer_id=cust_id,
                    pack_id=str((row["pack_id"] if row else "") or meta.get("pack_id") or "pro_monthly"),
                    status=status,
                    cancel_at_period_end=cancel_end,
                    current_period_end=period_end,
                    now=now,
                )
            if event_id:
                conn.execute(
                    "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                    (event_id, sub_id or cust_id, event_type, now, ""),
                )
            conn.commit()
        return {"ok": True, "duplicate": False, "event_id": event_id, "event_type": event_type, "subscription_id": sub_id, "status": status}

    def _process_refund_or_dispute(
        self,
        obj: dict[str, Any],
        *,
        event_id: str,
        event_type: str,
    ) -> dict[str, Any]:
        """Idempotently claw back unused tokens on charge.refunded or charge.dispute.created."""
        pi_id = str(obj.get("payment_intent") or "").strip()
        invoice_id = str(obj.get("invoice") or "").strip()
        charge_id = str(obj.get("charge") or obj.get("id") or "").strip()
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                seen = conn.execute("SELECT event_id FROM stripe_events WHERE event_id = ?", (event_id,)).fetchone()
                if seen:
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "event_type": event_type, "clawed_back": 0}
            orig = None
            if pi_id:
                orig = conn.execute(
                    "SELECT * FROM token_ledger WHERE kind = 'purchase' AND payment_intent = ? ORDER BY id DESC LIMIT 1",
                    (pi_id,),
                ).fetchone()
            if orig is None and invoice_id:
                orig = conn.execute(
                    "SELECT * FROM token_ledger WHERE kind = 'purchase' AND stripe_ref = ? ORDER BY id DESC LIMIT 1",
                    (invoice_id,),
                ).fetchone()
            clawed = 0
            if orig is not None:
                uid = int(orig["user_id"])
                orig_tokens = int(orig["delta_tokens"])
                orig_cents = int(orig["amount_cents"] or 0)
                refunded_cents = int(obj.get("amount_refunded") or obj.get("amount") or orig_cents)
                ratio = min(1.0, refunded_cents / orig_cents) if (orig_cents > 0 and event_type == "charge.refunded") else 1.0
                target_claw = max(0, int(round(orig_tokens * ratio)))
                w_row = conn.execute("SELECT * FROM token_wallets WHERE user_id = ?", (uid,)).fetchone()
                if w_row is not None and target_claw > 0:
                    cur_bal = int(w_row["balance_tokens"])
                    clawed = min(cur_bal, target_claw)
                    new_bal = cur_bal - clawed
                    if clawed > 0:
                        conn.execute(
                            "UPDATE token_wallets SET balance_tokens = ?, updated_utc = ? WHERE user_id = ?",
                            (new_bal, now, uid),
                        )
                    kind_label = "dispute_clawback" if "dispute" in event_type else "refund_clawback"
                    conn.execute(
                        """
                        INSERT INTO token_ledger
                            (user_id, email, delta_tokens, balance_after, kind, pack_id, amount_cents, stripe_ref, payment_intent, note, created_utc)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            uid,
                            w_row["email"],
                            -clawed,
                            new_bal,
                            kind_label,
                            orig["pack_id"] or "",
                            -refunded_cents,
                            charge_id or pi_id,
                            pi_id,
                            f"{event_type} ({pi_id or charge_id})",
                            now,
                        ),
                    )
            if event_id:
                conn.execute(
                    "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                    (event_id, charge_id, event_type, now, pi_id),
                )
            conn.commit()
            return {"ok": True, "duplicate": False, "event_id": event_id, "event_type": event_type, "clawed_back": clawed}

    # --- Stripe Webhook Handler (Idempotent, Atomic, HMAC-SHA256 Verified) ---
    def process_webhook_event(self, payload: bytes, sig_header: str | None) -> dict[str, Any]:
        cfg = _load_stripe_env()
        wh_secret = cfg.get("STRIPE_WEBHOOK_SECRET", "")
        if not wh_secret:
            raise RuntimeError("STRIPE_WEBHOOK_SECRET is not configured.")
        if not verify_stripe_webhook_signature(payload, sig_header, wh_secret):
            raise PermissionError("Invalid Stripe-Signature header.")

        event = json.loads(payload.decode("utf-8"))
        api_key = _resolve_api_key(cfg)
        if api_key.startswith(("rk_live_", "sk_live_")) and ("livemode" in event) and event.get("livemode") is False:
            raise PermissionError("Test-mode webhook event rejected while live Stripe key is active.")

        event_id = str(event.get("id", "")).strip()
        event_type = str(event.get("type", "")).strip()
        if not event_id:
            raise ValueError("Missing Stripe event id.")

        obj = (event.get("data") or {}).get("object") or {}
        if event_type in ("charge.refunded", "charge.dispute.created"):
            return self._process_refund_or_dispute(obj, event_id=event_id, event_type=event_type)
        if event_type == "invoice.paid":
            return self._fulfill_invoice_paid(obj, event_id=event_id)
        if event_type in (
            "invoice.payment_failed",
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        ):
            return self._sync_subscription_event(obj, event_id=event_id, event_type=event_type)
        if event_type == "radar.early_fraud_warning.created":
            now = datetime.now(timezone.utc).isoformat()
            with self._tx() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc, payment_intent) VALUES (?, ?, ?, ?, ?)",
                    (event_id, str(obj.get("charge") or obj.get("id") or ""), event_type, now, str(obj.get("payment_intent") or "")),
                )
            return {"ok": True, "duplicate": False, "event_id": event_id, "event_type": event_type, "recorded": True}
        return self.fulfill_checkout_session_object(obj, event_id=event_id, event_type=event_type)

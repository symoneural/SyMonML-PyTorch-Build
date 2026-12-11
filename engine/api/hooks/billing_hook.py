"""
engine/api/hooks/billing_hook.py — Pure-Stdlib Stripe Checkout, Webhook & Token Ledger Hook
===========================================================================================
Zero third-party SDK bloat: talks directly to Stripe REST API v1 via HTTPS, verifies
`Stripe-Signature` webhooks with HMAC-SHA256 + timestamp replay protection, and tracks
every customer's token balance atomically in SQLite (`engine/api/data/symon_billing.sqlite3`).

Token Packs (Commercial Pricing):
  - starter : $5.00  ->   250,000 tokens
  - pro     : $15.00 -> 1,000,000 tokens
  - power   : $40.00 -> 3,000,000 tokens

Environment / Secrets (stored outside git in ~/.config/symon/stripe.env):
  - STRIPE_API_KEY          (Recommended: Restricted API Key rk_test_... / rk_live_..., falls back to STRIPE_SECRET_KEY)
  - STRIPE_WEBHOOK_SECRET   (whsec_... from `stripe listen` or Stripe Dashboard)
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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

TOKEN_PACKS: dict[str, dict[str, Any]] = {
    "starter": {
        "id": "starter",
        "name": "Starter Pack",
        "price_cents": 500,
        "price_display": "$5",
        "tokens": 250_000,
        "price_env": "STRIPE_PRICE_STARTER",
        "description": "250,000 SymonChat tokens (~180,000 words).",
    },
    "pro": {
        "id": "pro",
        "name": "Pro Pack",
        "price_cents": 1500,
        "price_display": "$15",
        "tokens": 1_000_000,
        "price_env": "STRIPE_PRICE_PRO",
        "description": "1,000,000 SymonChat tokens — best everyday value.",
    },
    "power": {
        "id": "power",
        "name": "Power Pack",
        "price_cents": 4000,
        "price_display": "$40",
        "tokens": 3_000_000,
        "price_env": "STRIPE_PRICE_POWER",
        "description": "3,000,000 SymonChat tokens for heavy commercial usage.",
    },
}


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
                """
            )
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

    def list_packs(self) -> list[dict[str, Any]]:
        cfg = _load_stripe_env()
        out = []
        for p in TOKEN_PACKS.values():
            out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "price_cents": p["price_cents"],
                    "price_display": p["price_display"],
                    "tokens": p["tokens"],
                    "description": p["description"],
                    "stripe_price_configured": bool(cfg.get(p["price_env"])),
                }
            )
        return out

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

    def deduct_tokens(
        self,
        *,
        user_id: int,
        email: str,
        tokens: int,
        note: str = "symonchat",
    ) -> dict[str, Any]:
        spend = max(1, int(tokens))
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
                    (user_id, email, delta_tokens, balance_after, kind, note, created_utc)
                VALUES (?, ?, ?, ?, 'chat_usage', ?, ?)
                """,
                (user_id, row["email"], actual_delta, new_bal, note, now),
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

        # Omit payment_method_types so Stripe Dynamic Payment Methods work automatically
        form: dict[str, str] = {
            "mode": "payment",
            **CHECKOUT_INTEGRATION_SHAPE,
            "success_url": final_success_url,
            "cancel_url": cancel_url,
            "customer_email": email,
            "client_reference_id": str(user_id),
            "metadata[user_id]": str(user_id),
            "metadata[email]": email,
            "metadata[pack_id]": pack["id"],
            "metadata[tokens]": str(pack["tokens"]),
            "line_items[0][quantity]": "1",
        }
        configured_price = cfg.get(pack["price_env"], "")
        if configured_price:
            form["line_items[0][price]"] = configured_price
        else:
            form["line_items[0][price_data][currency]"] = "usd"
            form["line_items[0][price_data][unit_amount]"] = str(pack["price_cents"])
            form["line_items[0][price_data][product_data][name]"] = f"SyMoNeuRaL {pack['name']} ({pack['tokens']:,} tokens)"
            form["line_items[0][price_data][product_data][description]"] = pack["description"]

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
            "mode": "live" if api_key.startswith(("rk_live_", "sk_live_")) else "test",
        }

    # --- Atomic Single-Transaction Stripe Checkout Fulfillment (Webhook + Redirect Reconcile) ---
    def fulfill_checkout_session_object(
        self,
        obj: dict[str, Any],
        *,
        event_id: str = "",
        event_type: str = "checkout.session.completed",
    ) -> dict[str, Any]:
        session_id = str(obj.get("id") or "").strip()
        stripe_ref = session_id or event_id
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

            if stripe_ref and is_paid_event:
                fulfilled = conn.execute(
                    "SELECT 1 FROM token_ledger WHERE kind = 'purchase' AND stripe_ref = ?",
                    (stripe_ref,),
                ).fetchone()
                if fulfilled:
                    if event_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc) VALUES (?, ?, ?, ?)",
                            (event_id, session_id, event_type, now),
                        )
                    conn.commit()
                    return {"ok": True, "duplicate": True, "event_id": event_id, "session_id": session_id, "credited": None}

            credited: dict[str, Any] | None = None
            if is_paid_event and payment_status and payment_status != "unpaid":
                meta = obj.get("metadata") or {}
                user_id = int(meta.get("user_id") or obj.get("client_reference_id") or 0)
                email = str(meta.get("email") or obj.get("customer_email") or "")
                pack_id = str(meta.get("pack_id") or "")
                tokens = int(meta.get("tokens") or (TOKEN_PACKS.get(pack_id, {}).get("tokens", 0)))
                amount_cents = int(obj.get("amount_total") or TOKEN_PACKS.get(pack_id, {}).get("price_cents", 0))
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
                            (user_id, email, delta_tokens, balance_after, kind, pack_id, amount_cents, stripe_ref, note, created_utc)
                        VALUES (?, ?, ?, ?, 'purchase', ?, ?, ?, ?, ?)
                        """,
                        (
                            user_id,
                            row["email"],
                            tokens,
                            new_bal,
                            pack_id,
                            amount_cents,
                            stripe_ref,
                            f"Stripe Checkout {pack_id or 'pack'} ({session_id or event_id})",
                            now,
                        ),
                    )
                    credited = dict(row)

            if event_id:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO stripe_events (event_id, session_id, event_type, processed_utc)
                    VALUES (?, ?, ?, ?)
                    """,
                    (event_id, session_id, event_type, now),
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

    # --- Stripe Webhook Handler (Idempotent, Atomic, HMAC-SHA256 Verified) ---
    def process_webhook_event(self, payload: bytes, sig_header: str | None) -> dict[str, Any]:
        cfg = _load_stripe_env()
        wh_secret = cfg.get("STRIPE_WEBHOOK_SECRET", "")
        if not wh_secret:
            raise RuntimeError("STRIPE_WEBHOOK_SECRET is not configured.")
        if not verify_stripe_webhook_signature(payload, sig_header, wh_secret):
            raise PermissionError("Invalid Stripe-Signature header.")

        event = json.loads(payload.decode("utf-8"))
        event_id = str(event.get("id", "")).strip()
        event_type = str(event.get("type", "")).strip()
        if not event_id:
            raise ValueError("Missing Stripe event id.")

        obj = (event.get("data") or {}).get("object") or {}
        return self.fulfill_checkout_session_object(obj, event_id=event_id, event_type=event_type)

# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Transactional email adapter for SyMoNeuRaL self-service password reset & account notices.

Zero third-party dependencies (100% Python stdlib). Credentials are read strictly from
runtime environment variables (e.g. ~/.config/symon/mail.env, 0600) and are never
stored in Git or returned in API responses.

Supported transports (in priority order):
  1. Resend HTTPS API (`SYMON_RESEND_API_KEY`) — recommended when residential/cloud ISPs block SMTP ports.
  2. Standard SMTP / STARTTLS / SMTPS (`SYMON_SMTP_HOST`, `SYMON_SMTP_PORT`, `SYMON_SMTP_USER`, `SYMON_SMTP_PASSWORD`).
"""
from __future__ import annotations

import html
import json
import os
import smtplib
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any

from engine.api.hooks.runtime_env_store import read_runtime_env_file, resolve_setting

DEFAULT_MAIL_FROM = "SyMoNeuRaL <no-reply@symoneural.com>"
DEFAULT_SUPPORT_EMAIL = "support@symoneural.com"
RESEND_API_URL = "https://api.resend.com/emails"
MAIL_TIMEOUT_SECONDS = 12


class MailDeliveryError(RuntimeError):
    """Sanitized error raised when outbound transactional email fails."""


@dataclass(frozen=True)
class MailConfig:
    resend_api_key: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_tls: str
    mail_from: str
    support_email: str
    public_base_url: str

    @property
    def provider(self) -> str:
        if self.resend_api_key:
            return "resend"
        if self.smtp_host:
            return "smtp"
        return "unconfigured"

    @property
    def enabled(self) -> bool:
        return self.provider != "unconfigured"


def load_mail_config() -> MailConfig:
    """Load transactional mail transport settings from live 0600 runtime env file or process environment."""
    fv = read_runtime_env_file("mail.env")
    resend_api_key = resolve_setting(fv, "SYMON_RESEND_API_KEY")
    smtp_host = resolve_setting(fv, "SYMON_SMTP_HOST")
    raw_port = resolve_setting(fv, "SYMON_SMTP_PORT", "587")
    try:
        smtp_port = max(1, min(65535, int(raw_port)))
    except ValueError:
        smtp_port = 587
    smtp_user = resolve_setting(fv, "SYMON_SMTP_USER")
    smtp_password = resolve_setting(fv, "SYMON_SMTP_PASSWORD")
    smtp_tls = resolve_setting(fv, "SYMON_SMTP_TLS", "starttls").lower()
    if smtp_tls not in ("starttls", "ssl", "none"):
        smtp_tls = "starttls"
    mail_from = resolve_setting(fv, "SYMON_MAIL_FROM", DEFAULT_MAIL_FROM)
    support_email = resolve_setting(fv, "SYMON_SUPPORT_EMAIL", DEFAULT_SUPPORT_EMAIL)
    public_base_url = resolve_setting(fv, "SYMON_PUBLIC_BASE_URL").rstrip("/")
    return MailConfig(
        resend_api_key=resend_api_key,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_password=smtp_password,
        smtp_tls=smtp_tls,
        mail_from=mail_from,
        support_email=support_email,
        public_base_url=public_base_url,
    )


def mail_transport_status() -> dict[str, Any]:
    """Non-secret mail transport status safe to expose on auth/admin metadata endpoints."""
    cfg = load_mail_config()
    return {
        "enabled": cfg.enabled,
        "provider": cfg.provider,
        "support_email": cfg.support_email,
    }


def _render_password_reset_bodies(*, reset_url: str, expires_minutes: int, support_email: str) -> tuple[str, str]:
    safe_url = html.escape(reset_url, quote=True)
    safe_support = html.escape(support_email, quote=True)
    text_body = (
        "SyMoNeuRaL — Password Reset\n\n"
        "We received a request to reset the password for your SyMoNeuRaL account.\n\n"
        f"Reset your password (single-use link, expires in {expires_minutes} minutes):\n"
        f"{reset_url}\n\n"
        "If you did not request this reset, you can safely ignore this email — your password will not change.\n\n"
        f"Questions? Contact {support_email}\n"
    )
    html_body = f"""<!doctype html>
<html lang="en">
<body style="margin:0;padding:24px;background:#141413;color:#f5f5f0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;margin:0 auto;background:#1c1c1a;border:1px solid #2e2e2a;border-radius:14px;padding:28px;">
    <tr>
      <td>
        <div style="font-size:13px;letter-spacing:0.06em;text-transform:uppercase;color:#a8a79f;margin-bottom:8px;">SyMoNeuRaL Account Security</div>
        <h1 style="margin:0 0 12px;font-size:21px;font-weight:600;color:#f5f5f0;">Reset your password</h1>
        <p style="margin:0 0 18px;font-size:14px;line-height:1.55;color:#c7c6be;">
          We received a request to set a new password for your SyMoNeuRaL account. Click the button below to choose a new password.
        </p>
        <p style="margin:0 0 20px;">
          <a href="{safe_url}" style="display:inline-block;padding:12px 22px;background:#f5f5f0;color:#141413;text-decoration:none;border-radius:10px;font-weight:600;font-size:14px;">
            Reset Password
          </a>
        </p>
        <p style="margin:0 0 12px;font-size:12.5px;line-height:1.5;color:#9d9c94;">
          This single-use link expires in {int(expires_minutes)} minutes. If the button does not open, paste this link into your browser:<br />
          <a href="{safe_url}" style="color:#d8d7cf;word-break:break-all;">{safe_url}</a>
        </p>
        <hr style="border:none;border-top:1px solid #2e2e2a;margin:18px 0;" />
        <p style="margin:0;font-size:12px;line-height:1.5;color:#8a8981;">
          If you did not request a password reset, you can safely ignore this message. Need help? Contact
          <a href="mailto:{safe_support}" style="color:#c7c6be;">{safe_support}</a>.
        </p>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    return text_body, html_body


def _send_via_resend(cfg: MailConfig, *, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    payload = json.dumps(
        {
            "from": cfg.mail_from,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        RESEND_API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {cfg.resend_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "SyMoNeuRaL-Auth/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=MAIL_TIMEOUT_SECONDS) as resp:
            if not (200 <= resp.status < 300):
                raise MailDeliveryError(f"Email provider returned HTTP {resp.status}.")
    except urllib.error.HTTPError as exc:
        raise MailDeliveryError(f"Email provider rejected request (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MailDeliveryError("Unable to reach transactional email provider.") from exc


def _send_via_smtp(cfg: MailConfig, *, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    msg = EmailMessage()
    msg["From"] = cfg.mail_from
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    ctx = ssl.create_default_context()
    try:
        if cfg.smtp_tls == "ssl":
            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=MAIL_TIMEOUT_SECONDS, context=ctx) as server:
                if cfg.smtp_user:
                    server.login(cfg.smtp_user, cfg.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=MAIL_TIMEOUT_SECONDS) as server:
                server.ehlo()
                if cfg.smtp_tls == "starttls":
                    server.starttls(context=ctx)
                    server.ehlo()
                if cfg.smtp_user:
                    server.login(cfg.smtp_user, cfg.smtp_password)
                server.send_message(msg)
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise MailDeliveryError("SMTP delivery failed.") from exc


def _render_magic_login_bodies(*, login_url: str, expires_minutes: int, support_email: str) -> tuple[str, str]:
    safe_url = html.escape(login_url, quote=True)
    safe_support = html.escape(support_email, quote=True)
    text_body = (
        "SyMoNeuRaL — One-Click Passwordless Sign-In\n\n"
        "Use the single-use link below to sign in to SyMoNeuRaL without a password:\n"
        f"{login_url}\n\n"
        f"This link expires in {expires_minutes} minutes and works once.\n"
        "If you did not request this sign-in link, you can safely ignore this email.\n\n"
        f"Questions? Contact {support_email}\n"
    )
    html_body = f"""<!doctype html>
<html lang="en">
<body style="margin:0;padding:24px;background:#141413;color:#f5f5f0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;margin:0 auto;background:#1c1c1a;border:1px solid #2e2e2a;border-radius:14px;padding:28px;">
    <tr>
      <td>
        <div style="font-size:13px;letter-spacing:0.06em;text-transform:uppercase;color:#a8a79f;margin-bottom:8px;">SyMoNeuRaL Passwordless Sign-In</div>
        <h1 style="margin:0 0 12px;font-size:21px;font-weight:600;color:#f5f5f0;">Sign in to SyMoNeuRaL</h1>
        <p style="margin:0 0 18px;font-size:14px;line-height:1.55;color:#c7c6be;">
          Click the button below to sign in directly — no password stored or required.
        </p>
        <p style="margin:0 0 20px;">
          <a href="{safe_url}" style="display:inline-block;padding:12px 22px;background:#f5f5f0;color:#141413;text-decoration:none;border-radius:10px;font-weight:600;font-size:14px;">
            Sign In to SyMoNeuRaL
          </a>
        </p>
        <p style="margin:0 0 12px;font-size:12.5px;line-height:1.5;color:#9d9c94;">
          This single-use link expires in {int(expires_minutes)} minutes. If the button does not open, paste this link into your browser:<br />
          <a href="{safe_url}" style="color:#d8d7cf;word-break:break-all;">{safe_url}</a>
        </p>
        <hr style="border:none;border-top:1px solid #2e2e2a;margin:18px 0;" />
        <p style="margin:0;font-size:12px;line-height:1.5;color:#8a8981;">
          If you did not request this sign-in link, you can safely ignore this message. Need help? Contact
          <a href="mailto:{safe_support}" style="color:#c7c6be;">{safe_support}</a>.
        </p>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    return text_body, html_body


def send_password_reset_email(
    *,
    to_email: str,
    reset_url: str,
    expires_minutes: int = 30,
    cfg: MailConfig | None = None,
) -> dict[str, Any]:
    """Deliver a single-use password reset link using the configured transactional email transport."""
    active_cfg = cfg or load_mail_config()
    if not active_cfg.enabled:
        raise MailDeliveryError(
            f"Automated password reset email is not configured on this server. "
            f"Sign in with a Passkey, a linked provider, or contact {active_cfg.support_email}."
        )
    recipient = (to_email or "").strip().lower()
    if not recipient or "@" not in recipient or any(ch in recipient for ch in ("\r", "\n", "\x00")):
        raise MailDeliveryError("Invalid recipient email address.")

    subject = "Reset your SyMoNeuRaL password"
    text_body, html_body = _render_password_reset_bodies(
        reset_url=reset_url,
        expires_minutes=expires_minutes,
        support_email=active_cfg.support_email,
    )
    if active_cfg.provider == "resend":
        _send_via_resend(active_cfg, to_email=recipient, subject=subject, text_body=text_body, html_body=html_body)
    else:
        _send_via_smtp(active_cfg, to_email=recipient, subject=subject, text_body=text_body, html_body=html_body)
    return {"ok": True, "provider": active_cfg.provider}


def send_magic_login_email(
    *,
    to_email: str,
    login_url: str,
    expires_minutes: int = 15,
    cfg: MailConfig | None = None,
) -> dict[str, Any]:
    """Deliver a single-use passwordless sign-in link using the configured transactional email transport."""
    active_cfg = cfg or load_mail_config()
    if not active_cfg.enabled:
        raise MailDeliveryError(
            f"Passwordless email sign-in is not configured on this server yet. "
            f"Sign in with a Passkey, a linked provider, or contact {active_cfg.support_email}."
        )
    recipient = (to_email or "").strip().lower()
    if not recipient or "@" not in recipient or any(ch in recipient for ch in ("\r", "\n", "\x00")):
        raise MailDeliveryError("Invalid recipient email address.")

    subject = "Your SyMoNeuRaL sign-in link"
    text_body, html_body = _render_magic_login_bodies(
        login_url=login_url,
        expires_minutes=expires_minutes,
        support_email=active_cfg.support_email,
    )
    if active_cfg.provider == "resend":
        _send_via_resend(active_cfg, to_email=recipient, subject=subject, text_body=text_body, html_body=html_body)
    else:
        _send_via_smtp(active_cfg, to_email=recipient, subject=subject, text_body=text_body, html_body=html_body)
    return {"ok": True, "provider": active_cfg.provider}

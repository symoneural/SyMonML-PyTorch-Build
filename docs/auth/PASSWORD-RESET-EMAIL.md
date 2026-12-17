# SyMoNeuRaL Self-Service Password Reset Email Setup

`POST /api/auth/forgot-password` sends a single-use, 30-minute password reset link to any active SyMoNeuRaL user without revealing whether an account exists and without exposing any personal or founder email address.

## Security Guarantees

- **Zero secrets in Git or browser bundles:** Credentials are loaded strictly at runtime from `~/.config/symon/mail.env` (`chmod 600`) via `scripts/start_stack.sh` and `systemd/symonstack.service`.
- **Zero account enumeration:** Unknown and valid emails receive the exact same HTTP `200` message when email transport is configured.
- **Anti-abuse rate limits:** Maximum 3 reset emails per 15 minutes per email address and 10 per 15 minutes per client IP.
- **Single-use 30-minute reset tokens:** Stored SHA-256 hashed in `invite_tokens`; consuming a token invalidates it immediately and clears prior failed-login lockouts for that account/IP.

## Option A: Resend HTTPS API (Recommended)

Works reliably even when residential or cloud networks block outbound SMTP ports (`25`/`587`).

1. Verify `symoneural.com` in Resend and create an API key scoped to **Sending access**.
2. Save the runtime env file on the host:

```bash
install -d -m 700 ~/.config/symon
cat <<'EOF' > ~/.config/symon/mail.env
SYMON_RESEND_API_KEY=re_your_api_key_here
SYMON_MAIL_FROM="SyMoNeuRaL <no-reply@symoneural.com>"
SYMON_SUPPORT_EMAIL=support@symoneural.com
SYMON_PUBLIC_BASE_URL=https://symoneural.com
EOF
chmod 600 ~/.config/symon/mail.env
```

## Option B: Standard SMTP (STARTTLS / SMTPS)

```bash
install -d -m 700 ~/.config/symon
cat <<'EOF' > ~/.config/symon/mail.env
SYMON_SMTP_HOST=smtp.example.com
SYMON_SMTP_PORT=587
SYMON_SMTP_USER=no-reply@symoneural.com
SYMON_SMTP_PASSWORD=your_smtp_app_password
SYMON_SMTP_TLS=starttls
SYMON_MAIL_FROM="SyMoNeuRaL <no-reply@symoneural.com>"
SYMON_SUPPORT_EMAIL=support@symoneural.com
SYMON_PUBLIC_BASE_URL=https://symoneural.com
EOF
chmod 600 ~/.config/symon/mail.env
```

3. Restart `symonstack.service` and confirm `"password_reset_email_enabled": true` on `GET https://symoneural.com/api/auth/status`.

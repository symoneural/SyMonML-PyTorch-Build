import React, { useCallback, useEffect, useState } from "react";
import { PasswordInput } from "./AuthOAuthControls.jsx";
import PasskeySecurityCard from "./PasskeySecurityCard.jsx";
import { reqJson } from "../utils/api.js";

function CopyRow({ label, value }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* ignore */
    }
  }

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: 10,
        padding: "8px 10px",
        borderRadius: 9,
        border: "1px solid var(--hairline)",
        background: "var(--bg)",
        flexWrap: "wrap",
      }}
    >
      <div style={{ minWidth: 0, flex: "1 1 220px" }}>
        <div style={{ fontSize: 11, color: "var(--fg-tertiary)", marginBottom: 2 }}>{label}</div>
        <div className="mono" style={{ fontSize: 12, wordBreak: "break-all" }}>
          {value}
        </div>
      </div>
      <button type="button" className="btn btn-sm" onClick={handleCopy}>
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

/**
 * Owner-only live configuration cards for GitHub OAuth 2.0 and Forgot Password Email.
 * Saves atomically to host-only 0600 files and hot-reloads immediately with zero restarts.
 */
export default function AdminAuthIntegrationsSection({
  isOwner = false,
  ownerEmail = "",
  currentUser = null,
  onUserUpdated = null,
}) {
  const [loaded, setLoaded] = useState(false);
  const [keyring, setKeyring] = useState(null);
  const [gh, setGh] = useState(null);
  const [google, setGoogle] = useState(null);
  const [mail, setMail] = useState(null);

  const [ghClientId, setGhClientId] = useState("");
  const [ghClientSecret, setGhClientSecret] = useState("");
  const [ghOwnerLogins, setGhOwnerLogins] = useState("");
  const [ghBusy, setGhBusy] = useState(false);
  const [manifestBusy, setManifestBusy] = useState(false);
  const [ghMsg, setGhMsg] = useState({ text: "", kind: "" });

  const [gClientId, setGClientId] = useState("");
  const [gClientSecret, setGClientSecret] = useState("");
  const [gOwnerEmails, setGOwnerEmails] = useState("");
  const [gBusy, setGBusy] = useState(false);
  const [gMsg, setGMsg] = useState({ text: "", kind: "" });

  const [mailProvider, setMailProvider] = useState("resend");
  const [resendKey, setResendKey] = useState("");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState("587");
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPass, setSmtpPass] = useState("");
  const [smtpTls, setSmtpTls] = useState("starttls");
  const [mailFrom, setMailFrom] = useState("SyMoNeuRaL <no-reply@symoneural.com>");
  const [supportEmail, setSupportEmail] = useState("support@symoneural.com");
  const [mailBusy, setMailBusy] = useState(false);
  const [testBusy, setTestBusy] = useState(false);
  const [mailMsg, setMailMsg] = useState({ text: "", kind: "" });

  const hydrate = useCallback((res) => {
    if (!res) return;
    const g = res.github || {};
    const go = res.google || {};
    const m = res.email || {};
    setKeyring(res.keyring || null);
    setGh(g);
    setGoogle(go);
    setMail(m);
    setGhClientId(g.client_id || "");
    setGhOwnerLogins(g.owner_logins || "");
    setGClientId(go.client_id || "");
    setGOwnerEmails(go.owner_emails || "");
    setMailProvider(m.provider === "smtp" ? "smtp" : "resend");
    setSmtpHost(m.smtp_host || "");
    setSmtpPort(String(m.smtp_port || 587));
    setSmtpUser(m.smtp_user || "");
    setSmtpTls(m.smtp_tls || "starttls");
    setMailFrom(m.mail_from || "SyMoNeuRaL <no-reply@symoneural.com>");
    setSupportEmail(m.support_email || "support@symoneural.com");
    setLoaded(true);
  }, []);

  const loadIntegrations = useCallback(async () => {
    if (!isOwner) return;
    try {
      const res = await reqJson("/api/admin/auth-integrations");
      hydrate(res);
    } catch (err) {
      setGhMsg({ text: err?.message || "Could not load auth integrations.", kind: "err" });
      setLoaded(true);
    }
  }, [hydrate, isOwner]);

  useEffect(() => {
    loadIntegrations();
  }, [loadIntegrations]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const qs = new URLSearchParams(window.location.search);
    if (qs.get("github_connected") === "1") {
      setGhMsg({
        text: "GitHub App created and connected automatically — Continue with GitHub is live across Web & iOS.",
        kind: "ok",
      });
      qs.delete("github_connected");
    } else if (qs.get("github_error")) {
      setGhMsg({ text: qs.get("github_error") || "GitHub App setup failed.", kind: "err" });
      qs.delete("github_error");
    } else {
      return;
    }
    const clean = `${window.location.pathname}${qs.toString() ? `?${qs.toString()}` : ""}${window.location.hash || ""}`;
    try {
      window.history.replaceState({}, "", clean);
    } catch {
      /* ignore */
    }
  }, []);

  if (!isOwner) return null;

  async function launchOneClickGitHubApp() {
    setManifestBusy(true);
    setGhMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/github/manifest-init", {
        method: "POST",
        body: JSON.stringify({}),
      });
      const form = document.createElement("form");
      form.method = "POST";
      form.action = res.action_url;
      form.style.display = "none";
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "manifest";
      input.value = JSON.stringify(res.manifest);
      form.appendChild(input);
      document.body.appendChild(form);
      form.submit();
    } catch (err) {
      setGhMsg({ text: err?.message || "Could not start 1-click GitHub App setup.", kind: "err" });
      setManifestBusy(false);
    }
  }

  async function saveGitHub(e) {
    e.preventDefault();
    setGhBusy(true);
    setGhMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/github", {
        method: "PUT",
        body: JSON.stringify({
          client_id: ghClientId.trim(),
          client_secret: ghClientSecret.trim(),
          owner_logins: ghOwnerLogins.trim(),
          public_base_url: gh?.public_base_url || window.location.origin,
          clear: false,
        }),
      });
      setGhClientSecret("");
      hydrate(res);
      setGhMsg({ text: "GitHub Sign-In is live now — no restart needed.", kind: "ok" });
    } catch (err) {
      setGhMsg({ text: err?.message || "Could not save GitHub OAuth settings.", kind: "err" });
    } finally {
      setGhBusy(false);
    }
  }

  async function clearGitHub() {
    setGhBusy(true);
    setGhMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/github", {
        method: "PUT",
        body: JSON.stringify({ clear: true }),
      });
      setGhClientSecret("");
      hydrate(res);
      setGhMsg({ text: "GitHub Sign-In disabled.", kind: "ok" });
    } catch (err) {
      setGhMsg({ text: err?.message || "Could not disable GitHub OAuth.", kind: "err" });
    } finally {
      setGhBusy(false);
    }
  }

  async function saveGoogle(e) {
    e.preventDefault();
    setGBusy(true);
    setGMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/google", {
        method: "PUT",
        body: JSON.stringify({
          client_id: gClientId.trim(),
          client_secret: gClientSecret.trim(),
          owner_emails: gOwnerEmails.trim(),
          public_base_url: google?.public_base_url || window.location.origin,
          clear: false,
        }),
      });
      setGClientSecret("");
      hydrate(res);
      setGMsg({ text: "Google Sign-In is live now across Web & iOS — no restart needed.", kind: "ok" });
    } catch (err) {
      setGMsg({ text: err?.message || "Could not save Google OAuth settings.", kind: "err" });
    } finally {
      setGBusy(false);
    }
  }

  async function clearGoogle() {
    setGBusy(true);
    setGMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/google", {
        method: "PUT",
        body: JSON.stringify({ clear: true }),
      });
      setGClientSecret("");
      hydrate(res);
      setGMsg({ text: "Google Sign-In disabled.", kind: "ok" });
    } catch (err) {
      setGMsg({ text: err?.message || "Could not disable Google OAuth.", kind: "err" });
    } finally {
      setGBusy(false);
    }
  }

  async function saveMail(e) {
    e.preventDefault();
    setMailBusy(true);
    setMailMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/email", {
        method: "PUT",
        body: JSON.stringify({
          provider: mailProvider,
          resend_api_key: resendKey.trim(),
          smtp_host: smtpHost.trim(),
          smtp_port: Number(smtpPort) || 587,
          smtp_user: smtpUser.trim(),
          smtp_password: smtpPass.trim(),
          smtp_tls: smtpTls,
          mail_from: mailFrom.trim(),
          support_email: supportEmail.trim(),
          public_base_url: mail?.public_base_url || window.location.origin,
          clear: false,
        }),
      });
      setResendKey("");
      setSmtpPass("");
      hydrate(res);
      setMailMsg({ text: "Password reset email is live now — click Send Test Email to verify.", kind: "ok" });
    } catch (err) {
      setMailMsg({ text: err?.message || "Could not save email settings.", kind: "err" });
    } finally {
      setMailBusy(false);
    }
  }

  async function clearMail() {
    setMailBusy(true);
    setMailMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/email", {
        method: "PUT",
        body: JSON.stringify({ clear: true, mail_from: mailFrom.trim(), support_email: supportEmail.trim() }),
      });
      setResendKey("");
      setSmtpPass("");
      hydrate(res);
      setMailMsg({ text: "Automated password reset email disabled.", kind: "ok" });
    } catch (err) {
      setMailMsg({ text: err?.message || "Could not disable email transport.", kind: "err" });
    } finally {
      setMailBusy(false);
    }
  }

  async function sendTestEmail() {
    setTestBusy(true);
    setMailMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/auth-integrations/email/test", {
        method: "POST",
        body: JSON.stringify({ to_email: ownerEmail }),
      });
      setMailMsg({
        text: `Test password-reset email sent to ${res.sent_to} via ${res.provider}. Check your inbox.`,
        kind: "ok",
      });
    } catch (err) {
      setMailMsg({ text: err?.message || "Test email failed.", kind: "err" });
    } finally {
      setTestBusy(false);
    }
  }

  const callbackUrl = gh?.callback_url || `${window.location.origin}/api/auth/github/callback`;
  const googleCallbackUrl = google?.callback_url || `${window.location.origin}/api/auth/google/callback`;
  const homepageUrl = gh?.homepage_url || google?.homepage_url || window.location.origin;

  return (
    <div id="admin-auth-integrations" style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 12 }}>
      {/* Owner Passkeys & Passwordless Account Card */}
      <PasskeySecurityCard
        user={currentUser}
        nextPath="/administration/settings/"
        onUserUpdated={onUserUpdated}
      />

      {/* Symon Host Keyring Security Status */}
      <div className="compact-card" data-keyring-card="1">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div>
            <div className="kicker">Encrypted Credential Storage · Zero Plaintext .env Files</div>
            <h2 style={{ margin: "4px 0 4px", fontSize: 17 }}>Symon Host Keyring</h2>
            <p style={{ margin: 0, fontSize: 13, color: "var(--fg-secondary)" }}>
              All integration credentials below save directly into an atomic <code className="mono">0600</code> AEAD-encrypted host vault (
              <code className="mono">{keyring?.cipher || "ChaCha20-Poly1305 (RFC 8439) + HKDF-SHA256"}</code>) bound to this machine — never in Git or plaintext templates.
            </p>
          </div>
          <span className="badge up" style={{ fontSize: 12.5 }}>
            ENCRYPTED VAULT
          </span>
        </div>
      </div>

      {/* Card 1: GitHub App / OAuth 2.0 Sign-In */}
      <div className="compact-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
          <div style={{ flex: "1 1 280px" }}>
            <div className="kicker">Owner Auth Integration · Live Hot-Reload</div>
            <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>GitHub Sign-In (GitHub App)</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
              Push the pre-filled SyMoNeuRaL GitHub App manifest in 1 click (read-only verified email, zero repo access). GitHub automatically sends back your Client ID and Client Secret — no copy-pasting required.
            </p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
            <span className={`badge ${gh?.enabled ? "up" : "warn"}`} style={{ fontSize: 13 }}>
              {!loaded ? "Loading…" : gh?.enabled ? "ACTIVE · LIVE" : "NOT CONFIGURED"}
            </span>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 12 }}>
          <button
            type="button"
            id="btn-github-manifest-connect"
            className="btn btn-primary btn-sm"
            disabled={manifestBusy || ghBusy}
            onClick={launchOneClickGitHubApp}
            style={{ minHeight: 40 }}
          >
            {manifestBusy ? "Opening GitHub…" : gh?.enabled ? "Re-create GitHub App (1-Click) ↗" : "Create & Connect GitHub App (1-Click) ↗"}
          </button>
          {gh?.enabled && (
            <a className="btn btn-sm" href={gh.start_url || "/api/auth/github/start?next=/administration/"} style={{ minHeight: 40 }}>
              Test GitHub Sign-In ↗
            </a>
          )}
          {gh?.enabled && (
            <button type="button" className="btn btn-sm" disabled={ghBusy} onClick={clearGitHub} style={{ minHeight: 40 }}>
              Disable
            </button>
          )}
        </div>

        {ghMsg.text && <div className={`notice ${ghMsg.kind}`} style={{ marginBottom: 12 }}>{ghMsg.text}</div>}

        <details style={{ marginTop: 4 }}>
          <summary style={{ cursor: "pointer", fontSize: 13, color: "var(--fg-secondary)", padding: "4px 0" }}>
            Manual GitHub App / OAuth App credentials &amp; URLs
          </summary>
          <div style={{ display: "grid", gap: 8, margin: "10px 0 12px" }}>
            <CopyRow label="Homepage URL" value={homepageUrl} />
            <CopyRow label="Authorization callback URL" value={callbackUrl} />
            <div>
              <a
                className="btn btn-sm"
                href="https://github.com/settings/apps"
                target="_blank"
                rel="noreferrer"
              >
                Open GitHub Apps Settings ↗
              </a>
            </div>
          </div>

          <form onSubmit={saveGitHub} style={{ display: "grid", gap: 10 }}>
            <label className="field" style={{ marginBottom: 0 }}>
              <span>GitHub Client ID</span>
              <input
                type="text"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                placeholder="Iv23li... or Ov23li..."
                value={ghClientId}
                onChange={(e) => setGhClientId(e.target.value)}
                required
              />
            </label>
            <label className="field" style={{ marginBottom: 0 }}>
              <span>GitHub Client Secret {gh?.has_client_secret ? "(saved — leave blank to keep)" : ""}</span>
              <PasswordInput
                name="github_client_secret"
                autoComplete="off"
                required={!gh?.has_client_secret}
                placeholder={gh?.has_client_secret ? "Saved securely on server" : "Paste GitHub Client Secret"}
                value={ghClientSecret}
                onChange={(e) => setGhClientSecret(e.target.value)}
              />
            </label>
            <label className="field" style={{ marginBottom: 0 }}>
              <span>Owner GitHub Username(s)</span>
              <input
                type="text"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                placeholder="Your GitHub handle (maps directly to owner account)"
                value={ghOwnerLogins}
                onChange={(e) => setGhOwnerLogins(e.target.value)}
              />
            </label>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <button type="submit" className="btn btn-primary btn-sm" disabled={ghBusy} style={{ minHeight: 38 }}>
                {ghBusy ? "Saving…" : "Save Manual Credentials"}
              </button>
            </div>
          </form>
        </details>
      </div>

      {/* Card 2: Google OAuth 2.0 / OIDC Sign-In */}
      <div className="compact-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
          <div style={{ flex: "1 1 280px" }}>
            <div className="kicker">Owner Auth Integration · OIDC + PKCE S256</div>
            <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Google Sign-In (OAuth 2.0 / OIDC)</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
              Connect a Google Web OAuth Client ID (read-only verified email, PKCE S256 enforced) to enable <strong>Continue with Google</strong> across Web, SyMoNeuRaL iOS, and SymonControl iOS.
            </p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
            <span className={`badge ${google?.enabled ? "up" : "warn"}`} style={{ fontSize: 13 }}>
              {!loaded ? "Loading…" : google?.enabled ? "ACTIVE · LIVE" : "NOT CONFIGURED"}
            </span>
            <a
              className="btn btn-sm"
              href="https://console.cloud.google.com/apis/credentials"
              target="_blank"
              rel="noreferrer"
            >
              Open Google Cloud Credentials ↗
            </a>
          </div>
        </div>

        <div style={{ display: "grid", gap: 8, marginBottom: 12 }}>
          <CopyRow label="Authorized JavaScript origin (paste into Google OAuth Client)" value={homepageUrl} />
          <CopyRow label="Authorized redirect URI (paste into Google OAuth Client)" value={googleCallbackUrl} />
        </div>

        <form onSubmit={saveGoogle} style={{ display: "grid", gap: 10 }}>
          <label className="field" style={{ marginBottom: 0 }}>
            <span>Google Client ID</span>
            <input
              type="text"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="1234567890-xxxx.apps.googleusercontent.com"
              value={gClientId}
              onChange={(e) => setGClientId(e.target.value)}
              required
            />
          </label>
          <label className="field" style={{ marginBottom: 0 }}>
            <span>Google Client Secret {google?.has_client_secret ? "(saved — leave blank to keep)" : ""}</span>
            <PasswordInput
              name="google_client_secret"
              autoComplete="off"
              required={!google?.has_client_secret}
              placeholder={google?.has_client_secret ? "Saved securely on server" : "GOCSPX-..."}
              value={gClientSecret}
              onChange={(e) => setGClientSecret(e.target.value)}
            />
          </label>
          <label className="field" style={{ marginBottom: 0 }}>
            <span>Owner Google Email(s)</span>
            <input
              type="text"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="Optional Google email(s) mapped directly to owner account"
              value={gOwnerEmails}
              onChange={(e) => setGOwnerEmails(e.target.value)}
            />
          </label>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={gBusy} style={{ minHeight: 38 }}>
              {gBusy ? "Saving…" : "Save & Activate Google Sign-In"}
            </button>
            {google?.enabled && (
              <a className="btn btn-sm" href={google.start_url || "/api/auth/google/start?next=/administration/"} style={{ minHeight: 38 }}>
                Test Google Sign-In ↗
              </a>
            )}
            {google?.enabled && (
              <button type="button" className="btn btn-sm" disabled={gBusy} onClick={clearGoogle} style={{ minHeight: 38 }}>
                Disable
              </button>
            )}
          </div>
          {gMsg.text && <div className={`notice ${gMsg.kind}`} style={{ marginTop: 4 }}>{gMsg.text}</div>}
        </form>
      </div>

      {/* Card 3: Self-Service Password Reset Email */}
      <div className="compact-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
          <div style={{ flex: "1 1 280px" }}>
            <div className="kicker">Owner Auth Integration · Live Hot-Reload</div>
            <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Password Reset Email (Forgot Password)</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
              Powers one-click self-service password reset links so customers never email anyone manually.
            </p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
            <span className={`badge ${mail?.enabled ? "up" : "warn"}`} style={{ fontSize: 13 }}>
              {!loaded ? "Loading…" : mail?.enabled ? `ACTIVE · ${String(mail.provider || "").toUpperCase()}` : "NOT CONFIGURED"}
            </span>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
              <a className="btn btn-sm" href="https://resend.com/api-keys" target="_blank" rel="noreferrer">
                Open Resend API Keys ↗
              </a>
              <a className="btn btn-sm" href="https://resend.com/domains" target="_blank" rel="noreferrer">
                Verify Domain ↗
              </a>
            </div>
          </div>
        </div>

        <div className="segmented" role="tablist" aria-label="Email transport provider" style={{ marginBottom: 12 }}>
          <button
            type="button"
            role="tab"
            aria-selected={mailProvider === "resend"}
            className={`seg-btn ${mailProvider === "resend" ? "active" : ""}`}
            onClick={() => setMailProvider("resend")}
          >
            Resend API (Recommended)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mailProvider === "smtp"}
            className={`seg-btn ${mailProvider === "smtp" ? "active" : ""}`}
            onClick={() => setMailProvider("smtp")}
          >
            Custom SMTP
          </button>
        </div>

        <form onSubmit={saveMail} style={{ display: "grid", gap: 10 }}>
          {mailProvider === "resend" ? (
            <label className="field" style={{ marginBottom: 0 }}>
              <span>Resend API Key {mail?.has_resend_api_key ? "(saved — leave blank to keep)" : ""}</span>
              <PasswordInput
                name="resend_api_key"
                autoComplete="off"
                required={!mail?.has_resend_api_key}
                placeholder={mail?.has_resend_api_key ? "Saved securely on server" : "re_..."}
                value={resendKey}
                onChange={(e) => setResendKey(e.target.value)}
              />
            </label>
          ) : (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(88px, 1fr)", gap: 10 }}>
                <label className="field" style={{ marginBottom: 0 }}>
                  <span>SMTP Host</span>
                  <input
                    type="text"
                    autoCapitalize="none"
                    autoCorrect="off"
                    placeholder="smtp.example.com"
                    value={smtpHost}
                    onChange={(e) => setSmtpHost(e.target.value)}
                    required
                  />
                </label>
                <label className="field" style={{ marginBottom: 0 }}>
                  <span>Port</span>
                  <input
                    type="number"
                    min={1}
                    max={65535}
                    value={smtpPort}
                    onChange={(e) => setSmtpPort(e.target.value)}
                    required
                  />
                </label>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 10 }}>
                <label className="field" style={{ marginBottom: 0 }}>
                  <span>SMTP Username</span>
                  <input
                    type="text"
                    autoCapitalize="none"
                    autoCorrect="off"
                    placeholder="no-reply@symoneural.com"
                    value={smtpUser}
                    onChange={(e) => setSmtpUser(e.target.value)}
                  />
                </label>
                <label className="field" style={{ marginBottom: 0 }}>
                  <span>TLS Mode</span>
                  <select value={smtpTls} onChange={(e) => setSmtpTls(e.target.value)}>
                    <option value="starttls">STARTTLS (587)</option>
                    <option value="ssl">SSL / SMTPS (465)</option>
                    <option value="none">None</option>
                  </select>
                </label>
              </div>
              <label className="field" style={{ marginBottom: 0 }}>
                <span>SMTP Password {mail?.has_smtp_password ? "(saved — leave blank to keep)" : ""}</span>
                <PasswordInput
                  name="smtp_password"
                  autoComplete="off"
                  required={false}
                  placeholder={mail?.has_smtp_password ? "Saved securely on server" : "App password"}
                  value={smtpPass}
                  onChange={(e) => setSmtpPass(e.target.value)}
                />
              </label>
            </>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
            <label className="field" style={{ marginBottom: 0 }}>
              <span>From Address</span>
              <input
                type="text"
                autoCapitalize="none"
                autoCorrect="off"
                value={mailFrom}
                onChange={(e) => setMailFrom(e.target.value)}
                required
              />
            </label>
            <label className="field" style={{ marginBottom: 0 }}>
              <span>Public Support Email</span>
              <input
                type="email"
                autoCapitalize="none"
                autoCorrect="off"
                value={supportEmail}
                onChange={(e) => setSupportEmail(e.target.value)}
                required
              />
            </label>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={mailBusy} style={{ minHeight: 38 }}>
              {mailBusy ? "Saving…" : "Save & Activate Email"}
            </button>
            {mail?.enabled && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={testBusy || mailBusy}
                onClick={sendTestEmail}
                style={{ minHeight: 38 }}
              >
                {testBusy ? "Sending…" : "Send Test Email"}
              </button>
            )}
            {mail?.enabled && (
              <button type="button" className="btn btn-sm" disabled={mailBusy} onClick={clearMail} style={{ minHeight: 38 }}>
                Disable
              </button>
            )}
          </div>
          {mailMsg.text && <div className={`notice ${mailMsg.kind}`} style={{ marginTop: 4 }}>{mailMsg.text}</div>}
        </form>
      </div>
    </div>
  );
}

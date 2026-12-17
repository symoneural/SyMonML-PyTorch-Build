import React, { useEffect, useState } from "react";
import { reqJson } from "../utils/api.js";

function GoogleIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#EA4335" d="M12 5.04c1.66 0 3.15.57 4.32 1.69l3.24-3.24C17.6 1.66 15.04.6 12 .6 7.36.6 3.35 3.26 1.4 7.13l3.77 2.93C6.06 7.34 8.79 5.04 12 5.04Z" />
      <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.51h6.47a5.53 5.53 0 0 1-2.4 3.63l3.72 2.89c2.18-2.01 3.7-4.97 3.7-8.76Z" />
      <path fill="#FBBC05" d="M5.17 14.06A6.99 6.99 0 0 1 4.8 12c0-.72.13-1.41.37-2.06L1.4 7.01A11.41 11.41 0 0 0 .6 12c0 1.84.44 3.58 1.23 5.12l3.34-3.06Z" />
      <path fill="#34A853" d="M12 23.4c3.24 0 5.95-1.07 7.93-2.9l-3.72-2.89c-1.07.72-2.44 1.15-4.21 1.15-3.21 0-5.94-2.17-6.91-5.09l-3.34 3.06C3.7 20.69 7.55 23.4 12 23.4Z" />
    </svg>
  );
}

function GitHubIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.09 3.29 9.4 7.86 10.92.58.11.79-.25.79-.56 0-.28-.01-1.02-.02-2-3.2.7-3.88-1.54-3.88-1.54-.52-1.33-1.28-1.68-1.28-1.68-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.71 1.26 3.37.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11.05 11.05 0 0 1 5.8 0c2.2-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.84 1.19 3.1 0 4.42-2.69 5.39-5.26 5.68.42.36.78 1.06.78 2.14 0 1.55-.01 2.79-.01 3.17 0 .31.21.67.8.56A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z" />
    </svg>
  );
}

/**
 * Reusable OAuth 2.1 (Google OIDC + GitHub App) sign-in / account-linking controls.
 * Uses top-level browser navigation so both desktop/mobile Safari and the SyMoNeuRaL iOS
 * WKWebView finish sign-in inside the persistent session cookie jar.
 */
export function GitHubOAuthButton({
  nextPath = "/symonchat/",
  mode = "signin",
  showDivider = true,
  onOAuthError = null,
}) {
  const [providers, setProviders] = useState(null);

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/oauth/providers")
      .then((res) => {
        if (!alive) return;
        setProviders(res?.providers || null);
      })
      .catch(() => {
        if (alive) setProviders(null);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || !onOAuthError) return;
    const qs = new URLSearchParams(window.location.search);
    const err = qs.get("oauth_error");
    if (!err) return;
    onOAuthError(err);
    qs.delete("oauth_error");
    const clean = `${window.location.pathname}${qs.toString() ? `?${qs.toString()}` : ""}${window.location.hash || ""}`;
    try {
      window.history.replaceState({}, "", clean);
    } catch {
      /* ignore */
    }
  }, [onOAuthError]);

  const google = providers?.google?.enabled ? providers.google : null;
  const github = providers?.github?.enabled ? providers.github : null;
  if (!google && !github) return null;

  function buildHref(providerInfo, fallbackPath) {
    const qs = new URLSearchParams();
    if (nextPath) qs.set("next", nextPath);
    if (mode && mode !== "signin") qs.set("mode", mode);
    return `${providerInfo.start_url || fallbackPath}?${qs.toString()}`;
  }

  return (
    <div className="oauth-auth-block">
      {google && (
        <a
          className="btn btn-oauth btn-google"
          href={buildHref(google, "/api/auth/google/start")}
          data-oauth-provider="google"
        >
          <GoogleIcon />
          <span>{mode === "link" ? "Link Google Account" : google.label || "Continue with Google"}</span>
        </a>
      )}
      {github && (
        <a
          className="btn btn-oauth btn-github"
          href={buildHref(github, "/api/auth/github/start")}
          data-oauth-provider="github"
        >
          <GitHubIcon />
          <span>{mode === "link" ? "Link GitHub Account" : github.label || "Continue with GitHub"}</span>
        </a>
      )}
      {showDivider && (
        <div className="oauth-divider" role="separator">
          <span>or use email &amp; password</span>
        </div>
      )}
    </div>
  );
}

export const OAuthProviderButtons = GitHubOAuthButton;

/**
 * Accessible password input with an inline Show / Hide toggle (works controlled or uncontrolled).
 */
export function PasswordInput({
  id,
  name = "password",
  autoComplete = "current-password",
  minLength,
  required = true,
  placeholder,
  value,
  onChange,
}) {
  const [visible, setVisible] = useState(false);
  const controlled = value !== undefined;

  return (
    <div className="pw-input-wrap">
      <input
        id={id}
        name={name}
        type={visible ? "text" : "password"}
        autoComplete={autoComplete}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        minLength={minLength}
        required={required}
        placeholder={placeholder}
        {...(controlled ? { value, onChange } : {})}
      />
      <button
        type="button"
        className="pw-toggle-btn"
        aria-label={visible ? "Hide password" : "Show password"}
        aria-pressed={visible}
        onClick={() => setVisible((v) => !v)}
      >
        {visible ? "Hide" : "Show"}
      </button>
    </div>
  );
}

/**
 * Commercial self-service password reset panel shared by SymonChat and Administration.
 * - Step 1 ("request"): Sends a single-use 30-minute reset link via POST /api/auth/forgot-password.
 * - Step 2 ("redeem"): Redeems an emailed ?setup=<token> link or manual token via POST /api/auth/setup-password.
 */
export function PasswordResetPanel({
  initialToken = "",
  initialEmail = "",
  nextPath = "/symonchat/",
  onSuccess,
  onBack,
  onMessage = null,
}) {
  const hasUrlToken = Boolean((initialToken || "").trim());
  const [step, setStep] = useState(hasUrlToken ? "redeem" : "request");
  const [email, setEmail] = useState(initialEmail || "");
  const [token, setToken] = useState(initialToken || "");
  const [pw1, setPw1] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [localMsg, setLocalMsg] = useState({ text: "", kind: "" });
  const [authMeta, setAuthMeta] = useState({
    emailEnabled: true,
    supportEmail: "support@symoneural.com",
  });

  useEffect(() => {
    if (initialToken && initialToken.trim()) {
      setToken(initialToken.trim());
      setStep("redeem");
    }
  }, [initialToken]);

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/status")
      .then((st) => {
        if (!alive || !st) return;
        setAuthMeta({
          emailEnabled: st.password_reset_email_enabled !== false,
          supportEmail: st.support_email || "support@symoneural.com",
        });
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  function emitMsg(text, kind) {
    setLocalMsg({ text, kind });
    if (onMessage) onMessage({ text, kind });
  }

  async function handleRequestReset(e) {
    e.preventDefault();
    emitMsg("", "");
    setBusy(true);
    try {
      const res = await reqJson("/api/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email: email.trim() }),
      });
      emitMsg(
        res?.message ||
          "If an account exists for that email address, a password reset link has been sent.",
        "ok",
      );
    } catch (err) {
      emitMsg(err?.message || "Could not send password reset email.", "err");
    } finally {
      setBusy(false);
    }
  }

  async function handleRedeemToken(e) {
    e.preventDefault();
    emitMsg("", "");
    if (pw1 !== pw2) {
      emitMsg("Passwords do not match.", "err");
      return;
    }
    setBusy(true);
    try {
      const res = await reqJson("/api/auth/setup-password", {
        method: "POST",
        body: JSON.stringify({ token: token.trim(), new_password: pw1 }),
      });
      setToken("");
      setPw1("");
      setPw2("");
      if (onSuccess) onSuccess(res?.email || email.trim());
    } catch (err) {
      emitMsg(err?.message || "Invalid or expired reset link.", "err");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-reset-panel" data-reset-step={step}>
      <GitHubOAuthButton
        nextPath={nextPath}
        onOAuthError={(msg) => emitMsg(msg, "err")}
      />

      {step === "request" ? (
        <form id="sc-forgot-form" onSubmit={handleRequestReset}>
          <p className="auth-reset-lead">
            Enter your account email and we&apos;ll send a single-use link to set a new password.
          </p>
          <label className="field">
            <span>Account Email</span>
            <input
              id="sc-reset-email"
              name="email"
              type="email"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="you@example.com"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={busy}
            style={{ width: "100%", minHeight: 44 }}
          >
            {busy ? "Sending reset link…" : "Send Reset Link"}
          </button>
          {!authMeta.emailEnabled && (
            <p className="auth-note" style={{ marginTop: 10 }}>
              Automated reset email is being provisioned. If you already received a one-time reset token, enter it below or contact{" "}
              <a href={`mailto:${authMeta.supportEmail}`}>{authMeta.supportEmail}</a>.
            </p>
          )}
          <div className="auth-link-row">
            <button
              type="button"
              className="auth-recover-link"
              onClick={() => {
                setStep("redeem");
                emitMsg("", "");
              }}
            >
              Already have a reset token?
            </button>
            <button
              type="button"
              className="auth-recover-link"
              onClick={() => {
                emitMsg("", "");
                if (onBack) onBack();
              }}
            >
              Back to Sign In
            </button>
          </div>
        </form>
      ) : (
        <form id="sc-recover-form" onSubmit={handleRedeemToken}>
          {hasUrlToken ? (
            <div className="auth-reset-badge" role="status">
              One-time reset link verified — choose your new password below.
            </div>
          ) : (
            <label className="field">
              <span>One-Time Reset Token</span>
              <input
                id="sc-rec-token"
                name="token"
                type="text"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                placeholder="Paste reset token"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </label>
          )}
          <label className="field">
            <span>New Password (min 8 characters)</span>
            <PasswordInput
              id="sc-rec-pw1"
              name="new_password"
              minLength={8}
              autoComplete="new-password"
              required
              value={pw1}
              onChange={(e) => setPw1(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Confirm Password</span>
            <PasswordInput
              id="sc-rec-pw2"
              name="new_password2"
              minLength={8}
              autoComplete="new-password"
              required
              value={pw2}
              onChange={(e) => setPw2(e.target.value)}
            />
          </label>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={busy}
            style={{ width: "100%", minHeight: 44 }}
          >
            {busy ? "Updating password…" : "Set New Password"}
          </button>
          <div className="auth-link-row">
            <button
              type="button"
              className="auth-recover-link"
              onClick={() => {
                setStep("request");
                emitMsg("", "");
              }}
            >
              Send a new reset email
            </button>
            <button
              type="button"
              className="auth-recover-link"
              onClick={() => {
                emitMsg("", "");
                if (onBack) onBack();
              }}
            >
              Back to Sign In
            </button>
          </div>
        </form>
      )}

      {!onMessage && localMsg.text && (
        <div className={`notice ${localMsg.kind}`} role="alert" style={{ marginTop: 12 }}>
          {localMsg.text}
        </div>
      )}
    </div>
  );
}

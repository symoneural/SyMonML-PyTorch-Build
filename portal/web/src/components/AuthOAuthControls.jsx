import React, { useEffect, useState } from "react";
import { reqJson } from "../utils/api.js";

function GitHubIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.09 3.29 9.4 7.86 10.92.58.11.79-.25.79-.56 0-.28-.01-1.02-.02-2-3.2.7-3.88-1.54-3.88-1.54-.52-1.33-1.28-1.68-1.28-1.68-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.71 1.26 3.37.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11.05 11.05 0 0 1 5.8 0c2.2-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.84 1.19 3.1 0 4.42-2.69 5.39-5.26 5.68.42.36.78 1.06.78 2.14 0 1.55-.01 2.79-.01 3.17 0 .31.21.67.8.56A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z" />
    </svg>
  );
}

/**
 * Reusable GitHub OAuth sign-in / link control.
 * Uses top-level browser navigation so both desktop/mobile Safari and the SyMoNeuRaL iOS
 * WKWebView finish GitHub sign-in inside the persistent session cookie jar.
 */
export function GitHubOAuthButton({
  nextPath = "/symonchat/",
  mode = "signin",
  showDivider = true,
  onOAuthError = null,
}) {
  const [github, setGithub] = useState(null);

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/oauth/providers")
      .then((res) => {
        if (!alive) return;
        setGithub(res?.providers?.github || null);
      })
      .catch(() => {
        if (alive) setGithub(null);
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

  if (!github?.enabled) return null;

  const qs = new URLSearchParams();
  if (nextPath) qs.set("next", nextPath);
  if (mode && mode !== "signin") qs.set("mode", mode);
  const href = `${github.start_url || "/api/auth/github/start"}?${qs.toString()}`;
  const label = mode === "link" ? "Link GitHub Account" : github.label || "Continue with GitHub";

  return (
    <div className="oauth-auth-block">
      <a className="btn btn-github" href={href} data-oauth-provider="github">
        <GitHubIcon />
        <span>{label}</span>
      </a>
      {showDivider && (
        <div className="oauth-divider" role="separator">
          <span>or use email &amp; password</span>
        </div>
      )}
    </div>
  );
}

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

import React, { useCallback, useEffect, useState } from "react";
import { reqJson } from "../utils/api.js";
import { defaultPasskeyLabel, isPasskeySupported, registerPasskey } from "../utils/passkeys.js";

/**
 * Reusable Passkey & Minimal-Storage Security panel shared by Account Settings
 * (SymonChat) and Owner Settings (Administration).
 */
export default function PasskeySecurityCard({
  user,
  nextPath = "/symonchat/",
  onUserUpdated = null,
  compact = false,
}) {
  const [passkeys, setPasskeys] = useState([]);
  const [identities, setIdentities] = useState([]);
  const [providers, setProviders] = useState({});
  const [emailMagicEnabled, setEmailMagicEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ text: "", kind: "" });

  const canPasskey = isPasskeySupported();

  const refresh = useCallback(async () => {
    if (!user) return;
    try {
      const [pkRes, idRes, stRes] = await Promise.all([
        reqJson("/api/auth/passkeys").catch(() => ({ passkeys: [] })),
        reqJson("/api/auth/oauth/identities").catch(() => ({ identities: [] })),
        reqJson("/api/auth/status").catch(() => null),
      ]);
      setPasskeys(Array.isArray(pkRes?.passkeys) ? pkRes.passkeys : []);
      setIdentities(Array.isArray(idRes?.identities) ? idRes.identities : []);
      if (stRes) {
        setProviders(stRes.oauth_providers || {});
        setEmailMagicEnabled(Boolean(stRes.passwordless_email_enabled));
        if (stRes.user && onUserUpdated) {
          onUserUpdated(stRes.user);
        }
      }
    } catch {
      /* ignore transient fetch errors */
    }
  }, [user, onUserUpdated]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  if (!user) return null;

  const hasPassword = Boolean(user.has_password);
  const linkedSet = new Set(identities.map((i) => String(i.provider || "").toLowerCase()));
  const canRemovePassword = hasPassword && (passkeys.length > 0 || linkedSet.size > 0 || emailMagicEnabled);

  async function handleAddPasskey() {
    setBusy(true);
    setMsg({ text: "", kind: "" });
    try {
      const res = await registerPasskey({ label: defaultPasskeyLabel() });
      if (res?.user && onUserUpdated) onUserUpdated(res.user);
      await refresh();
      setMsg({ text: "Passkey saved (public key only — zero password or biometrics stored).", kind: "ok" });
    } catch (err) {
      setMsg({ text: err?.message || "Could not add passkey.", kind: "err" });
    } finally {
      setBusy(false);
    }
  }

  async function handleDeletePasskey(pkId) {
    setBusy(true);
    setMsg({ text: "", kind: "" });
    try {
      await reqJson(`/api/auth/passkeys/${pkId}`, { method: "DELETE" });
      await refresh();
      setMsg({ text: "Passkey removed.", kind: "ok" });
    } catch (err) {
      setMsg({ text: err?.message || "Could not remove passkey.", kind: "err" });
    } finally {
      setBusy(false);
    }
  }

  async function handleUnlinkOAuth(provider) {
    setBusy(true);
    setMsg({ text: "", kind: "" });
    try {
      await reqJson(`/api/auth/oauth/identities/${encodeURIComponent(provider)}`, { method: "DELETE" });
      await refresh();
      setMsg({ text: `Unlinked ${provider}.`, kind: "ok" });
    } catch (err) {
      setMsg({ text: err?.message || `Could not unlink ${provider}.`, kind: "err" });
    } finally {
      setBusy(false);
    }
  }

  async function handleRemovePassword() {
    setBusy(true);
    setMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/auth/password", { method: "DELETE" });
      if (res?.user && onUserUpdated) onUserUpdated(res.user);
      await refresh();
      setMsg({ text: "Stored password erased from database. Your account is now 100% passwordless.", kind: "ok" });
    } catch (err) {
      setMsg({ text: err?.message || "Could not remove stored password.", kind: "err" });
    } finally {
      setBusy(false);
    }
  }

  const googleEnabled = Boolean(providers?.google?.enabled);
  const githubEnabled = Boolean(providers?.github?.enabled);

  return (
    <div
      className={compact ? "minimal-auth-box" : "compact-card"}
      data-passkey-security-card="1"
      style={compact ? { marginBottom: 14 } : { marginBottom: 12 }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
        <div>
          {!compact && <div className="kicker">Minimal-Storage Authentication · Zero Passwords Required</div>}
          <h3 style={{ margin: compact ? 0 : "4px 0 0", fontSize: compact ? 14 : 17 }}>
            Passkeys &amp; Passwordless Sign-In
          </h3>
        </div>
        <span className={`badge ${hasPassword ? "" : "up"}`} data-password-storage-badge="1">
          {hasPassword ? "Password Stored (Optional)" : "Zero Password Stored"}
        </span>
      </div>

      <p style={{ margin: "0 0 10px", fontSize: 12.5, color: "var(--fg-secondary)", lineHeight: 1.45 }}>
        Use Face ID, Touch ID, Security Keys, Google, or GitHub so SyMoNeuRaL stores zero passwords on disk.
      </p>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
        {canPasskey && (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            data-action="add-passkey"
            disabled={busy}
            onClick={handleAddPasskey}
          >
            {busy ? "Working…" : "+ Add Passkey (Face ID / Touch ID)"}
          </button>
        )}
        {googleEnabled && !linkedSet.has("google") && (
          <a className="btn btn-sm" href={`/api/auth/google/start?mode=link&next=${encodeURIComponent(nextPath)}`}>
            Link Google
          </a>
        )}
        {githubEnabled && !linkedSet.has("github") && (
          <a className="btn btn-sm" href={`/api/auth/github/start?mode=link&next=${encodeURIComponent(nextPath)}`}>
            Link GitHub
          </a>
        )}
        {hasPassword && (
          <button
            type="button"
            className="btn btn-sm"
            data-action="remove-password"
            disabled={busy || !canRemovePassword}
            title={
              canRemovePassword
                ? "Erase your stored scrypt password hash from SQLite"
                : "Add a Passkey or link Google/GitHub first so you never lock yourself out"
            }
            onClick={handleRemovePassword}
          >
            Remove Stored Password
          </button>
        )}
      </div>

      {passkeys.length > 0 && (
        <div style={{ display: "grid", gap: 6, marginBottom: 8 }}>
          {passkeys.map((pk) => (
            <div
              key={pk.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
                padding: "7px 10px",
                borderRadius: 8,
                border: "1px solid var(--hairline)",
                background: "var(--bg)",
                fontSize: 12.5,
              }}
            >
              <div>
                <strong>{pk.label}</strong>{" "}
                <span className="mono" style={{ color: "var(--fg-tertiary)", fontSize: 11 }}>
                  ({pk.alg === -7 ? "ES256" : "RS256"})
                </span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => handleDeletePasskey(pk.id)}
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      )}

      {identities.length > 0 && (
        <div style={{ display: "grid", gap: 6, marginBottom: 8 }}>
          {identities.map((idRow) => (
            <div
              key={`${idRow.provider}-${idRow.provider_user_id}`}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
                padding: "7px 10px",
                borderRadius: 8,
                border: "1px solid var(--hairline)",
                background: "var(--bg)",
                fontSize: 12.5,
              }}
            >
              <div>
                <strong style={{ textTransform: "capitalize" }}>{idRow.provider}</strong>{" "}
                <span className="mono" style={{ color: "var(--fg-tertiary)", fontSize: 11 }}>
                  {idRow.provider_login || idRow.provider_email}
                </span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => handleUnlinkOAuth(idRow.provider)}
              >
                Unlink
              </button>
            </div>
          ))}
        </div>
      )}

      {msg.text && (
        <div className={`notice ${msg.kind}`} role="alert" style={{ marginTop: 6 }}>
          {msg.text}
        </div>
      )}
    </div>
  );
}

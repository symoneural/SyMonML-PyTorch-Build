import React, { useEffect, useState } from "react";
import { IconClose } from "./Icons.jsx";
import { reqJson } from "../utils/api.js";

/**
 * Customer Developer API Keys Modal (`/api/billing/tokens`).
 * Issues `symon_live_...` Bearer keys scoped exclusively to `/v1/chat/completions`
 * and `/api/dot/*` (strictly blocked from `/api/admin/*` and `/api/training/*`).
 */
export default function ApiKeysDialog({ open, onClose }) {
  const [tokens, setTokens] = useState([]);
  const [label, setLabel] = useState("Production App");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [createdSecret, setCreatedSecret] = useState("");
  const [copied, setCopied] = useState("");
  const [error, setError] = useState("");

  async function refreshTokens() {
    setLoading(true);
    setError("");
    try {
      const data = await reqJson("/api/billing/tokens");
      setTokens(data?.tokens || []);
    } catch (err) {
      setError(err?.message || "Could not load API keys.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (open) {
      setCreatedSecret("");
      setCopied("");
      refreshTokens();
    }
  }, [open]);

  async function handleCreate(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setCreatedSecret("");
    try {
      const data = await reqJson("/api/billing/tokens", {
        method: "POST",
        body: JSON.stringify({ label: label.trim() || "Symon API Key" }),
      });
      setCreatedSecret(data?.token?.token || "");
      setLabel("");
      await refreshTokens();
    } catch (err) {
      setError(err?.message || "Failed to create API key.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevoke(id) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await reqJson(`/api/billing/tokens/${id}`, { method: "DELETE" });
      await refreshTokens();
    } catch (err) {
      setError(err?.message || "Failed to revoke key.");
    } finally {
      setBusy(false);
    }
  }

  function copyText(key, value) {
    if (!value) return;
    navigator.clipboard?.writeText(value).then(() => {
      setCopied(key);
      setTimeout(() => setCopied(""), 2000);
    }).catch(() => {});
  }

  if (!open) return null;

  const sampleCurl = `curl https://symoneural.com/v1/chat/completions \\\n  -H "Authorization: Bearer ${createdSecret || "symon_live_YOUR_KEY"}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"model":"symon","messages":[{"role":"user","content":"Hello"}],"stream":false}'`;

  return (
    <div
      id="sc-apikeys-modal"
      className="modal-backdrop open"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="modal-card" role="dialog" aria-modal="true" aria-labelledby="apikeys-title">
        <div className="modal-head">
          <div>
            <h2 id="apikeys-title">Developer API Keys</h2>
            <span className="modal-sub">OpenAI-compatible `/v1/chat/completions` &amp; Symon Dot · metered from your token wallet</span>
          </div>
          <button type="button" className="bar-icon-btn" onClick={onClose} aria-label="Close API Keys dialog">
            <IconClose />
          </button>
        </div>

        <form onSubmit={handleCreate} style={{ display: "flex", gap: 8, marginBottom: 14, flexWrap: "wrap" }}>
          <input
            type="text"
            className="select-field"
            style={{ flex: "1 1 220px" }}
            placeholder="Key label (e.g. CLI, Python Agent, Mobile)"
            maxLength={64}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Creating…" : "Create API Key"}
          </button>
        </form>

        {createdSecret && (
          <div className="notice ok" style={{ marginBottom: 14 }}>
            <div style={{ fontWeight: 600, marginBottom: 6 }}>Save this secret key now — it will not be shown again:</div>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <code className="mono" style={{ fontSize: 12, wordBreak: "break-all" }}>{createdSecret}</code>
              <button type="button" className="btn btn-sm" onClick={() => copyText("secret", createdSecret)}>
                {copied === "secret" ? "Copied" : "Copy Key"}
              </button>
            </div>
          </div>
        )}

        {error && (
          <div className="notice err" style={{ marginBottom: 12 }} role="alert">
            {error}
          </div>
        )}

        <div className="compact-card" style={{ marginBottom: 14, padding: "12px 14px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
            <span className="kicker">Quick cURL Test</span>
            <button type="button" className="btn btn-sm" onClick={() => copyText("curl", sampleCurl)}>
              {copied === "curl" ? "Copied" : "Copy cURL"}
            </button>
          </div>
          <pre className="mono" style={{ margin: 0, fontSize: 11.5, overflowX: "auto", color: "var(--fg-secondary)" }}>
            {sampleCurl}
          </pre>
        </div>

        <div className="admin-list" style={{ gap: 6 }}>
          {loading && <div className="modal-sub">Loading keys…</div>}
          {!loading && tokens.length === 0 && (
            <div className="modal-sub">No active API keys yet. Create one above to call Symon programmatically.</div>
          )}
          {tokens.map((t) => (
            <div key={t.id} className="admin-row" style={{ padding: "9px 11px" }}>
              <div className="admin-row-main">
                <div className="admin-row-title">{t.label}</div>
                <div className="admin-row-meta">
                  <span className="mono badge">{t.token_prefix}…</span>
                  <span className="badge">{t.revoked_utc ? "revoked" : "active · chat"}</span>
                  {t.last_used_utc && <span className="badge">used {String(t.last_used_utc).slice(0, 10)}</span>}
                </div>
              </div>
              {!t.revoked_utc && (
                <div className="admin-row-actions">
                  <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => handleRevoke(t.id)}>
                    Revoke
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

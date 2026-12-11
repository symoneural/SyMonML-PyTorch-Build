import React, { useState } from "react";
import { IconClose } from "./Icons.jsx";
import { reqJson } from "../utils/api.js";

/**
 * Commercial B2B Private AI Appliance & Enterprise Inquiry Modal (`POST /api/commercial/inquiries`).
 */
export default function CommercialInquiryModal({ open, defaultTier = "Private AI Appliance ($500 setup + $150/mo)", onClose }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [company, setCompany] = useState("");
  const [tier, setTier] = useState(defaultTier);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [submitted, setSubmitted] = useState(false);

  if (!open) return null;

  async function handleSubmit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await reqJson("/api/commercial/inquiries", {
        method: "POST",
        body: JSON.stringify({ name, email, company, tier, notes }),
      });
      setSubmitted(true);
    } catch (err) {
      setError(err?.message || "Could not submit inquiry.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      id="sc-inquiry-modal"
      className="modal-backdrop open"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="modal-card" style={{ maxWidth: 520 }} role="dialog" aria-modal="true" aria-labelledby="inq-title">
        <div className="modal-head">
          <div>
            <h2 id="inq-title">Private Local AI &amp; B2B Setup</h2>
            <span className="modal-sub">SymonSaysLLC · Zero cloud leakage · Turnkey on-prem SymonStack</span>
          </div>
          <button type="button" className="bar-icon-btn" onClick={onClose} aria-label="Close inquiry modal">
            <IconClose />
          </button>
        </div>

        {submitted ? (
          <div className="notice ok">
            Inquiry saved for <strong>{email}</strong>. SymonSaysLLC reviews every request directly from the admin console.
          </div>
        ) : (
          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 10 }}>
            <label className="field">
              <span>Your Name</span>
              <input type="text" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Alex Morgan" />
            </label>
            <label className="field">
              <span>Work Email</span>
              <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="alex@company.com" />
            </label>
            <label className="field">
              <span>Company / Team</span>
              <input type="text" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Optional" />
            </label>
            <label className="field">
              <span>Deployment Package</span>
              <select className="select-field" value={tier} onChange={(e) => setTier(e.target.value)}>
                <option value="Private AI Appliance ($500 setup + $150/mo)">Private AI Node Setup ($500 setup + $150/mo)</option>
                <option value="Dedicated SymonStack Appliance ($2,500 + $500/mo)">Turnkey B2B Server + Support ($2,500 + $500/mo)</option>
                <option value="Custom Vertical Symon Dot + API">Custom Symon Dot + Developer API Integration</option>
              </select>
            </label>
            <label className="field">
              <span>Use Case &amp; Requirements</span>
              <textarea
                rows={3}
                className="select-field"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Documents, internal code assistant, offline compliance, seat count..."
              />
            </label>
            {error && <div className="notice err" role="alert">{error}</div>}
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Sending…" : "Request Deployment Quote"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

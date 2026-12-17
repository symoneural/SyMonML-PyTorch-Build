import React from "react";
import { handleLinkClick } from "../nav/destinations.js";
import { PRIVACY_BADGE_LABELS } from "../utils/chatStorage.js";
import { PasswordInput } from "./AuthOAuthControls.jsx";
import PasskeySecurityCard from "./PasskeySecurityCard.jsx";

export function ChatSettingsModal({
  open,
  onClose,
  activeModelLabel,
  commissionedModels,
  modelsLoaded,
  chatStatus,
  selectedModel,
  onSelectModel,
  maxTokens,
  onMaxTokensChange,
  temperature,
  onTemperatureChange,
}) {
  return (
    <div
      id="settings-pop"
      className={`modal-backdrop ${open ? "open" : ""}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-labelledby="settings-label">
        <div className="modal-head">
          <div>
            <h2 id="settings-label">Generation Parameters</h2>
            <span className="modal-sub">{activeModelLabel}</span>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Done
          </button>
        </div>
        {(commissionedModels.length > 0 || modelsLoaded) && (
          <label className="field">
            <span>Model</span>
            <select
              id="sc-model-select"
              className="select-field"
              value={selectedModel}
              onChange={(e) => onSelectModel(e.target.value)}
            >
              <option value="">
                Default ({activeModelLabel}{chatStatus.active_model_enabled === false ? " · disabled" : ""})
              </option>
              {commissionedModels.map((cm) => (
                <option key={cm.id} value={cm.id}>
                  {cm.name} ({cm.servable ? "ready" : "weights pending"})
                </option>
              ))}
            </select>
            {modelsLoaded && commissionedModels.length === 0 && (
              <div className="notice err" style={{ marginTop: 8 }}>
                All models are currently disabled in Administration → Models.
              </div>
            )}
          </label>
        )}
        <label className="field">
          <span>Max Tokens</span>
          <input
            id="sc-max-tokens"
            type="number"
            min={16}
            max={4096}
            value={maxTokens}
            onChange={(e) => onMaxTokensChange(e.target.value)}
          />
        </label>
        <label className="field" style={{ marginBottom: 0 }}>
          <span>Temperature (0.0 – 1.5)</span>
          <input
            id="sc-temp"
            type="number"
            step={0.1}
            min={0}
            max={1.5}
            value={temperature}
            onChange={(e) => onTemperatureChange(e.target.value)}
          />
        </label>
      </div>
    </div>
  );
}

export function ChatAccountModal({
  open,
  onClose,
  user,
  mcpPrivacyMode,
  pwCurrent,
  onPwCurrentChange,
  pwNew1,
  onPwNew1Change,
  pwNew2,
  onPwNew2Change,
  pwMsg,
  onSubmitPassword,
  onUserUpdated = null,
}) {
  const hasPassword = Boolean(user?.has_password);
  return (
    <div
      id="account-pop"
      className={`modal-backdrop ${open ? "open" : ""}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card" style={{ maxWidth: 460 }} role="dialog" aria-modal="true" aria-labelledby="account-label">
        <div className="modal-head">
          <div>
            <h2 id="account-label">Account &amp; Security</h2>
            <span className="modal-sub">{user?.email || ""}</span>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Done
          </button>
        </div>
        <div className="suggest-meta-row" style={{ marginBottom: 14 }}>
          <span className="badge">{user?.role || "customer"}</span>
          <span>Default egress: {PRIVACY_BADGE_LABELS[mcpPrivacyMode] || "Web + MCP"}</span>
          <a href="/terms/" onClick={(e) => handleLinkClick(e, "/terms/", true)}>
            Terms
          </a>
          <a href="/privacy/" onClick={(e) => handleLinkClick(e, "/privacy/", true)}>
            Privacy
          </a>
        </div>
        <PasskeySecurityCard
          user={user}
          nextPath="/symonchat/"
          onUserUpdated={onUserUpdated}
          compact
        />
        <form id="sc-change-pw-form" onSubmit={onSubmitPassword}>
          <div style={{ fontSize: 12, fontWeight: 600, color: "var(--fg-secondary)", marginBottom: 8 }}>
            {hasPassword ? "Change Optional Password" : "Set Optional Password (Any Characters, 8–256)"}
          </div>
          {hasPassword && (
            <label className="field">
              <span>Current Password</span>
              <PasswordInput
                id="sc-cur-pw"
                name="current_password"
                autoComplete="current-password"
                required
                value={pwCurrent}
                onChange={(e) => onPwCurrentChange(e.target.value)}
              />
            </label>
          )}
          <label className="field">
            <span>New Password (min 8 characters)</span>
            <PasswordInput
              id="sc-new-pw1"
              name="new_password"
              minLength={8}
              autoComplete="new-password"
              required
              value={pwNew1}
              onChange={(e) => onPwNew1Change(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Confirm New Password</span>
            <PasswordInput
              id="sc-new-pw2"
              name="new_password2"
              minLength={8}
              autoComplete="new-password"
              required
              value={pwNew2}
              onChange={(e) => onPwNew2Change(e.target.value)}
            />
          </label>
          {pwMsg.text && (
            <div className={`notice ${pwMsg.kind}`} role="alert" style={{ marginBottom: 10 }}>
              {pwMsg.text}
            </div>
          )}
          <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 42 }}>
            {hasPassword ? "Update Password" : "Set Optional Password"}
          </button>
        </form>
      </div>
    </div>
  );
}

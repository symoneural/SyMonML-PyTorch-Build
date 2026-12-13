import React from "react";

export default function AdminModals({
  confirmModelToggle,
  setConfirmModelToggle,
  modelToggleBusy,
  modelToggleNote,
  setModelToggleNote,
  applyModelToggle,
  confirmSwitch,
  setConfirmSwitch,
  settingsBusy,
  applyCustomerChatSwitch,
  addUserOpen,
  setAddUserOpen,
  handleCreateUser,
  grantTarget,
  setGrantTarget,
  handleGrantTokens,
}) {
  return (
    <>
      {confirmModelToggle && (
        <div
          className="modal-backdrop open"
          onClick={(e) => {
            if (e.target === e.currentTarget && !modelToggleBusy) setConfirmModelToggle(null);
          }}
        >
          <div className="modal-card" style={{ maxWidth: 460 }} role="dialog" aria-label="Confirm model activation change">
            <div className="modal-head">
              <div>
                <h2>{confirmModelToggle.targetEnabled ? `Enable ${confirmModelToggle.model.name}?` : `Disable ${confirmModelToggle.model.name}?`}</h2>
                <span className="modal-sub mono">{confirmModelToggle.model.id}</span>
              </div>
              <button type="button" className="btn btn-sm" disabled={modelToggleBusy} onClick={() => setConfirmModelToggle(null)}>
                Cancel
              </button>
            </div>
            <p style={{ fontSize: 13, color: "var(--fg-secondary)", margin: "0 0 10px" }}>
              {confirmModelToggle.targetEnabled
                ? "Activating marks this model as commissioned and enabled in the site-wide registry."
                : "Disabling marks this model inactive in the site-wide registry without deleting weights or logs on disk."}
            </p>
            <label className="field" style={{ marginBottom: 14 }}>
              <span>Commissioning note (optional, recorded in audit log)</span>
              <input
                type="text"
                value={modelToggleNote}
                onChange={(e) => setModelToggleNote(e.target.value)}
                placeholder="e.g. Verified holdout + Q4_K_M export"
              />
            </label>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn btn-sm" disabled={modelToggleBusy} onClick={() => setConfirmModelToggle(null)}>
                Cancel
              </button>
              <button
                type="button"
                id="btn-confirm-model-toggle"
                className={`btn btn-sm ${confirmModelToggle.targetEnabled ? "btn-primary" : "btn-danger"}`}
                disabled={modelToggleBusy}
                onClick={applyModelToggle}
              >
                {modelToggleBusy ? "Saving…" : confirmModelToggle.targetEnabled ? "Confirm: Enable" : "Confirm: Disable"}
              </button>
            </div>
          </div>
        </div>
      )}

      <div
        className={`modal-backdrop ${confirmSwitch ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget && !settingsBusy) setConfirmSwitch(null);
        }}
      >
        <div
          className="modal-card"
          style={{ maxWidth: 440 }}
          role="dialog"
          aria-labelledby="customer-chat-confirm-title"
          aria-describedby="customer-chat-confirm-body"
        >
          <div className="modal-head">
            <h2 id="customer-chat-confirm-title">
              {confirmSwitch?.target ? "Turn Customer Chat ON?" : "Turn Customer Chat OFF?"}
            </h2>
            <button
              type="button"
              className="btn btn-sm"
              disabled={settingsBusy}
              onClick={() => setConfirmSwitch(null)}
            >
              Cancel
            </button>
          </div>
          <div id="customer-chat-confirm-body" style={{ padding: "0 4px", fontSize: 13.5, lineHeight: 1.45 }}>
            {confirmSwitch?.target ? (
              <>
                <p>
                  Turning Customer Chat <strong>ON</strong> re-opens new chat generations for signed-in customers.
                  Metering and streaming behavior return to normal.
                </p>
                <p>
                  Already-paused tabs will refresh their state on focus and re-enable the composer.
                </p>
              </>
            ) : (
              <>
                <p>
                  Turning Customer Chat <strong>OFF</strong> will refuse every new customer-facing chat generation server-side.
                  Requests spend no tokens and start no model or tool work.
                </p>
                <p>
                  Already-streaming responses finish normally. Sign-in, chat history, administration, and training stay online.
                  Owners and admins continue to bypass the switch for quality probes.
                </p>
              </>
            )}
          </div>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 14 }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={settingsBusy}
              onClick={() => setConfirmSwitch(null)}
            >
              Cancel
            </button>
            <button
              id="btn-customer-chat-confirm"
              type="button"
              className="btn btn-primary"
              disabled={settingsBusy}
              onClick={() => confirmSwitch && applyCustomerChatSwitch(confirmSwitch.target)}
            >
              {settingsBusy ? "Applying…" : confirmSwitch?.target ? "Confirm: Turn ON" : "Confirm: Turn OFF"}
            </button>
          </div>
        </div>
      </div>

      <div
        className={`modal-backdrop ${addUserOpen ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setAddUserOpen(false);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-label="Add User">
          <div className="modal-head">
            <h2>Add User</h2>
            <button type="button" className="btn btn-sm" onClick={() => setAddUserOpen(false)}>
              Close
            </button>
          </div>
          <form onSubmit={handleCreateUser}>
            <label className="field">
              <span>Email</span>
              <input name="email" type="email" autoCapitalize="none" autoCorrect="off" required />
            </label>
            <label className="field">
              <span>Role</span>
              <select name="role" className="select-field" defaultValue="customer">
                <option value="customer">customer</option>
                <option value="member">member</option>
                <option value="admin">admin</option>
              </select>
            </label>
            <label className="field">
              <span>Initial Password (optional)</span>
              <input name="password" type="password" minLength={8} placeholder="Leave blank for invite link" />
            </label>
            <button type="submit" className="btn btn-primary" style={{ width: "100%", minHeight: 42 }}>
              Create User
            </button>
          </form>
        </div>
      </div>

      <div
        className={`modal-backdrop ${grantTarget ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setGrantTarget(null);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-label="Grant Tokens">
          <div className="modal-head">
            <div>
              <h2>Grant Tokens</h2>
              <span className="modal-sub">{grantTarget?.email}</span>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setGrantTarget(null)}>
              Close
            </button>
          </div>
          <form onSubmit={handleGrantTokens}>
            <label className="field">
              <span>Tokens</span>
              <input name="tokens" type="number" min={1} max={50000000} defaultValue={100000} required />
            </label>
            <label className="field">
              <span>Note</span>
              <input name="note" type="text" defaultValue="Admin complimentary grant" />
            </label>
            <button type="submit" className="btn btn-primary" style={{ width: "100%", minHeight: 42 }}>
              Grant Tokens
            </button>
          </form>
        </div>
      </div>
    </>
  );
}

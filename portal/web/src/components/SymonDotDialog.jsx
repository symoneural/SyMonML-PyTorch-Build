import React, { useEffect, useState } from "react";
import { IconClose } from "./Icons.jsx";
import { reqJson } from "../utils/api.js";

/**
 * Symon Dot ("Meet Your Dot") Persistent Agent Workspace Dialog.
 */
export default function SymonDotDialog({ open, onClose, onBalanceChange }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  const [dotName, setDotName] = useState("Symon Dot");
  const [dotPersona, setDotPersona] = useState("");
  const [proactive, setProactive] = useState(true);

  const [taskTitle, setTaskTitle] = useState("");
  const [taskInstructions, setTaskInstructions] = useState("");
  const [taskUrl, setTaskUrl] = useState("");
  const [manualPrompt, setManualPrompt] = useState("");

  async function refreshDot() {
    setLoading(true);
    setError("");
    try {
      const d = await reqJson("/api/dot");
      setData(d);
      setDotName(d?.dot?.name || "Symon Dot");
      setDotPersona(d?.dot?.persona || "");
      setProactive(Boolean(d?.dot?.proactive_enabled));
      if (typeof d?.balance_tokens === "number") onBalanceChange?.(d.balance_tokens);
    } catch (err) {
      setError(err?.message || "Could not load Symon Dot state.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      refreshDot();
    }
  }, [open]);

  async function handleSaveProfile(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await reqJson("/api/dot", {
        method: "PUT",
        body: JSON.stringify({
          name: dotName,
          persona: dotPersona,
          proactive_enabled: proactive,
        }),
      });
      setStatusMsg("Saved Dot profile.");
      await refreshDot();
    } catch (err) {
      setError(err?.message || "Could not save Dot profile.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddTask(e) {
    e.preventDefault();
    if (busy || !taskTitle.trim() || !taskInstructions.trim()) return;
    setBusy(true);
    setError("");
    try {
      await reqJson("/api/dot/tasks", {
        method: "POST",
        body: JSON.stringify({
          title: taskTitle.trim(),
          instructions: taskInstructions.trim(),
          target_url: taskUrl.trim(),
          cadence_minutes: 60,
        }),
      });
      setTaskTitle("");
      setTaskInstructions("");
      setTaskUrl("");
      setStatusMsg("Background task scheduled.");
      await refreshDot();
    } catch (err) {
      setError(err?.message || "Could not add Dot task.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunTick(promptText = "", taskId = null) {
    if (busy) return;
    setBusy(true);
    setError("");
    setStatusMsg("Running Symon Dot check…");
    try {
      const d = await reqJson("/api/dot/tick", {
        method: "POST",
        body: JSON.stringify({ prompt: promptText, task_id: taskId }),
      });
      if (d?.ok === false) {
        setError(d?.detail || "Symon Dot tick did not complete.");
        setStatusMsg("");
      } else {
        setManualPrompt("");
        setStatusMsg(d?.tokens_used ? `Dot note recorded (${d.tokens_used} tokens metered).` : (d?.detail || "Done."));
        await refreshDot();
      }
    } catch (err) {
      setError(err?.message || "Symon Dot check failed.");
      setStatusMsg("");
    } finally {
      setBusy(false);
    }
  }

  async function handleDecide(approvalId, decision) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await reqJson(`/api/dot/approvals/${approvalId}/decide`, {
        method: "POST",
        body: JSON.stringify({ decision }),
      });
      setStatusMsg(`Action ${decision === "approve" ? "approved" : "denied"}.`);
      await refreshDot();
    } catch (err) {
      setError(err?.message || "Approval update failed.");
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  const pendingApprovals = (data?.approvals || []).filter((a) => a.status === "pending");

  return (
    <div
      id="sc-dot-modal"
      className="modal-backdrop open"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="modal-card" style={{ maxWidth: 740 }} role="dialog" aria-modal="true" aria-labelledby="dot-title">
        <div className="modal-head">
          <div>
            <h2 id="dot-title">Meet Your Dot · Symon Dot</h2>
            <span className="modal-sub">
              Always-on read-only companion · queues external actions for your approval · balance {data?.balance_tokens ?? 0} tok
            </span>
          </div>
          <button type="button" className="bar-icon-btn" onClick={onClose} aria-label="Close Symon Dot">
            <IconClose />
          </button>
        </div>

        {error && <div className="notice err" style={{ marginBottom: 12 }} role="alert">{error}</div>}
        {statusMsg && <div className="notice ok" style={{ marginBottom: 12 }}>{statusMsg}</div>}

        <div className="compact-card" style={{ marginBottom: 12, padding: "12px 14px" }}>
          <form onSubmit={handleSaveProfile} style={{ display: "grid", gap: 8 }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <input
                type="text"
                className="select-field"
                style={{ flex: "1 1 180px" }}
                value={dotName}
                onChange={(e) => setDotName(e.target.value)}
                placeholder="Dot name"
              />
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input type="checkbox" checked={proactive} onChange={(e) => setProactive(e.target.checked)} />
                Proactive hourly sweep
              </label>
              <button type="submit" className="btn btn-sm" disabled={busy}>Save Dot</button>
            </div>
            <input
              type="text"
              className="select-field"
              value={dotPersona}
              onChange={(e) => setDotPersona(e.target.value)}
              placeholder="Persona & focus instructions"
            />
          </form>
        </div>

        <div className="compact-card" style={{ marginBottom: 12, padding: "12px 14px" }}>
          <div className="kicker" style={{ marginBottom: 6 }}>Run Immediate Dot Check</div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              type="text"
              className="select-field"
              style={{ flex: "1 1 240px" }}
              value={manualPrompt}
              onChange={(e) => setManualPrompt(e.target.value)}
              placeholder="e.g. Summarize next steps cleanly, or draft a partner reply (queued for approval)"
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || loading}
              onClick={() => handleRunTick(manualPrompt)}
            >
              {busy ? "Running…" : "Run Check Now"}
            </button>
          </div>
        </div>

        {pendingApprovals.length > 0 && (
          <div className="compact-card" style={{ marginBottom: 12, padding: "12px 14px" }}>
            <div className="kicker" style={{ marginBottom: 6 }}>Pending Approvals ({pendingApprovals.length})</div>
            <div className="admin-list" style={{ gap: 6 }}>
              {pendingApprovals.map((a) => (
                <div key={a.id} className="admin-row" style={{ padding: "8px 10px" }}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">{a.action_summary}</div>
                    {a.action_payload && (
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>{a.action_payload}</div>
                    )}
                  </div>
                  <div className="admin-row-actions">
                    <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => handleDecide(a.id, "approve")}>Approve</button>
                    <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => handleDecide(a.id, "deny")}>Deny</button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="compact-card" style={{ marginBottom: 12, padding: "12px 14px" }}>
          <div className="kicker" style={{ marginBottom: 6 }}>Schedule Background Read-Only Task</div>
          <form onSubmit={handleAddTask} style={{ display: "grid", gap: 8 }}>
            <input type="text" className="select-field" placeholder="Task title (e.g. Monitor status page)" value={taskTitle} onChange={(e) => setTaskTitle(e.target.value)} />
            <input type="text" className="select-field" placeholder="Instructions (read-only checks or draft generation)" value={taskInstructions} onChange={(e) => setTaskInstructions(e.target.value)} />
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <input type="url" className="select-field" style={{ flex: "1 1 220px" }} placeholder="Optional public https:// URL" value={taskUrl} onChange={(e) => setTaskUrl(e.target.value)} />
              <button type="submit" className="btn btn-sm" disabled={busy || !taskTitle.trim() || !taskInstructions.trim()}>Add Task</button>
            </div>
          </form>
        </div>

        <div className="kicker" style={{ marginBottom: 6 }}>Working Notes ({(data?.notes || []).length})</div>
        <div className="admin-list" style={{ gap: 6 }}>
          {(data?.notes || []).length === 0 && (
            <div className="modal-sub">No working notes yet. Run a Dot check above to write your first note.</div>
          )}
          {(data?.notes || []).map((n) => (
            <div key={n.id} className="admin-row" style={{ padding: "8px 10px" }}>
              <div className="admin-row-main">
                <div className="admin-row-title">{n.title}</div>
                <div style={{ fontSize: 12.5, color: "var(--fg-secondary)", whiteSpace: "pre-wrap", marginTop: 2 }}>{n.content}</div>
                <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginTop: 3 }}>
                  {n.created_utc} · {n.tokens_used || 0} tok
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

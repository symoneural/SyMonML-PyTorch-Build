import React from "react";
import { formatDateShort } from "../utils/formatters.js";

export default function AdminFeedbackTab({
  feedbackInbox,
  fbStatusFilter,
  setFbStatusFilter,
  fbCategoryFilter,
  setFbCategoryFilter,
  fbQuery,
  setFbQuery,
  fbDrafts,
  setFbDrafts,
  fbSavingId,
  onSaveTriage,
}) {
  const q = fbQuery.trim().toLowerCase();
  const visible = (feedbackInbox.items || []).filter((it) => {
    if (fbStatusFilter !== "all" && it.status !== fbStatusFilter) return false;
    if (fbCategoryFilter !== "all" && it.category !== fbCategoryFilter) return false;
    if (q) {
      const hay = [it.ticket_ref, it.title, it.description, it.user_email, it.admin_note]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  return (
    <section id="admin-feedback-inbox" aria-label="Customer Feedback Inbox">
      <div className="compact-card" style={{ marginBottom: 12 }}>
        <div className="kicker">Centralized Owner &amp; Admin Inbox · Zero-Token /suggest</div>
        <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Feedback &amp; Suggestions</h2>
        <div className="filter-strip" role="group" aria-label="Filter feedback by status">
          {[
            { id: "all", label: `All (${feedbackInbox.total || 0})` },
            { id: "new", label: `New (${feedbackInbox.counts?.new || 0})` },
            { id: "triaged", label: `Triaged (${feedbackInbox.counts?.triaged || 0})` },
            { id: "in_progress", label: `In Progress (${feedbackInbox.counts?.in_progress || 0})` },
            { id: "resolved", label: `Resolved (${feedbackInbox.counts?.resolved || 0})` },
            { id: "declined", label: `Declined (${feedbackInbox.counts?.declined || 0})` },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              className={`chip ${fbStatusFilter === f.id ? "active" : ""}`}
              onClick={() => setFbStatusFilter(f.id)}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
          <input
            id="admin-feedback-search"
            type="search"
            className="plugin-search"
            style={{ marginBottom: 0, flex: "1 1 220px" }}
            placeholder="Search ticket, title, summary, or user email…"
            value={fbQuery}
            onChange={(e) => setFbQuery(e.target.value)}
          />
          <select
            id="admin-feedback-category"
            className="select-field"
            style={{ width: "auto", minWidth: 160 }}
            value={fbCategoryFilter}
            onChange={(e) => setFbCategoryFilter(e.target.value)}
          >
            <option value="all">All Categories</option>
            <option value="feature_request">Feature Request</option>
            <option value="bug_report">Bug Report</option>
            <option value="improvement">Improvement</option>
            <option value="general_feedback">General Feedback</option>
          </select>
        </div>
      </div>

      {feedbackInbox.error && <div className="notice err">{feedbackInbox.error}</div>}

      {!feedbackInbox.loaded ? (
        <div className="notice">Loading feedback inbox…</div>
      ) : visible.length === 0 ? (
        <div className="notice">No feedback items match this filter.</div>
      ) : (
        <div className="admin-list">
          {visible.map((it) => {
            const draft = fbDrafts[it.id] || {};
            const curStatus = draft.status ?? it.status;
            const curNote = draft.admin_note ?? it.admin_note ?? "";
            return (
              <div className="admin-row feedback-inbox-row" key={it.id} data-feedback-ref={it.ticket_ref}>
                <div className="admin-row-main" style={{ width: "100%" }}>
                  <div className="admin-row-meta" style={{ marginBottom: 4 }}>
                    <span className="badge mono">{it.ticket_ref}</span>
                    <span className="badge">{it.category_label}</span>
                    <span className={`badge ${it.status === "resolved" ? "up" : it.status === "new" ? "warn" : ""}`}>
                      {it.status_label || it.status}
                    </span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                      {it.user_email} · {formatDateShort(it.created_utc)}
                    </span>
                  </div>
                  <div className="admin-row-title">{it.title}</div>
                  <p style={{ margin: "4px 0 8px", fontSize: 13, color: "var(--fg-secondary)", whiteSpace: "pre-wrap" }}>
                    {it.description}
                  </p>
                  {it.conversation_consent ? (
                    <details className="feedback-conv-ref">
                      <summary>
                        Conversation reference shared ({it.conversation_title || it.conversation_id || "SymonChat"})
                      </summary>
                      <pre className="feedback-excerpt-pre">{it.conversation_excerpt || "(empty excerpt)"}</pre>
                    </details>
                  ) : (
                    <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginBottom: 8 }}>
                      Conversation reference not shared (customer did not opt in)
                    </div>
                  )}
                  <div className="feedback-triage-bar">
                    <select
                      className="select-field"
                      style={{ width: "auto", minHeight: 34 }}
                      aria-label={`Status for ${it.ticket_ref}`}
                      value={curStatus}
                      onChange={(e) =>
                        setFbDrafts((prev) => ({
                          ...prev,
                          [it.id]: { ...prev[it.id], status: e.target.value },
                        }))
                      }
                    >
                      <option value="new">New</option>
                      <option value="triaged">Triaged</option>
                      <option value="in_progress">In Progress</option>
                      <option value="resolved">Resolved</option>
                      <option value="declined">Declined</option>
                    </select>
                    <input
                      type="text"
                      className="feedback-note-input"
                      placeholder="Internal note for Garrett & Ben…"
                      value={curNote}
                      onChange={(e) =>
                        setFbDrafts((prev) => ({
                          ...prev,
                          [it.id]: { ...prev[it.id], admin_note: e.target.value },
                        }))
                      }
                    />
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={fbSavingId === it.id}
                      onClick={() => onSaveTriage(it)}
                    >
                      {fbSavingId === it.id ? "Saving…" : "Save"}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

import React, { useEffect, useState } from "react";

const CATEGORIES = [
  { id: "feature_request", label: "Feature Request" },
  { id: "bug_report", label: "Bug Report" },
  { id: "improvement", label: "Improvement" },
  { id: "general_feedback", label: "General Feedback" },
];

function fmtTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toISOString().slice(0, 16).replace("T", " ") + "Z";
  } catch {
    return iso;
  }
}

/**
 * Compact inline feedback & /suggest confirmation card rendered inside Symon's
 * assistant turn. Always consumes 0 tokens and requires explicit user opt-in
 * before attaching conversation context.
 */
export default function SuggestCard({
  suggestState,
  onSubmitDraft,
  onCancelDraft,
  onPickPromptCategory,
  recentSubmissions = [],
}) {
  const mode = suggestState?.mode || "confirm";
  const [category, setCategory] = useState(suggestState?.category || "feature_request");
  const [title, setTitle] = useState(suggestState?.title || "");
  const [description, setDescription] = useState(suggestState?.description || "");
  const [consent, setConsent] = useState(Boolean(suggestState?.conversationConsent));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showMine, setShowMine] = useState(false);

  useEffect(() => {
    setCategory(suggestState?.category || "feature_request");
    setTitle(suggestState?.title || "");
    setDescription(suggestState?.description || "");
    setConsent(Boolean(suggestState?.conversationConsent));
    setError("");
  }, [
    suggestState?.mode,
    suggestState?.category,
    suggestState?.title,
    suggestState?.description,
    suggestState?.conversationConsent,
  ]);

  if (!suggestState) return null;

  if (mode === "cancelled") {
    return (
      <div className="suggest-card suggest-cancelled">
        <span className="suggest-sub">Suggestion draft discarded. Nothing was sent.</span>
      </div>
    );
  }

  if (mode === "submitted" && suggestState.ticket) {
    const t = suggestState.ticket;
    return (
      <div className="suggest-card suggest-submitted" data-suggest-ticket={t.ticket_ref}>
        <div className="suggest-card-head">
          <div className="suggest-card-title-row">
            <span className="status-dot ok" />
            <strong>Submitted to Garrett &amp; Ben</strong>
            <span className="badge mono">{t.ticket_ref}</span>
          </div>
          <span className="badge">{t.status_label || t.status}</span>
        </div>
        <div className="suggest-meta-row">
          <span className="badge">{t.category_label || t.category}</span>
          <span className="mono">{fmtTime(t.created_utc)}</span>
          <span>{t.conversation_consent ? "Conversation reference attached" : "No conversation context shared"}</span>
        </div>
        <div className="suggest-summary-title">{t.title}</div>
        <div className="suggest-summary-desc">{t.description}</div>
      </div>
    );
  }

  if (mode === "prompt") {
    return (
      <div className="suggest-card" data-suggest-mode="prompt">
        <div className="suggest-card-head">
          <div className="suggest-card-title-row">
            <strong>/suggest Feedback</strong>
            <span className="badge up">0 tokens</span>
          </div>
          {recentSubmissions.length > 0 && (
            <button
              type="button"
              className="code-card-btn"
              onClick={() => setShowMine((v) => !v)}
            >
              {showMine ? "Hide mine" : `My feedback (${recentSubmissions.length})`}
            </button>
          )}
        </div>
        <p className="suggest-sub">
          Choose a focus or simply type your feature idea, bug, improvement, or feedback below.
        </p>
        <div className="composer-seg-group suggest-cat-strip" role="group" aria-label="Suggestion category">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`composer-pill-btn ${suggestState.categoryHint === c.id ? "active" : ""}`}
              onClick={() => onPickPromptCategory?.(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
        {showMine && recentSubmissions.length > 0 && (
          <ul className="suggest-history-list">
            {recentSubmissions.slice(0, 6).map((it) => (
              <li key={it.id} className="suggest-history-item">
                <div className="suggest-history-top">
                  <span className="mono">{it.ticket_ref}</span>
                  <strong>{it.title}</strong>
                  <span className={`badge ${it.status === "resolved" ? "up" : ""}`}>
                    {it.status_label || it.status}
                  </span>
                </div>
                <div className="suggest-history-sub">
                  <span>{it.category_label}</span>
                  <span className="mono">{fmtTime(it.created_utc)}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }

  async function handleConfirm(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await onSubmitDraft?.({
        category,
        title: title.trim(),
        description: description.trim(),
        conversationConsent: Boolean(consent),
      });
    } catch (err) {
      setError(err?.message || "Could not submit suggestion.");
    } finally {
      setBusy(false);
    }
  }

  const refCount = Number(suggestState.convMessageCount || 0);

  return (
    <form className="suggest-card" data-suggest-mode="confirm" onSubmit={handleConfirm}>
      <div className="suggest-card-head">
        <div className="suggest-card-title-row">
          <strong>Confirm Suggestion</strong>
          <span className="badge up">0 tokens</span>
        </div>
        <button
          type="button"
          className="code-card-btn"
          disabled={busy}
          onClick={() => onCancelDraft?.()}
        >
          Cancel
        </button>
      </div>

      <div className="composer-seg-group suggest-cat-strip" role="group" aria-label="Category">
        {CATEGORIES.map((c) => (
          <button
            key={c.id}
            type="button"
            data-suggest-category={c.id}
            aria-pressed={String(category === c.id)}
            className={`composer-pill-btn ${category === c.id ? "active" : ""}`}
            onClick={() => setCategory(c.id)}
          >
            {c.label}
          </button>
        ))}
      </div>

      <label className="suggest-field">
        <span>Title</span>
        <input
          type="text"
          className="suggest-input"
          required
          minLength={4}
          maxLength={160}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Concise summary"
        />
      </label>

      <label className="suggest-field">
        <span>Details</span>
        <textarea
          className="suggest-textarea"
          rows={3}
          required
          minLength={8}
          maxLength={4000}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Context, steps, or expected outcome"
        />
      </label>

      {refCount > 0 && (
        <label className="suggest-consent-row">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
          />
          <span>
            Include conversation reference ({refCount} message{refCount === 1 ? "" : "s"}
            {suggestState.convTitle ? ` · "${suggestState.convTitle}"` : ""}) for Garrett &amp; Ben
          </span>
        </label>
      )}

      {error && (
        <div className="notice err" style={{ marginTop: 8, marginBottom: 4 }} role="alert">
          {error}
        </div>
      )}

      <div className="suggest-actions">
        <button
          type="submit"
          className="btn btn-primary btn-sm suggest-submit-btn"
          disabled={busy}
        >
          {busy ? "Sending..." : "Confirm & Submit (0 tokens)"}
        </button>
      </div>
    </form>
  );
}

import React, { useEffect, useState } from "react";
import { IconClose, IconCopy } from "./Icons.jsx";
import { reqJson } from "../utils/api.js";
import { isSuggestFlowTurn } from "../utils/chatStorage.js";

/** Only what the server keeps anyway; sending less keeps uploads and reasoning off the wire too. */
function shareableMessages(messages) {
  const list = Array.isArray(messages) ? messages : [];
  return list.map((m, idx) => ({
    role: m.role,
    content: typeof m.content === "string" ? m.content : "",
    meta: m.meta,
    appCards: m.appCards,
    toolExecutions: m.toolExecutions,
    suggestState: isSuggestFlowTurn(list, idx) ? { mode: "x" } : undefined,
    guestAuthPrompt: m.guestAuthPrompt || undefined,
    uploadPreview: m.uploadPreview ? "1" : undefined,
    attachedFileNames: Array.isArray(m.attachedFileNames) && m.attachedFileNames.length ? ["1"] : undefined,
  }));
}

/**
 * Share a conversation as a read-only link anyone can open. The link points at a copy taken now;
 * "Update link" refreshes that copy, "Stop sharing" makes the link stop working.
 */
export default function ShareChatDialog({ open, conversation, onClose, onShareChange }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (open) {
      setError("");
      setCopied(false);
      setNotice("");
    }
  }, [open]);

  if (!open || !conversation) return null;
  const share = conversation.share || null;
  const link = share ? `${window.location.origin}${share.url}` : "";
  const changedSinceShare = share && share.messageCount !== (conversation.messages || []).length;

  async function run(action) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (err) {
      if (err?.status === 404 && share) {
        onShareChange?.(conversation.id, null);
        setError("That link had already stopped working. Create a new one if you still want to share.");
      } else {
        setError(err?.message || "Sharing failed. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  const body = () => JSON.stringify({ title: conversation.title || "", messages: shareableMessages(conversation.messages) });

  const create = () =>
    run(async () => {
      const made = await reqJson("/api/chat/shares", { method: "POST", body: body() });
      onShareChange?.(conversation.id, { id: made.id, url: made.url, messageCount: conversation.messages.length });
    });

  const update = () =>
    run(async () => {
      const made = await reqJson(`/api/chat/shares/${share.id}`, { method: "PUT", body: body() });
      onShareChange?.(conversation.id, { id: made.id, url: made.url, messageCount: conversation.messages.length });
      setNotice("Link updated to this chat as it is now.");
    });

  const stop = () =>
    run(async () => {
      await reqJson(`/api/chat/shares/${share.id}`, { method: "DELETE" });
      onShareChange?.(conversation.id, null);
      setNotice("Sharing stopped. The link no longer works.");
    });

  function copyLink() {
    navigator.clipboard
      ?.writeText(link)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      })
      .catch(() => {});
  }

  return (
    <div
      id="sc-share-modal"
      className="modal-backdrop open"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="modal-card share-card" role="dialog" aria-modal="true" aria-labelledby="share-title">
        <div className="modal-head">
          <div>
            <h2 id="share-title">Share chat</h2>
            <span className="modal-sub">Anyone with the link can read a copy of this chat.</span>
          </div>
          <button type="button" className="bar-icon-btn" onClick={onClose} aria-label="Close share dialog">
            <IconClose />
          </button>
        </div>

        {share ? (
          <>
            <div className="share-link-row">
              <input id="sc-share-link" className="select-field mono" readOnly value={link} onFocus={(e) => e.target.select()} />
              <button id="btn-share-copy" type="button" className="btn btn-primary btn-sm" onClick={copyLink}>
                <IconCopy width={14} height={14} /> {copied ? "Copied" : "Copy link"}
              </button>
            </div>
            <div className="share-actions">
              {changedSinceShare && (
                <button id="btn-share-update" type="button" className="btn btn-sm" disabled={busy} onClick={update}>
                  Update link to latest
                </button>
              )}
              <button id="btn-share-stop" type="button" className="btn btn-sm" disabled={busy} onClick={stop}>
                Stop sharing
              </button>
            </div>
          </>
        ) : (
          <button id="btn-share-create" type="button" className="btn btn-primary" disabled={busy} onClick={create}>
            {busy ? "Creating link…" : "Create link"}
          </button>
        )}

        <p className="share-fine-print">
          The link shows the chat as it is when you share it. Attachments, reasoning and your account details aren't
          included. You can stop sharing at any time.
        </p>
        {notice && <p className="share-notice" role="status">{notice}</p>}
        {error && <p className="share-error" role="alert">{error}</p>}
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { IconDownload, IconEye } from "./Icons.jsx";

export function StickerAttachmentCard({ sticker, onOpenArtifact }) {
  if (!sticker || !sticker.url) return null;
  const isImage = sticker.kind === "image";
  const defaultTitle = isImage ? "Generated Image" : "Symon Sticker";
  return (
    <div className={`sigil-card ${isImage ? "generated-image-card" : "sticker-card"}`}>
      <div className="code-card-head">
        <div className="sigil-card-head-left">
          <span className="sigil-card-title">{sticker.alt || defaultTitle}</span>
          <span className="asst-mode-tag">{sticker.matte || "PNG"}</span>
        </div>
        <div className="code-card-actions">
          <a
            className="code-card-btn icon-only accent"
            href={sticker.url}
            download={isImage ? "symon-image.png" : "symon-sticker.png"}
            title="Download PNG"
            aria-label="Download PNG"
          >
            <IconDownload />
          </a>
          {onOpenArtifact && (
            <button
              type="button"
              className="code-card-btn icon-only"
              title="Open in Canvas"
              aria-label="Open in Canvas"
              onClick={() =>
                onOpenArtifact({
                  lang: "png",
                  code: sticker.url,
                  title: sticker.alt || defaultTitle,
                })
              }
            >
              <IconEye />
            </button>
          )}
        </div>
      </div>
      <div className={isImage ? "generated-image-frame" : "sigil-inline-frame"}>
        <img src={sticker.url} alt={sticker.alt || defaultTitle} />
      </div>
    </div>
  );
}

export function ThinkingTrace({
  reasoning,
  streaming = false,
  hasAnswer = false,
  effort = "moderate",
  startedAtMs = null,
}) {
  const [expanded, setExpanded] = useState(streaming && !hasAnswer);
  const [elapsedSec, setElapsedSec] = useState("0.0");

  useEffect(() => {
    if (!streaming || hasAnswer) return undefined;
    setExpanded(true);
    const t0 = startedAtMs || Date.now();
    const id = setInterval(() => {
      setElapsedSec(((Date.now() - t0) / 1000).toFixed(1));
    }, 100);
    return () => clearInterval(id);
  }, [streaming, hasAnswer, startedAtMs]);

  useEffect(() => {
    if (hasAnswer && streaming === false) {
      setExpanded(false);
    }
  }, [hasAnswer, streaming]);

  const trimmed = String(reasoning || "").trim();
  if (!trimmed && !(streaming && !hasAnswer)) return null;

  const wordCount = trimmed ? trimmed.split(/\s+/).length : 0;
  const active = streaming && !hasAnswer;
  const effortLabel = effort ? String(effort).toLowerCase() : "";

  return (
    <div className={`thinking-card ${active ? "active" : ""}`}>
      <button
        type="button"
        className="thinking-toggle"
        aria-expanded={String(expanded)}
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="thinking-toggle-left">
          {active ? (
            <span className="thinking-pulse" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
          ) : (
            <span className={`thinking-chevron ${expanded ? "open" : ""}`} aria-hidden="true">
              ›
            </span>
          )}
          <span className="thinking-label">
            {active
              ? (effortLabel ? `Thinking (${effortLabel})` : "Thinking…")
              : "Thought process"}
          </span>
          <span className="thinking-meta-pill">
            {active
              ? `${elapsedSec}s`
              : `${effortLabel ? `${effortLabel} · ` : ""}${wordCount ? `${wordCount}w` : ""}`.replace(/ · $/, "")}
          </span>
        </span>
        <span className="thinking-toggle-hint">
          {expanded ? "Hide" : "Show"}
        </span>
      </button>
      {expanded && trimmed && <div className="thinking-body">{trimmed}</div>}
    </div>
  );
}

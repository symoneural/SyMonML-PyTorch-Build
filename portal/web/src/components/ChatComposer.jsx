import React, { useEffect, useRef, useState } from "react";
import { IconClose, IconImage, IconPlus, IconSend, IconStop } from "./Icons.jsx";

const SLASH_COMMANDS = [
  {
    cmd: "/suggest",
    label: "/suggest",
    desc: "Organize & send a feature request, bug report, improvement, or feedback",
    badge: "0 tokens",
  },
];

const EFFORT_LEVELS = [
  {
    id: "moderate",
    label: "Moderate",
    tooltip: "Balanced reasoning — concise step-by-step verification (1× token rate)",
  },
  {
    id: "high",
    label: "High",
    tooltip: "Thorough reasoning — deeper multi-step check for code and math (1× token rate)",
  },
  {
    id: "ultra",
    label: "Ultra",
    tooltip: "Maximum reasoning depth & extended pass scheduling (1.5× token weight)",
  },
];

const WORKSPACE_MODES = [
  { id: "auto", label: "Chat" },
  { id: "code", label: "Code" },
  { id: "sigil", label: "Sigils" },
  { id: "image", label: "Image" },
];

export default function ChatComposer({
  value,
  onChange,
  onSend,
  onOpenPlugins,
  streaming = false,
  placeholder = "Message Symon…",
  buildNote = "",
  inputRef = null,
  disabled = false,
  disabledPlaceholder = "Chat is temporarily unavailable.",
  disabledNote = "",
  statusLabel = "",
  statusTone = "ok",
  mode = "auto",
  onModeChange,
  reasoningEnabled = true,
  onToggleReasoning,
  reasoningEffort = "moderate",
  onEffortChange,
  attachedImage = null,
  onPickImage,
  onClearImage,
  modelOptions = [],
  selectedModel = "",
  onSelectModel,
  defaultModelLabel = "Symon 27B",
  mcpPrivacyMode = "standard",
  onPrivacyModeChange,
}) {
  const fileInputRef = useRef(null);
  const localInputRef = useRef(null);
  const resolvedInputRef = inputRef || localInputRef;
  const [slashDismissed, setSlashDismissed] = useState(false);

  const slashMatch = !disabled ? /^\/([a-z0-9_-]*)$/i.exec(String(value || "")) : null;
  const slashQuery = slashMatch ? slashMatch[1].toLowerCase() : "";
  const matchedSlash =
    slashMatch && !slashDismissed
      ? SLASH_COMMANDS.filter((c) => c.cmd.slice(1).startsWith(slashQuery))
      : [];

  // Smooth auto-resize so multiline prompts expand seamlessly without tiny fixed scrollboxes
  useEffect(() => {
    const el = resolvedInputRef?.current;
    if (!el) return;
    if (!value) {
      el.style.height = "";
      el.style.overflowY = "hidden";
      return;
    }
    el.style.height = "auto";
    const nextH = Math.min(Math.max(el.scrollHeight, 38), 168);
    el.style.height = `${nextH}px`;
    el.style.overflowY = el.scrollHeight > 168 ? "auto" : "hidden";
  }, [value, resolvedInputRef]);

  function acceptSlash(cmd) {
    setSlashDismissed(false);
    onChange?.(`${cmd} `);
    setTimeout(() => resolvedInputRef?.current?.focus(), 0);
  }

  function handleKeyDown(e) {
    if (matchedSlash.length > 0) {
      if (e.key === "Escape") {
        e.preventDefault();
        setSlashDismissed(true);
        return;
      }
      if (e.key === "Tab") {
        e.preventDefault();
        acceptSlash(matchedSlash[0].cmd);
        return;
      }
      if (e.key === "Enter" && !e.shiftKey && String(value || "").trim().toLowerCase() !== matchedSlash[0].cmd) {
        e.preventDefault();
        acceptSlash(matchedSlash[0].cmd);
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!disabled) onSend?.();
    }
  }

  function handleFileChange(e) {
    const file = e.target.files?.[0];
    if (file && onPickImage) {
      onPickImage(file);
    }
    e.target.value = "";
  }

  return (
    <div className="composer-bar">
      <div className="composer-wrap">
        {attachedImage && (
          <div className="composer-attach-row">
            <div className="composer-attach-chip">
              <img src={attachedImage.dataUrl} alt={attachedImage.name || "Upload"} />
              <div className="composer-attach-meta">
                <strong>{attachedImage.name || "Image attached"}</strong>
                <span>{mode === "sigil" ? "Sticker cutout (CPU)" : "Ask Symon 27B (Vision)"}</span>
              </div>
              {onModeChange && (
                <button
                  type="button"
                  className="composer-pill-btn"
                  style={{ marginRight: 4 }}
                  onClick={() => onModeChange(mode === "sigil" ? "auto" : "sigil")}
                >
                  {mode === "sigil" ? "Ask 27B" : "Sticker"}
                </button>
              )}
              <button
                type="button"
                className="bar-icon-btn"
                aria-label="Remove attached image"
                onClick={() => onClearImage?.()}
              >
                <IconClose />
              </button>
            </div>
          </div>
        )}

        <div className="composer-mode-bar" aria-label="Studio workspace mode">
          <div className={`composer-seg-group ${disabled ? "disabled" : ""}`} role="group" aria-label="Mode">
            {WORKSPACE_MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`composer-pill-btn ${mode === m.id ? "active" : ""}`}
                data-studio-mode={m.id}
                aria-pressed={String(mode === m.id)}
                disabled={disabled}
                onClick={() => onModeChange?.(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
          {mode !== "auto" && (
            <span className="composer-mode-hint hide-sm">
              {mode === "sigil"
                ? "Vector Symoji SVG or photo cutout"
                : mode === "image"
                ? "SSD-1B image generation"
                : "Code generation & live preview"}
            </span>
          )}
        </div>

        <div className={`composer composer-claude ${disabled ? "composer-disabled" : ""}`}>
          {matchedSlash.length > 0 && (
            <div id="sc-slash-menu" className="slash-menu" role="listbox" aria-label="Slash commands">
              {matchedSlash.map((item) => (
                <button
                  key={item.cmd}
                  type="button"
                  role="option"
                  aria-selected="true"
                  data-slash-cmd={item.cmd}
                  className="slash-menu-item active"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    acceptSlash(item.cmd);
                  }}
                >
                  <div className="slash-menu-main">
                    <span className="slash-menu-cmd mono">{item.label}</span>
                    <span className="slash-menu-desc">{item.desc}</span>
                  </div>
                  <span className="badge up">{item.badge}</span>
                </button>
              ))}
            </div>
          )}
          <textarea
            id="sc-input"
            ref={resolvedInputRef}
            rows={1}
            value={value}
            onChange={(e) => {
              setSlashDismissed(false);
              onChange?.(e.target.value);
            }}
            onKeyDown={handleKeyDown}
            disabled={disabled}
            aria-disabled={disabled ? "true" : "false"}
            placeholder={disabled ? disabledPlaceholder : placeholder}
          />

          <div className="composer-toolbar">
            <div
              className={`composer-toolbar-left composer-action-rail ${disabled ? "disabled" : ""}`}
              aria-label="Tools, attachments, reasoning, and model controls"
            >
              <button
                id="btn-sc-plugins"
                type="button"
                className="plugin-trigger composer-icon-btn"
                title="Tools (Web search, Code, Sigils, Connectors)"
                aria-label="Open Tools"
                onClick={onOpenPlugins}
              >
                <IconPlus />
              </button>
              <input
                ref={fileInputRef}
                id="sc-file-upload"
                type="file"
                accept="image/*"
                hidden
                onChange={handleFileChange}
              />
              <button
                id="btn-sc-upload"
                type="button"
                className="plugin-trigger composer-icon-btn"
                title={mode === "sigil" ? "Upload photo for instant CPU sticker cutout" : "Attach image for Symon 27B vision"}
                aria-label="Upload image for sticker"
                disabled={disabled}
                onClick={() => fileInputRef.current?.click()}
              >
                <IconImage />
              </button>

              <span className="composer-rail-sep" aria-hidden="true" />

              <div className="composer-reasoning-cluster" role="group" aria-label="Reasoning control">
                <button
                  id="btn-reasoning-toggle"
                  type="button"
                  role="switch"
                  aria-checked={String(Boolean(reasoningEnabled))}
                  className={`reasoning-switch ${reasoningEnabled ? "on" : "off"}`}
                  disabled={disabled}
                  onClick={() => onToggleReasoning?.(!reasoningEnabled)}
                  title={
                    reasoningEnabled
                      ? "Step-by-step reasoning enabled — switch to Direct mode for faster unannotated replies"
                      : "Direct responses (no exposed thought trace) — click to enable step-by-step Reasoning"
                  }
                >
                  <span className="reasoning-switch-dot" aria-hidden="true" />
                  <span>{reasoningEnabled ? "Reason" : "Direct"}</span>
                </button>

                {reasoningEnabled && (
                  <div className="effort-seg-group" role="group" aria-label="Effort">
                    {EFFORT_LEVELS.map((lvl) => (
                      <button
                        key={lvl.id}
                        type="button"
                        data-effort-level={lvl.id}
                        aria-pressed={String(reasoningEffort === lvl.id)}
                        aria-label={`${lvl.label} — ${lvl.tooltip}`}
                        title={lvl.tooltip}
                        className={`effort-pill-btn ${reasoningEffort === lvl.id ? "active" : ""}`}
                        disabled={disabled}
                        onClick={() => onEffortChange?.(lvl.id)}
                      >
                        {lvl.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {(onPrivacyModeChange || onSelectModel) && (
                <div className="composer-selectors">
                  {onPrivacyModeChange && (
                    <select
                      id="composer-privacy-select"
                      className="composer-model-select"
                      aria-label="Tool privacy & data egress mode"
                      disabled={disabled}
                      value={mcpPrivacyMode}
                      onChange={(e) => onPrivacyModeChange(e.target.value)}
                      title="Data egress tier: Web + Remote MCP (all tools), Direct Fetch Only (local stdio fetchers; no 3rd-party AI MCPs), Offline CPU (zero external network), or Off (model only)"
                    >
                      <option value="standard">Web + MCP</option>
                      <option value="direct_web">Direct Web</option>
                      <option value="zero_egress">Local Only</option>
                      <option value="offline">Tools Off</option>
                    </select>
                  )}

                  {onSelectModel && (
                    <select
                      id="composer-model-select"
                      className="composer-model-select"
                      aria-label="Model"
                      disabled={disabled}
                      value={selectedModel}
                      onChange={(e) => onSelectModel(e.target.value)}
                    >
                      <option value="">{defaultModelLabel}</option>
                      {modelOptions
                        .filter((cm) => cm && cm.id && cm.name !== defaultModelLabel)
                        .map((cm) => (
                          <option key={cm.id} value={cm.id}>
                            {cm.name}
                          </option>
                        ))}
                    </select>
                  )}
                </div>
              )}
            </div>

            <button
              id="btn-sc-send"
              type="button"
              className={`send-circle ${streaming ? "stop" : ""} ${!streaming && !String(value || "").trim() && !attachedImage ? "is-empty" : ""}`}
              title={disabled ? "Chat disabled" : streaming ? "Stop generating" : "Send message"}
              aria-label={disabled ? "Chat disabled" : streaming ? "Stop" : "Send"}
              disabled={disabled && !streaming}
              onClick={onSend}
            >
              {streaming ? <IconStop /> : <IconSend />}
            </button>
          </div>
        </div>

        <div className={`composer-foot ${!streaming && !disabled && statusTone === "ok" ? "is-idle" : ""}`}>
          <div id="sc-build-note" className="composer-build-note">
            <span>{disabled && disabledNote ? disabledNote : buildNote}</span>
          </div>
          <span
            id="sc-foot-status"
            data-chat-tone={statusTone}
            data-chat-disabled={disabled ? "1" : "0"}
            className={`composer-status tone-${statusTone}`}
          >
            {statusLabel || (streaming ? "streaming..." : disabled ? "Disabled" : "Ready")}
          </span>
        </div>
      </div>
    </div>
  );
}

import React, { useEffect, useRef, useState } from "react";
import {
  IconCalculator,
  IconChat,
  IconClose,
  IconImage,
  IconPaperclip,
  IconPlus,
  IconRoute,
  IconSend,
  IconStop,
} from "./Icons.jsx";

const SLASH_COMMANDS = [
  {
    cmd: "/suggest",
    label: "/suggest",
    desc: "Organize & send a feature request, bug report, improvement, or feedback",
    badge: "0 tokens",
  },
];

const PRIVACY_LABELS = {
  standard: "Web + MCP",
  direct_web: "Direct Web",
  zero_egress: "Local Only",
  offline: "Tools Off",
};

export default function ChatComposer({
  value,
  onChange,
  onSend,
  onOpenPlugins,
  onOpenRavenCalc = null,
  onStartSuggest,
  streaming = false,
  placeholder = "Ask Symon anything…",
  buildNote = "",
  inputRef = null,
  disabled = false,
  disabledPlaceholder = "Chat is temporarily unavailable.",
  disabledNote = "",
  statusLabel = "",
  statusTone = "ok",
  attachedImage = null,
  onPickImage,
  onClearImage,
  attachedFiles = [],
  onPickFile,
  onClearFile,
  mcpPrivacyMode = "standard",
  onFocusInput = null,
}) {
  const imageInputRef = useRef(null);
  const fileInputRef = useRef(null);
  const plusWrapRef = useRef(null);
  const localInputRef = useRef(null);
  const resolvedInputRef = inputRef || localInputRef;
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [plusOpen, setPlusOpen] = useState(false);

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
    const nextH = Math.min(Math.max(el.scrollHeight, 40), 168);
    el.style.height = `${nextH}px`;
    el.style.overflowY = el.scrollHeight > 168 ? "auto" : "hidden";
  }, [value, resolvedInputRef]);

  useEffect(() => {
    if (!plusOpen) return undefined;
    const onDocDown = (e) => {
      if (plusWrapRef.current && !plusWrapRef.current.contains(e.target)) {
        setPlusOpen(false);
      }
    };
    const onEsc = (e) => {
      if (e.key === "Escape") setPlusOpen(false);
    };
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onEsc);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onEsc);
    };
  }, [plusOpen]);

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
      if (!disabled) {
        setPlusOpen(false);
        onSend?.();
      }
    }
  }

  function handleImageInputChange(e) {
    const file = e.target.files?.[0];
    if (file && onPickImage) {
      onPickImage(file);
    }
    e.target.value = "";
  }

  function handleFileInputChange(e) {
    const file = e.target.files?.[0];
    if (file && onPickFile) {
      onPickFile(file);
    }
    e.target.value = "";
  }

  const hasAttachments = Boolean(attachedImage) || (Array.isArray(attachedFiles) && attachedFiles.length > 0);
  const hasSendable = Boolean(String(value || "").trim()) || hasAttachments;

  return (
    <div className="composer-bar">
      <div className="composer-wrap">
        {hasAttachments && (
          <div className="composer-attach-row">
            {attachedImage && (
              <div className="composer-attach-chip">
                <img src={attachedImage.dataUrl} alt={attachedImage.name || "Photo attachment"} />
                <div className="composer-attach-meta">
                  <strong>{attachedImage.name || "Photo attached"}</strong>
                  <span>Ask about this photo or request a sticker cutout</span>
                </div>
                <button
                  type="button"
                  className="bar-icon-btn"
                  aria-label="Remove attached photo"
                  onClick={() => onClearImage?.()}
                >
                  <IconClose />
                </button>
              </div>
            )}
            {Array.isArray(attachedFiles) &&
              attachedFiles.map((f, idx) => (
                <div key={`${f.name}-${idx}`} className="composer-attach-chip">
                  <span className="composer-file-badge" aria-hidden="true">
                    <IconPaperclip />
                  </span>
                  <div className="composer-attach-meta">
                    <strong>{f.name}</strong>
                    <span>{f.sizeLabel || "File attached"}</span>
                  </div>
                  <button
                    type="button"
                    className="bar-icon-btn"
                    aria-label={`Remove ${f.name}`}
                    onClick={() => onClearFile?.(idx)}
                  >
                    <IconClose />
                  </button>
                </div>
              ))}
          </div>
        )}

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
            rows={value ? 1 : 4}
            value={value}
            onChange={(e) => {
              setSlashDismissed(false);
              onChange?.(e.target.value);
            }}
            onFocus={() => onFocusInput?.()}
            onKeyDown={handleKeyDown}
            disabled={disabled}
            aria-disabled={disabled ? "true" : "false"}
            placeholder={disabled ? disabledPlaceholder : placeholder}
          />

          <input
            ref={imageInputRef}
            id="sc-image-upload"
            type="file"
            accept="image/*"
            hidden
            onChange={handleImageInputChange}
          />
          <input
            ref={fileInputRef}
            id="sc-file-upload"
            type="file"
            accept=".txt,.md,.py,.js,.ts,.tsx,.jsx,.json,.csv,.html,.css,.sql,.rs,.swift,.yaml,.yml,.xml,.toml,.sh,.c,.h,.cpp"
            hidden
            onChange={handleFileInputChange}
          />

          <div className="composer-toolbar">
            <div ref={plusWrapRef} className="composer-plus-wrap">
              <button
                id="btn-sc-plugins"
                type="button"
                className={`plugin-trigger composer-icon-btn ${plusOpen ? "active" : ""}`}
                title="Attach photos & files, manage MCP connectors & tools"
                aria-label="Attach files and open tools"
                aria-haspopup="menu"
                aria-expanded={String(plusOpen)}
                onClick={() => setPlusOpen((v) => !v)}
              >
                <IconPlus />
              </button>

              {plusOpen && (
                <div id="sc-plus-menu" className="plus-menu" role="menu" aria-label="Attachments, connectors, and tools">
                  <button
                    id="plus-attach-photo"
                    type="button"
                    role="menuitem"
                    className="plus-menu-item"
                    disabled={disabled}
                    onClick={() => {
                      setPlusOpen(false);
                      imageInputRef.current?.click();
                    }}
                  >
                    <IconImage />
                    <span className="plus-menu-text">
                      <strong>Attach photo</strong>
                      <span>Vision Q&amp;A or sticker cutout</span>
                    </span>
                  </button>

                  {onPickFile && (
                    <button
                      id="plus-attach-file"
                      type="button"
                      role="menuitem"
                      className="plus-menu-item"
                      disabled={disabled}
                      onClick={() => {
                        setPlusOpen(false);
                        fileInputRef.current?.click();
                      }}
                    >
                      <IconPaperclip />
                      <span className="plus-menu-text">
                        <strong>Attach file</strong>
                        <span>Code, Markdown, JSON, CSV, text</span>
                      </span>
                    </button>
                  )}

                  <button
                    id="plus-open-ravencalc"
                    type="button"
                    role="menuitem"
                    className="plus-menu-item"
                    disabled={disabled}
                    onClick={() => {
                      setPlusOpen(false);
                      onOpenRavenCalc?.();
                    }}
                  >
                    <IconCalculator />
                    <span className="plus-menu-text">
                      <strong>RavenCalc</strong>
                      <span>Calculus, algebra &amp; interactive graphs</span>
                    </span>
                  </button>

                  <button
                    id="plus-open-connectors"
                    type="button"
                    role="menuitem"
                    className="plus-menu-item"
                    onClick={() => {
                      setPlusOpen(false);
                      onOpenPlugins?.();
                    }}
                  >
                    <IconRoute />
                    <span className="plus-menu-text">
                      <strong>Connectors &amp; tools</strong>
                      <span>MCP integrations · {PRIVACY_LABELS[mcpPrivacyMode] || "Web + MCP"}</span>
                    </span>
                  </button>

                  {onStartSuggest && (
                    <button
                      id="plus-start-suggest"
                      type="button"
                      role="menuitem"
                      className="plus-menu-item"
                      onClick={() => {
                        setPlusOpen(false);
                        onStartSuggest();
                      }}
                    >
                      <IconChat />
                      <span className="plus-menu-text">
                        <strong>Feedback (/suggest)</strong>
                        <span>Feature requests &amp; bugs · 0 tokens</span>
                      </span>
                    </button>
                  )}
                </div>
              )}

              {mcpPrivacyMode && mcpPrivacyMode !== "standard" && (
                <button
                  type="button"
                  className="composer-privacy-pill"
                  onClick={onOpenPlugins}
                  title="Change tool data egress setting"
                >
                  {PRIVACY_LABELS[mcpPrivacyMode] || mcpPrivacyMode}
                </button>
              )}
            </div>

            <button
              id="btn-sc-send"
              type="button"
              className={`send-circle ${streaming ? "stop" : ""} ${!streaming && !hasSendable ? "is-empty" : ""}`}
              title={disabled ? "Chat disabled" : streaming ? "Stop generating" : "Send message"}
              aria-label={disabled ? "Chat disabled" : streaming ? "Stop" : "Send"}
              disabled={disabled && !streaming}
              onClick={() => {
                setPlusOpen(false);
                onSend?.();
              }}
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

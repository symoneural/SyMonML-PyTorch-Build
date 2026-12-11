import React, { useEffect, useRef } from "react";

/**
 * Reusable Apple-dark ChatComposer bottom task bar.
 * Canonical layout: [+] plugins on left · auto-growing input in center · [↑/■] send/stop on right.
 *
 * When `disabled` is true (e.g. the Administration-controlled Customer Chat switch
 * is OFF), the textarea and both control buttons become non-interactive, the
 * placeholder swaps to `disabledPlaceholder`, and the footer shows `disabledNote`
 * in place of the normal build-note. The server independently refuses any such
 * request, so this is purely a usability cue and never load-bearing security.
 */
export default function ChatComposer({
  value,
  onChange,
  onSend,
  onOpenPlugins,
  streaming = false,
  buildNote = "",
  placeholder = "Message Symon…",
  inputRef: externalInputRef = null,
  disabled = false,
  disabledPlaceholder = "Chat is temporarily unavailable.",
  disabledNote = "",
  statusLabel = "",
  statusTone = "",
}) {
  const internalRef = useRef(null);
  const textareaRef = externalInputRef || internalRef;

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [value, textareaRef]);

  const effectivePlaceholder = disabled ? disabledPlaceholder : placeholder;
  const showStop = streaming && !disabled;
  const resolvedTone = statusTone || (disabled ? "warn" : "ok");
  const resolvedStatus = statusLabel || (disabled ? "Chat paused" : streaming ? "Streaming..." : "Ready");

  return (
    <div className={`composer-bar${disabled ? " composer-bar-disabled" : ""}`}>
      <div className="composer-wrap">
        <div className="composer">
          <button
            id="btn-sc-plugins"
            type="button"
            className="bar-icon-btn plugin-trigger"
            title={disabled ? disabledPlaceholder : "Plugins"}
            aria-label="Plugins"
            aria-haspopup="dialog"
            aria-controls="sc-plugins"
            onClick={onOpenPlugins}
            disabled={disabled}
          >
            +
          </button>
          <textarea
            ref={textareaRef}
            id="sc-input"
            rows={1}
            aria-label="Message Symon"
            aria-disabled={disabled ? "true" : undefined}
            placeholder={effectivePlaceholder}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (disabled) {
                // Swallow Enter while disabled so stale typing never dispatches a send.
                if (e.key === "Enter") e.preventDefault();
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                onSend();
              }
            }}
            disabled={disabled}
            readOnly={disabled}
          />
          <button
            id="btn-sc-send"
            type="button"
            className={`send-circle ${showStop ? "stop" : ""}`}
            title={disabled ? disabledPlaceholder : showStop ? "Stop generating" : "Send message"}
            aria-label={disabled ? disabledPlaceholder : showStop ? "Stop generating" : "Send message"}
            onClick={() => {
              if (disabled) return;
              onSend();
            }}
            disabled={disabled}
          >
            {showStop ? "■" : "↑"}
          </button>
        </div>
        <div className="composer-foot">
          <span id="sc-build-note" className="composer-build-note">
            {disabled && disabledNote ? disabledNote : buildNote}
          </span>
          <span
            id="sc-foot-status"
            className={`mono composer-status tone-${resolvedTone}`}
            data-chat-disabled={disabled ? "1" : "0"}
            data-chat-tone={resolvedTone}
          >
            <span className={`status-dot ${resolvedTone}`} aria-hidden="true" />
            <span>{resolvedStatus}</span>
          </span>
        </div>
      </div>
    </div>
  );
}

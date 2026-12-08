import React, { useEffect, useRef } from "react";

/**
 * Reusable Apple-dark ChatComposer bottom task bar.
 * Canonical layout: [+] plugins on left · auto-growing input in center · [↑/■] send/stop on right.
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
}) {
  const internalRef = useRef(null);
  const textareaRef = externalInputRef || internalRef;

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [value, textareaRef]);

  return (
    <div className="composer-bar">
      <div className="composer-wrap">
        <div className="composer">
          <button
            id="btn-sc-plugins"
            type="button"
            className="bar-icon-btn plugin-trigger"
            title="Plugins"
            aria-label="Plugins"
            aria-haspopup="dialog"
            aria-controls="sc-plugins"
            onClick={onOpenPlugins}
          >
            +
          </button>
          <textarea
            ref={textareaRef}
            id="sc-input"
            rows={1}
            aria-label="Message Symon"
            placeholder={placeholder}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                onSend();
              }
            }}
          />
          <button
            id="btn-sc-send"
            type="button"
            className={`send-circle ${streaming ? "stop" : ""}`}
            title={streaming ? "Stop generating" : "Send message"}
            aria-label={streaming ? "Stop generating" : "Send message"}
            onClick={() => onSend()}
          >
            {streaming ? "■" : "↑"}
          </button>
        </div>
        <div className="composer-foot">
          <span id="sc-build-note" className="composer-build-note">
            {buildNote}
          </span>
          <span id="sc-foot-status" className="mono">
            {streaming ? "Streaming..." : "Ready"}
          </span>
        </div>
      </div>
    </div>
  );
}

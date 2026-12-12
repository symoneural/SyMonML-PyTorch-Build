import React, { useEffect } from "react";

/**
 * Reusable Apple-dark CreditsDialog component.
 * Renders Stripe Sandbox/Live mode indicator, compact 3-tier token packs, and inline notices.
 */
export default function CreditsDialog({
  open,
  onClose,
  packs = [],
  stripeMode = "unconfigured",
  buyingPackId = "",
  message = { text: "", kind: "" },
  onSelectPack,
  inlinePreview = false,
}) {
  useEffect(() => {
    if (!open || inlinePreview) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, inlinePreview, onClose]);

  const stripeModeLabel =
    stripeMode === "live"
      ? "Stripe Live Checkout · Instant token delivery"
      : stripeMode === "test"
      ? "Stripe Sandbox Mode · Test card 4242 4242 4242 4242"
      : "Stripe not configured yet";

  const pid = (base) => (inlinePreview ? `${base}-inline` : base);

  const card = (
    <div
      className="modal-card"
      style={inlinePreview ? { maxWidth: "100%" } : undefined}
      role={inlinePreview ? "region" : "dialog"}
      aria-label="Purchase SymonChat Tokens"
    >
      <div className="modal-head">
        <div>
          <h2>Purchase SymonChat Tokens</h2>
          <span id={pid("sc-stripe-mode")} className="modal-sub">
            {stripeModeLabel}
          </span>
        </div>
        {!inlinePreview && (
          <button id="btn-close-packs" type="button" className="btn btn-sm" onClick={onClose}>
            Close
          </button>
        )}
      </div>
      <div id={pid("sc-packs-grid")} className="pack-grid">
        {packs.map((p) => (
          <div key={p.id} className={`pack-card ${p.id === "pro" ? "featured" : ""}`}>
            <div className="tier-top">
              <strong>{p.name}</strong>
              {p.id === "pro" && <span className="tier-tag">Popular</span>}
            </div>
            <div className="pack-price">{p.price_display}</div>
            <div className="pack-tokens">{Number(p.tokens).toLocaleString()} tokens</div>
            <div className="pack-desc">{p.description}</div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={buyingPackId === p.id}
              onClick={() => onSelectPack(p)}
            >
              {buyingPackId === p.id ? "Opening Stripe..." : `Buy ${p.name}`}
            </button>
          </div>
        ))}
      </div>
      {message?.text && (
        <div id={pid("sc-packs-msg")} className={`notice ${message.kind || ""}`}>
          {message.text}
        </div>
      )}
      <div style={{ marginTop: 10, fontSize: 11.5, color: "var(--fg-tertiary)", display: "flex", gap: 12, flexWrap: "wrap" }}>
        <span>Images: 500–750 tok · Ultra: 1.5× weight</span>
        <a href="/terms/" style={{ color: "var(--fg-secondary)" }}>Terms &amp; Refunds</a>
        <a href="/privacy/" style={{ color: "var(--fg-secondary)" }}>Privacy &amp; Egress</a>
      </div>
    </div>
  );

  if (inlinePreview) return card;

  return (
    <div
      id="modal-packs"
      className={`modal-backdrop ${open ? "open" : ""}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      {card}
    </div>
  );
}

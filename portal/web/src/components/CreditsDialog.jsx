import React, { useEffect } from "react";

export const DEFAULT_PURCHASE_OPTIONS = [
  {
    id: "starter",
    name: "Starter",
    price_cents: 900,
    price_display: "$9",
    tokens: 350000,
    billing_mode: "one_time",
  },
  {
    id: "pro",
    name: "Pro",
    price_cents: 2400,
    price_display: "$24",
    tokens: 1200000,
    billing_mode: "one_time",
  },
  {
    id: "power",
    name: "Studio",
    price_cents: 5900,
    price_display: "$59",
    tokens: 3500000,
    billing_mode: "one_time",
  },
  {
    id: "pro_monthly",
    name: "Pro Monthly",
    price_cents: 1900,
    price_display: "$19/mo",
    tokens: 900000,
    billing_mode: "subscription",
    interval: "month",
  },
];

/**
 * Compact, single-screen token & subscription purchase sheet.
 * Reused across the `#modal-packs` modal in SymonChat and `/pricing/`.
 */
export default function CreditsDialog({
  open,
  onClose,
  packs = [],
  stripeMode = "unconfigured",
  buyingPackId = "",
  message = { text: "", kind: "" },
  onSelectPack,
  subscription = null,
  onManageSubscription = null,
  manageBusy = false,
  inlinePreview = false,
  title = "Tokens",
  actionMode = "buy",
}) {
  useEffect(() => {
    if (!open || inlinePreview) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, inlinePreview, onClose]);

  const effectivePacks = Array.isArray(packs) && packs.length > 0 ? packs : DEFAULT_PURCHASE_OPTIONS;
  const oneTimePacks = effectivePacks.filter((p) => p.billing_mode !== "subscription");
  const recurringPacks = effectivePacks.filter((p) => p.billing_mode === "subscription");
  const subActive = Boolean(subscription?.active);

  const stripeModeLabel =
    stripeMode === "live"
      ? "Stripe Live"
      : stripeMode === "test"
      ? "Stripe Sandbox"
      : actionMode === "auth"
      ? "Sign in to purchase"
      : "Stripe Checkout";

  const pid = (base) => (inlinePreview ? `${base}-inline` : base);

  function renderOptionRow(p, isSub) {
    const busy = buyingPackId === p.id || (isSub && subActive && manageBusy);
    const tokenNum = Number(p.tokens || 0).toLocaleString();
    const tokenText = isSub ? `${tokenNum} tokens/mo` : `${tokenNum} tokens`;
    const btnLabel = busy
      ? "Opening…"
      : isSub
      ? subActive
        ? "Manage"
        : "Subscribe"
      : "Buy";

    const handleClick = () => {
      if (isSub && subActive && onManageSubscription) {
        onManageSubscription(p);
      } else {
        onSelectPack?.(p);
      }
    };

    return (
      <div
        key={p.id}
        className={`pricing-row ${isSub ? "is-subscription" : ""}`}
        data-pack-id={p.id}
        data-billing-mode={isSub ? "subscription" : "one_time"}
      >
        <div className="pricing-row-info">
          <span className="pricing-row-name">{p.name}</span>
          <span className="pricing-row-tokens">{tokenText}</span>
        </div>
        <div className="pricing-row-action">
          <span className="pricing-row-price">{p.price_display}</span>
          <button
            type="button"
            className={`btn btn-sm pricing-buy-btn ${isSub ? "btn-primary" : ""}`}
            disabled={busy}
            onClick={handleClick}
          >
            {btnLabel}
          </button>
        </div>
      </div>
    );
  }

  const card = (
    <div
      className={`modal-card pricing-sheet ${inlinePreview ? "pricing-sheet-inline" : ""}`}
      role={inlinePreview ? "region" : "dialog"}
      aria-modal={inlinePreview ? undefined : "true"}
      aria-label="Purchase SymonChat Tokens"
    >
      <div className="modal-head pricing-sheet-head">
        <div>
          <h2>{title}</h2>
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

      <div id={pid("sc-packs-grid")} className="pricing-stack">
        <div className="pricing-group" data-billing-group="one_time">
          <div className="pricing-group-head">
            <span>One-Time Token Packs</span>
            <span className="pricing-group-tag">Never expire</span>
          </div>
          {oneTimePacks.map((p) => renderOptionRow(p, false))}
        </div>

        {recurringPacks.length > 0 && (
          <div className="pricing-group is-subscription" data-billing-group="subscription">
            <div className="pricing-group-head">
              <span>Monthly Subscription</span>
              <span className="pricing-group-tag is-sub">
                {subActive ? "Active · Manage anytime" : "Auto-renews · Cancel anytime"}
              </span>
            </div>
            {recurringPacks.map((p) => renderOptionRow(p, true))}
          </div>
        )}
      </div>

      {message?.text && (
        <div id={pid("sc-packs-msg")} className={`notice ${message.kind || ""}`} style={{ marginTop: 8 }}>
          {message.text}
        </div>
      )}

      <div className="pricing-sheet-foot">
        <a href="/terms/">Terms &amp; Refunds</a>
        <a href="/privacy/">Privacy &amp; Egress</a>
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

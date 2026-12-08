import React, { useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import {
  IconCard,
  IconChat,
  IconHome,
  IconLayers,
  IconShield,
  IconSwatch,
} from "../components/Icons.jsx";

const PILLARS = [
  {
    tag: "01 · Core",
    title: "Native Transformer Stack",
    body: "Dedicated local Linux inference in Python, PyTorch, and CUDA C++ with zero third-party model lock-in.",
  },
  {
    tag: "02 · Adaptation",
    title: "Assistant-Masked SFT",
    body: "Continuous human teaching and assistant-only loss masking designed to improve replies without forgetting.",
  },
  {
    tag: "03 · Streaming",
    title: "Unbuffered SSE Delivery",
    body: "Direct token-by-token streaming from local compute with clean stop controls and accurate model labeling.",
  },
  {
    tag: "04 · Governance",
    title: "Reviewed Access & Metering",
    body: "Role-gated routes, self-hosted S3 checkpoints, and atomic prepaid token accounting via Stripe.",
  },
];

const TIERS = [
  {
    name: "Starter",
    price: "$5",
    tokens: "250,000 tokens",
    featured: false,
    items: [
      "Instant delivery via Stripe Checkout",
      "Real-time streamed SymonChat",
      "Per-message usage ledger",
    ],
  },
  {
    name: "Pro",
    price: "$15",
    tokens: "1,000,000 tokens",
    featured: true,
    items: [
      "4× tokens for daily chat & code",
      "Multi-conversation history",
      "No forced monthly subscription",
    ],
  },
  {
    name: "Power",
    price: "$40",
    tokens: "3,000,000 tokens",
    featured: false,
    items: [
      "Lowest effective token rate",
      "Built for sustained workloads",
      "Instant top-ups anytime",
    ],
  },
];

const TITLES = {
  home: "SyMoNeuRaL",
  stack: "Architecture",
  pricing: "Pricing",
};

export default function LandingPage() {
  const [view, setView] = useState("home");
  const [drawerOpen, setDrawerOpen] = useState(false);

  const selectView = (next) => {
    setView(next);
    setDrawerOpen(false);
  };

  const bottomTabs = [
    { id: "home", label: "Home", icon: <IconHome /> },
    { id: "stack", label: "Stack", icon: <IconLayers /> },
    { id: "pricing", label: "Pricing", icon: <IconCard /> },
    { id: "chat", label: "Chat", icon: <IconChat />, href: "/symonchat/" },
  ];

  const sidebarBody = (
    <>
      <div className="drawer-section">
        <div className="drawer-section-label">Explore</div>
        <button
          type="button"
          className={`drawer-item ${view === "home" ? "active" : ""}`}
          onClick={() => selectView("home")}
        >
          <span className="drawer-item-icon"><IconHome /></span>
          <span>Overview</span>
        </button>
        <button
          type="button"
          className={`drawer-item ${view === "stack" ? "active" : ""}`}
          onClick={() => selectView("stack")}
        >
          <span className="drawer-item-icon"><IconLayers /></span>
          <span>Architecture</span>
        </button>
        <button
          type="button"
          className={`drawer-item ${view === "pricing" ? "active" : ""}`}
          onClick={() => selectView("pricing")}
        >
          <span className="drawer-item-icon"><IconCard /></span>
          <span>Prepaid Pricing</span>
        </button>
      </div>

      <div className="drawer-section">
        <div className="drawer-section-label">Apps</div>
        <a className="drawer-item" href="/symonchat/">
          <span className="drawer-item-icon"><IconChat /></span>
          <span>SymonChat</span>
        </a>
        <a className="drawer-item" href="/design-preview/">
          <span className="drawer-item-icon"><IconSwatch /></span>
          <span>Design Preview</span>
        </a>
        <a className="drawer-item" href="/administration/">
          <span className="drawer-item-icon"><IconShield /></span>
          <span>Administration</span>
        </a>
      </div>
    </>
  );

  return (
    <AppShell
      title={TITLES[view] || "SyMoNeuRaL"}
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={sidebarBody}
      sidebarFooter={
        <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
          © 2026 SymonSaysLLC
        </span>
      }
      topRight={
        <a className="btn btn-primary btn-sm" href="/symonchat/">
          Sign in
        </a>
      }
      bottomBar={<BottomTabBar tabs={bottomTabs} activeId={view} onSelect={selectView} />}
    >
      {view === "home" && (
        <div className="screen-pane">
          <section className="hero-block" style={{ marginBottom: 24 }}>
            <div className="status-pill">
              <span className="status-dot ok" />
              <span>Sovereign Local AI · Active Build</span>
            </div>
            <h1>Sovereign AI, built from the weights up.</h1>
            <p style={{ marginBottom: 0 }}>
              Dedicated local inference and custom model training paired with transparent,
              prepaid token access — no subscriptions, no cloud lock-in.
            </p>
          </section>

          <section className="preview-frame" style={{ marginBottom: 0 }} aria-label="SymonChat preview">
            <div className="preview-bar">
              <span className="mono">symoneural.com/symonchat</span>
              <span>Illustrative preview</span>
            </div>
            <div className="preview-body">
              <div className="pv-user">What makes SyMoNeuRaL different from wrapper apps?</div>
              <div className="pv-asst">
                <span className="brand-mark">S</span>
                <div className="pv-asst-text">
                  Every layer runs natively on dedicated hardware — custom PyTorch training,
                  local C++ GGUF serving, atomic token accounting, and self-hosted artifact storage.
                </div>
              </div>
            </div>
          </section>
        </div>
      )}

      {view === "stack" && (
        <div className="screen-pane">
          <div className="section-head">
            <h2>Architecture</h2>
            <p>Four decoupled native subsystems.</p>
          </div>
          <div className="compact-grid-4">
            {PILLARS.map((p) => (
              <article className="compact-card" key={p.tag}>
                <div className="kicker">{p.tag}</div>
                <h3>{p.title}</h3>
                <p>{p.body}</p>
              </article>
            ))}
          </div>
        </div>
      )}

      {view === "pricing" && (
        <div className="screen-pane">
          <div className="section-head">
            <h2>Prepaid Token Packs</h2>
            <p>Purchase packs inside SymonChat via Stripe Checkout.</p>
          </div>
          <div className="pricing-grid">
            {TIERS.map((t) => (
              <div className={`tier-card ${t.featured ? "featured" : ""}`} key={t.name}>
                <div className="tier-top">
                  <span className="tier-name">{t.name}</span>
                  {t.featured && <span className="tier-tag">Best value</span>}
                </div>
                <div className="tier-price">{t.price}</div>
                <div className="tier-tokens">{t.tokens}</div>
                <ul className="tier-list" style={{ marginBottom: 0 }}>
                  {t.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </AppShell>
  );
}

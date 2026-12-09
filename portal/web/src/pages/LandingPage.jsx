import React, { useCallback, useEffect, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconCard, IconChat, IconHome, IconImage, IconLayers, IconLogOut } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser } from "../nav/destinations.js";

const TIERS = [
  {
    name: "Starter",
    price: "$5",
    tokens: "250,000 tokens",
    featured: false,
    note: "Instant Stripe top-up · ~180k words",
  },
  {
    name: "Pro",
    price: "$15",
    tokens: "1,000,000 tokens",
    featured: true,
    note: "4× tokens · no monthly subscription",
  },
  {
    name: "Power",
    price: "$40",
    tokens: "3,000,000 tokens",
    featured: false,
    note: "Lowest rate for sustained workloads",
  },
];

const PILLARS = [
  {
    tag: "01 · Core",
    title: "Native Transformer Stack",
    body: "Local Linux inference in Python, PyTorch, and CUDA C++. No third-party model lock-in.",
  },
  {
    tag: "02 · Adaptation",
    title: "Assistant-Masked SFT",
    body: "Reproducible instruction tuning and live teaching with assistant-only loss masking.",
  },
  {
    tag: "03 · Streaming",
    title: "Unbuffered SSE Delivery",
    body: "Token-by-token streaming from local compute with stop controls and strict tag guards.",
  },
  {
    tag: "04 · Governance",
    title: "Role-Gated Access & Metering",
    body: "Server-side route permissions, self-hosted S3 checkpoints, and atomic prepaid token billing.",
  },
];

const TITLES = {
  home: "SyMoNeuRaL",
  stack: "Architecture",
  pricing: "Pricing",
};

const ACTIVE_IDS = {
  home: "overview",
  stack: "architecture",
  pricing: "pricing",
};

export default function LandingPage({ view = "home" }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [user, setUser] = useState(null);

  const loadSession = useCallback(async () => {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (!res.ok) {
        setUser(null);
        return;
      }
      const me = await res.json();
      setUser(me.authenticated && me.user ? me.user : null);
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    loadSession();
  }, [loadSession]);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    setUser(null);
    setDrawerOpen(false);
  }

  const isAdmin = isAdminUser(user);
  const activeId = ACTIVE_IDS[view] || "overview";

  const bottomTabs = [
    { id: "overview", label: "Home", href: "/", icon: <IconHome />, spa: true },
    { id: "architecture", label: "Stack", href: "/architecture/", icon: <IconLayers />, spa: true },
    { id: "gallery", label: "Gallery", href: "/gallery/", icon: <IconImage />, spa: true },
    { id: "pricing", label: "Pricing", href: "/pricing/", icon: <IconCard />, spa: true },
    { id: "symonchat", label: "Chat", href: "/symonchat/", icon: <IconChat />, spa: true },
  ];

  const sidebarBody = (
    <SiteDrawerNav user={user} activeId={activeId} onNavigate={() => setDrawerOpen(false)} />
  );

  const sidebarFooter = user ? (
    <>
      <div className="wallet-email">{user.email}</div>
      <button
        type="button"
        className="bar-icon-btn"
        title="Sign Out"
        aria-label="Sign Out"
        style={{ color: "var(--red)" }}
        onClick={handleLogout}
      >
        <IconLogOut />
      </button>
    </>
  ) : (
    <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
      © 2026 SymonSaysLLC
    </span>
  );

  const topRight = user ? (
    <a
      className="btn btn-primary btn-sm"
      href={isAdmin ? "/portal/" : "/symonchat/"}
      onClick={(e) => handleLinkClick(e, isAdmin ? "/portal/" : "/symonchat/", true)}
    >
      {isAdmin ? "Portal" : "SymonChat"}
    </a>
  ) : (
    <a
      className="btn btn-primary btn-sm"
      href="/symonchat/?auth=signin"
      onClick={(e) => handleLinkClick(e, "/symonchat/?auth=signin", true)}
    >
      Sign in
    </a>
  );

  return (
    <AppShell
      title={TITLES[view] || "SyMoNeuRaL"}
      subtitle={user ? `${user.email} · ${user.role}` : "Sovereign Native AI"}
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={sidebarBody}
      sidebarFooter={sidebarFooter}
      topRight={topRight}
      bottomBar={<BottomTabBar tabs={bottomTabs} activeId={activeId} onSelect={() => setDrawerOpen(false)} />}
    >
      {view === "home" && (
        <div className="screen-pane">
          <section className="hero-block" style={{ marginBottom: 24 }}>
            <div className="status-pill">
              <span className="status-dot ok" />
              <span>Dedicated Local Compute</span>
            </div>
            <h1>Private AI, built from the weights up.</h1>
            <p style={{ marginBottom: 18 }}>
              Native PyTorch training, local C++ serving, and prepaid token access on dedicated
              hardware — no subscriptions, no third-party model lock-in.
            </p>
            <div className="hero-actions">
              <a
                id="btn-home-chat-symon"
                className="btn btn-primary"
                style={{ minHeight: 44, padding: "0 20px" }}
                href="/symonchat/"
                onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
              >
                Chat with Symon
              </a>
            </div>
          </section>

          <section className="preview-frame" style={{ marginBottom: 0 }} aria-label="SymonChat interface example">
            <div className="preview-bar">
              <span className="mono">symoneural.com/symonchat</span>
              <span className="mono">Account required</span>
            </div>
            <div className="preview-body">
              <div className="turn user">
                <div className="bubble">How is SyMoNeuRaL different from wrapper apps?</div>
              </div>
              <div className="turn assistant">
                <div className="avatar">S</div>
                <div className="asst-col">
                  <div className="asst-body">
                    <p>
                      Every layer runs natively on dedicated hardware — custom PyTorch training,
                      local C++ GGUF serving, atomic token accounting, and self-hosted artifact storage.
                    </p>
                  </div>
                  <div className="asst-meta">
                    <span>Dedicated hardware · Prepaid tokens</span>
                  </div>
                </div>
              </div>
            </div>
          </section>
        </div>
      )}

      {view === "stack" && (
        <div className="screen-pane screen-pane-top">
          <div className="section-head">
            <h2>Native Architecture</h2>
            <p style={{ marginBottom: 0 }}>
              Every layer — training, export, C++ inference, billing, and storage — runs on
              dedicated local hardware with auditable boundaries.
            </p>
          </div>

          <div className="compact-grid-4" style={{ marginTop: 16 }}>
            {PILLARS.map((p) => (
              <article className="compact-card" key={p.tag}>
                <div className="kicker">{p.tag}</div>
                <h3>{p.title}</h3>
                <p style={{ marginBottom: 0 }}>{p.body}</p>
              </article>
            ))}
          </div>
        </div>
      )}

      {view === "pricing" && (
        <div className="screen-pane screen-pane-top">
          <div className="section-head">
            <h2>Prepaid Token Packs</h2>
            <p>Sign in to SymonChat to purchase via Stripe Checkout. No monthly fee.</p>
          </div>

          <div className="pricing-tight" style={{ marginTop: 14 }}>
            {TIERS.map((t) => (
              <div className={`pricing-tight-row ${t.featured ? "featured" : ""}`} key={t.name}>
                <div className="pricing-tight-left">
                  <div className="pricing-tight-top">
                    <span className="pricing-tight-name">{t.name}</span>
                    {t.featured && <span className="tier-tag">Best value</span>}
                  </div>
                  <span className="pricing-tight-desc">{t.note}</span>
                </div>
                <div className="pricing-tight-right">
                  <div className="pricing-tight-price">{t.price}</div>
                  <div className="pricing-tight-tok">{t.tokens}</div>
                </div>
              </div>
            ))}
          </div>

          <div style={{ marginTop: 18 }}>
            <a
              className="btn btn-primary"
              style={{ minHeight: 44 }}
              href={user ? "/symonchat/" : "/symonchat/?auth=signup"}
              onClick={(e) => handleLinkClick(e, user ? "/symonchat/" : "/symonchat/?auth=signup", true)}
            >
              {user ? "Buy tokens in SymonChat" : "Sign in or create account"}
            </a>
          </div>
        </div>
      )}
    </AppShell>
  );
}

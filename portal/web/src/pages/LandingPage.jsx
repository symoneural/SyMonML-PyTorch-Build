import React, { useCallback, useEffect, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconCard, IconChat, IconHome, IconLayers, IconLogOut } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser, navigateTo } from "../nav/destinations.js";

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
    body: "Continuous human teaching with assistant-only loss masking to improve without forgetting.",
  },
  {
    tag: "03 · Streaming",
    title: "Unbuffered SSE Delivery",
    body: "Token-by-token streaming from local compute with clean stop controls.",
  },
  {
    tag: "04 · Governance",
    title: "Reviewed Access & Metering",
    body: "Role-gated routes, self-hosted S3 checkpoints, atomic prepaid token accounting via Stripe.",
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
    <>
      {isAdmin && (
        <a
          className="btn btn-sm"
          href="/administration/"
          onClick={(e) => handleLinkClick(e, "/administration/", true)}
        >
          Admin
        </a>
      )}
      <a
        className="btn btn-primary btn-sm"
        href="/symonchat/"
        onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
      >
        SymonChat
      </a>
    </>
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
      subtitle={user ? `${user.email} · ${user.role}` : ""}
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
              <span>Sovereign Local AI · Active Build</span>
            </div>
            <h1>Sovereign AI, built from the weights up.</h1>
            <p style={{ marginBottom: 0 }}>
              Dedicated local inference and custom model training paired with transparent,
              prepaid token access — no subscriptions, no cloud lock-in.
            </p>
            <div className="hero-actions" style={{ marginTop: 16, display: "flex", gap: 8, flexWrap: "wrap" }}>
              <a
                id="btn-home-chat-symon"
                className="btn btn-primary"
                style={{ minHeight: 44 }}
                href="/symonchat/"
                onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
              >
                {user ? "Open SymonChat" : "Chat with Symon"}
              </a>
              <a
                className="btn"
                style={{ minHeight: 44 }}
                href="/architecture/"
                onClick={(e) => handleLinkClick(e, "/architecture/", true)}
              >
                Architecture
              </a>
              <a
                className="btn"
                style={{ minHeight: 44 }}
                href="/pricing/"
                onClick={(e) => handleLinkClick(e, "/pricing/", true)}
              >
                Pricing
              </a>
              {isAdmin && (
                <>
                  <a className="btn" style={{ minHeight: 44 }} href="/learn/" onClick={(e) => handleLinkClick(e, "/learn/", true)}>
                    Learn
                  </a>
                  <a className="btn" style={{ minHeight: 44 }} href="/symontraining/">
                    Training
                  </a>
                  <a
                    className="btn"
                    style={{ minHeight: 44 }}
                    href="/administration/minio/"
                    onClick={(e) => handleLinkClick(e, "/administration/minio/", true)}
                  >
                    MinIO
                  </a>
                </>
              )}
            </div>
            {!user && (
              <p className="mono" style={{ marginTop: 10, marginBottom: 0, fontSize: 12, color: "var(--fg-secondary)" }}>
                Try 3 free guest messages immediately — no sign-in required.
              </p>
            )}
          </section>

          <section className="preview-frame" style={{ marginBottom: 16 }} aria-label="SymonChat preview">
            <div className="preview-bar">
              <span className="mono">symoneural.com/symonchat</span>
              <a
                href="/symonchat/"
                onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
                style={{ color: "var(--fg-primary)", textDecoration: "none", fontWeight: 500 }}
              >
                {user ? "Open SymonChat →" : "Chat with Symon →"}
              </a>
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
            <h2>What Symon does for you</h2>
            <p style={{ marginBottom: 0 }}>
              You get a private AI you own — the weights run on dedicated hardware you can
              audit, every reply streams token-by-token, and you pay only for what you use.
            </p>
          </div>

          <details className="compact-card" open style={{ marginTop: 16 }}>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>
              Under the hood — four native subsystems
            </summary>
            <div className="compact-grid-4" style={{ marginTop: 12 }}>
              {PILLARS.map((p) => (
                <article className="compact-card" key={p.tag} style={{ background: "transparent" }}>
                  <div className="kicker">{p.tag}</div>
                  <h3>{p.title}</h3>
                  <p style={{ marginBottom: 0 }}>{p.body}</p>
                </article>
              ))}
            </div>
          </details>

          <div style={{ marginTop: 16, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => navigateTo("/symonchat/", { spa: true })}
            >
              Open SymonChat
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => navigateTo("/pricing/", { spa: true })}
            >
              View Pricing
            </button>
          </div>
        </div>
      )}

      {view === "pricing" && (
        <div className="screen-pane">
          <div className="section-head">
            <h2>Prepaid Token Packs</h2>
            <p>Buy inside SymonChat via Stripe Checkout. No monthly fee.</p>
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
                <div className="mono" style={{ marginTop: 6, fontSize: 12, color: "var(--fg-secondary)" }}>
                  {t.note}
                </div>
              </div>
            ))}
          </div>
          <div style={{ marginTop: 18, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <a
              className="btn btn-primary btn-sm"
              href={user ? "/symonchat/" : "/symonchat/?auth=signup"}
              onClick={(e) => handleLinkClick(e, user ? "/symonchat/" : "/symonchat/?auth=signup", true)}
            >
              {user ? "Buy tokens in SymonChat" : "Create account & buy tokens"}
            </a>
            <a
              className="btn btn-sm"
              href="/symonchat/"
              onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
            >
              {user ? "Back to Chat" : "Chat with Symon (3 free)"}
            </a>
          </div>
        </div>
      )}
    </AppShell>
  );
}

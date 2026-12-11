import React, { useCallback, useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";
import CommercialInquiryModal from "../components/CommercialInquiryModal.jsx";
import { handleLinkClick } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";
import { deriveChatUiState } from "../utils/chatStatus.js";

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
  const [inquiryOpen, setInquiryOpen] = useState(false);
  const [chatStatus, setChatStatus] = useState({
    customer_chat_enabled: true,
    backend_ready: true,
    active_model_enabled: true,
    active_model_servable: true,
  });

  const loadChatStatus = useCallback(async () => {
    try {
      const cs = await reqJson("/api/chat/status");
      setChatStatus(cs);
    } catch {
      // keep safe neutral fallback if API unreachable in offline preview tests
    }
  }, []);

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
    loadChatStatus();
    const onVis = () => {
      if (document.visibilityState === "visible") loadChatStatus();
    };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", loadChatStatus);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", loadChatStatus);
    };
  }, [loadChatStatus, loadSession]);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    setUser(null);
    setDrawerOpen(false);
  }

  const activeId = ACTIVE_IDS[view] || "overview";
  const publicChatUi = deriveChatUiState(chatStatus, { isAdmin: false, unlimited: true });

  const sidebarBody = (
    <SiteDrawerNav user={user} activeId={activeId} onNavigate={() => setDrawerOpen(false)} />
  );

  const sidebarFooter = <DrawerSessionFooter user={user} onLogout={handleLogout} />;

  return (
    <AppShell
      title={TITLES[view] || "SyMoNeuRaL"}
      subtitle={user ? `${user.email} · ${user.role}` : "Sovereign Native AI"}
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={sidebarBody}
      sidebarFooter={sidebarFooter}
      topRight={<PublicTopRight user={user} />}
      bottomBar={<PublicBottomBar activeId={activeId} onSelect={() => setDrawerOpen(false)} />}
    >
      {view === "home" && (
        <div className="screen-pane">
          <section className="hero-block" style={{ marginBottom: 24 }}>
            <div className="status-pill" data-public-chat-state={publicChatUi.publicUnavailable ? publicChatUi.publicShortLabel : "ready"}>
              <span className={`status-dot ${publicChatUi.tone}`} />
              <span>
                {publicChatUi.publicUnavailable
                  ? `Dedicated Local Compute · ${publicChatUi.bannerTitle.replace(/\.$/, "")}`
                  : "Dedicated Local Compute"}
              </span>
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
              <a
                id="btn-home-dot"
                className="btn btn-ghost"
                style={{ minHeight: 44, padding: "0 16px" }}
                href="/symonchat/?view=dot"
                onClick={(e) => handleLinkClick(e, "/symonchat/?view=dot", true)}
              >
                Meet Your Dot
              </a>
            </div>
            {publicChatUi.publicUnavailable && (
              <div className={`notice ${publicChatUi.tone}`} style={{ marginTop: 12 }} role="status">
                <strong>{publicChatUi.bannerTitle}</strong> {publicChatUi.bannerDetail}
              </div>
            )}
          </section>

          <section className="preview-frame" style={{ marginBottom: 0 }} aria-label="SymonChat interface example">
            <div className="preview-bar">
              <span className="mono">symoneural.com/symonchat</span>
              <span className="mono">{publicChatUi.publicShortLabel}</span>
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

          <div style={{ marginTop: 18, display: "flex", gap: 10, flexWrap: "wrap" }}>
            <a
              className="btn btn-primary"
              style={{ minHeight: 44 }}
              href={user ? "/symonchat/" : "/symonchat/?auth=signup"}
              onClick={(e) => handleLinkClick(e, user ? "/symonchat/" : "/symonchat/?auth=signup", true)}
            >
              {user ? "Buy tokens in SymonChat" : "Sign in or create account"}
            </a>
            <a
              className="btn btn-ghost"
              style={{ minHeight: 44 }}
              href="/symonchat/?view=keys"
              onClick={(e) => handleLinkClick(e, "/symonchat/?view=keys", true)}
            >
              Developer API Keys
            </a>
            <button
              type="button"
              className="btn btn-ghost"
              style={{ minHeight: 44 }}
              onClick={() => setInquiryOpen(true)}
            >
              Private B2B Setup ($500–$2,500)
            </button>
          </div>
          <CommercialInquiryModal open={inquiryOpen} onClose={() => setInquiryOpen(false)} />
        </div>
      )}
    </AppShell>
  );
}

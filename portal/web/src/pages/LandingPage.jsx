import React, { useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import PluginPickerDialog from "../components/PluginPickerDialog.jsx";
import { IconBrandGlyph } from "../components/Icons.jsx";
import { handleLinkClick, navigateTo } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";
import { deriveChatUiState } from "../utils/chatStatus.js";

const TIERS = [
  { id: "starter", name: "Starter", price: "$9", tokensLabel: "350K tokens", rate: "$25.71 / 1M", featured: false },
  { id: "pro", name: "Pro", price: "$24", tokensLabel: "1.2M tokens", rate: "$20.00 / 1M", featured: true },
  { id: "power", name: "Studio", price: "$59", tokensLabel: "3.5M tokens", rate: "$16.86 / 1M", featured: false },
];

export default function LandingPage({ view = "overview" }) {
  const [user, setUser] = useState(null);
  const [chatStatus, setChatStatus] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [inputText, setInputText] = useState("");
  const [studioMode, setStudioMode] = useState("auto");
  const [reasoningEnabled, setReasoningEnabled] = useState(true);
  const [reasoningEffort, setReasoningEffort] = useState("moderate");
  const [selectedModel, setSelectedModel] = useState("");
  const [commissionedModels, setCommissionedModels] = useState([]);
  const [attachedImage, setAttachedImage] = useState(null);
  const [pluginsOpen, setPluginsOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/me")
      .then((res) => {
        if (alive && res.authenticated && res.user) setUser(res.user);
      })
      .catch(() => {});
    reqJson("/api/chat/status")
      .then((res) => {
        if (alive) setChatStatus(res);
      })
      .catch(() => {});
    reqJson("/v1/models")
      .then((res) => {
        if (alive && Array.isArray(res.commissioned_models)) {
          setCommissionedModels(res.commissioned_models);
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  function handleLogout() {
    reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
  }

  function handlePickImage(file) {
    if (!file || !file.type.startsWith("image/")) return;
    if (file.size > 15 * 1024 * 1024) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setAttachedImage({ name: file.name, dataUrl: reader.result });
        setStudioMode("sigil");
      }
    };
    reader.readAsDataURL(file);
  }

  function handleLaunchChat(overrideText = null) {
    const text = (overrideText !== null ? overrideText : inputText).trim();
    if (!text && !attachedImage) {
      navigateTo(user ? "/symonchat/" : "/symonchat/?auth=signin", { spa: true });
      return;
    }
    try {
      sessionStorage.setItem(
        "symon_handoff_v1",
        JSON.stringify({
          text,
          mode: studioMode,
          reasoningEnabled,
          reasoningEffort,
          selectedModel,
          attachedImage,
          autoSend: true,
        })
      );
    } catch {
      // ignore quota error
    }
    navigateTo(user ? "/symonchat/" : "/symonchat/?auth=signin", { spa: true });
  }

  const activeNavId = view === "pricing" || view === "terms" || view === "privacy" ? "pricing" : "overview";
  const shellTitle =
    view === "pricing"
      ? "Tokens"
      : view === "terms"
      ? "Terms & Refunds"
      : view === "privacy"
      ? "Privacy & Egress"
      : "SyMoNeuRaL";
  const activeModelLabel = chatStatus?.active_model_label || "Symon 27B";
  const chatUi = deriveChatUiState(chatStatus, { isAdmin: false, unlimited: true });

  let publicChatState = "Chat Ready";
  let publicStatusTone = "ok";
  let showAdminPauseBanner = false;
  if (chatStatus) {
    if (chatStatus.active_model_enabled === false) {
      publicChatState = "Model disabled";
      publicStatusTone = "err";
      showAdminPauseBanner = true;
    } else if (chatStatus.customer_chat_enabled === false || chatStatus.unavailable_reason === "customer_chat_disabled") {
      publicChatState = "Chat disabled";
      publicStatusTone = "warn";
      showAdminPauseBanner = true;
    }
  }

  const pricingSection = (
    <section id="pricing" style={{ marginTop: 8 }}>
      <h2 style={{ fontSize: 22, margin: "0 0 14px", letterSpacing: "-0.02em" }}>Prepaid Token Packs</h2>
      <div className="pricing-grid">
        {TIERS.map((t) => (
          <div className={`tier-card ${t.featured ? "featured" : ""}`} key={t.id}>
            <h3>{t.name}</h3>
            <div className="tier-price">{t.price}</div>
            <div className="tier-sub" style={{ color: "var(--fg)", fontWeight: 600 }}>{t.tokensLabel}</div>
            <div className="mono" style={{ fontSize: 12, color: "var(--fg-tertiary)", margin: "4px 0 14px" }}>{t.rate}</div>
            <a
              className={`btn ${t.featured ? "btn-primary" : ""}`}
              style={{ width: "100%", minHeight: 44 }}
              href={user ? "/?packs=1" : "/symonchat/?auth=signup&next=/"}
              onClick={(e) => handleLinkClick(e, user ? "/?packs=1" : "/symonchat/?auth=signup&next=/", true)}
            >
              {user ? "Buy Credits" : "Get Started"}
            </a>
          </div>
        ))}
      </div>
      <div style={{ marginTop: 14, display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5, color: "var(--fg-tertiary)" }}>
        <span>Raster diffusion images: 500 tok (HD/1024px: 750 tok) · Ultra reasoning: 1.5× token weight</span>
        <a href="/terms/" onClick={(e) => handleLinkClick(e, "/terms/", true)} style={{ color: "var(--fg-secondary)" }}>
          Terms &amp; Refunds
        </a>
        <a href="/privacy/" onClick={(e) => handleLinkClick(e, "/privacy/", true)} style={{ color: "var(--fg-secondary)" }}>
          Privacy &amp; Data Egress
        </a>
      </div>
    </section>
  );

  const termsSection = (
    <section className="compact-card" style={{ maxWidth: 760 }}>
      <div className="kicker">Commercial Billing Policy</div>
      <h2 style={{ margin: "4px 0 12px" }}>SyMoNeuRaL Terms of Service &amp; Refund Policy</h2>
      <p style={{ fontSize: 14, lineHeight: 1.6, color: "var(--fg-secondary)" }}>
        Prepaid SymonChat token packs grant non-expiring usage credits for Chat, Code, SVG Sigils, and CUDA Raster
        Diffusion inference on SyMoNeuRaL hardware (`$9` Starter / `350K`, `$24` Pro / `1.2M`, `$59` Studio / `3.5M`).
      </p>
      <ul style={{ fontSize: 13.5, lineHeight: 1.65, color: "var(--fg-secondary)", paddingLeft: 18 }}>
        <li><strong>Billing Metering:</strong> Standard chat &amp; code bill raw prompt + completion tokens (including Open MCP selection). Ultra reasoning applies a 1.5× GPU-occupancy multiplier; raster images (`SSD-1B`) cost 500 tokens (750 tokens for 1024px or &gt;12 steps).</li>
        <li><strong>Failed Jobs Never Charged:</strong> Pre-execution token holds release automatically if inference fails or the GPU is busy before output is delivered.</li>
        <li><strong>Refunds &amp; Disputes:</strong> Unused token packs are eligible for a full refund within 7 days of purchase via support request (`gmcdonald@symoneural.com`). Tokens already consumed on GPU inference are non-refundable unless caused by verified platform malfunction.</li>
      </ul>
    </section>
  );

  const privacySection = (
    <section className="compact-card" style={{ maxWidth: 760 }}>
      <div className="kicker">Data Flow &amp; Tool Egress Disclosure</div>
      <h2 style={{ margin: "4px 0 12px" }}>SyMoNeuRaL Privacy &amp; MCP Egress Policy</h2>
      <p style={{ fontSize: 14, lineHeight: 1.6, color: "var(--fg-secondary)" }}>
        Core inference (`Symon 27B` and `SSD-1B`) runs strictly on SyMoNeuRaL-controlled GPU hardware without sending
        conversations to third-party foundation model APIs. Customers choose per-message where optional tool queries go:
      </p>
      <ul style={{ fontSize: 13.5, lineHeight: 1.65, color: "var(--fg-secondary)", paddingLeft: 18 }}>
        <li><strong>Web + Remote MCP (`standard`):</strong> Uses curated third-party keyless MCP endpoints (e.g., Exa, DeepWiki, Context7, HF, Microsoft Learn) plus local public-source fetchers.</li>
        <li><strong>Direct Fetch Only (`direct_web`):</strong> Blocks third-party hosted AI MCP services; local CPU `stdio` tools still contact public origin websites (Wikipedia, PyPI, arXiv, DuckDuckGo, SEC EDGAR) directly.</li>
        <li><strong>Offline CPU (`zero_egress`):</strong> Restricts tools strictly to local CPU sandbox/SVG/time utilities (`network_egress=none`) with zero outbound network requests.</li>
        <li><strong>Off (`offline`):</strong> Disables all external and local tools; pure model-only local inference.</li>
      </ul>
      <p style={{ fontSize: 13, color: "var(--fg-tertiary)", marginTop: 10 }}>
        Payments are processed securely by Stripe; card numbers never touch SyMoNeuRaL servers.
      </p>
    </section>
  );

  return (
    <AppShell
      title={shellTitle}
      subtitle=""
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarHeader={
        <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
          <span className="brand-mark">
            <IconBrandGlyph size={20} />
          </span>
          <span>SyMoNeuRaL</span>
        </a>
      }
      sidebarBody={<SiteDrawerNav user={user} activeId={activeNavId} onNavigate={() => setDrawerOpen(false)} />}
      sidebarFooter={<DrawerSessionFooter user={user} onLogout={handleLogout} />}
      topRight={<PublicTopRight user={user} />}
      bottomBar={<PublicBottomBar activeId={activeNavId} />}
    >
      {view === "pricing" ? (
        <div className="screen-pane screen-pane-top">{pricingSection}</div>
      ) : view === "terms" ? (
        <div className="screen-pane screen-pane-top">{termsSection}</div>
      ) : view === "privacy" ? (
        <div className="screen-pane screen-pane-top">{privacySection}</div>
      ) : (
        <div className="home-chat-stage">
          <div className="home-chat-center">
            <div className="home-logo-mark" aria-hidden="true">
              <IconBrandGlyph size={72} />
            </div>
            <h1 className="home-title">SyMoNeuRaL</h1>

            {showAdminPauseBanner ? (
              <div style={{ display: "flex", justifyContent: "center", marginBottom: 6 }}>
                <span className={`status-pill tone-${publicStatusTone}`} data-public-chat-state={publicChatState}>
                  <span className={`status-dot ${publicStatusTone}`} />
                  <span>{publicChatState}</span>
                </span>
              </div>
            ) : (
              <span data-public-chat-state={publicChatState} hidden />
            )}

            <div className="home-composer-host">
              <ChatComposer
                value={inputText}
                onChange={setInputText}
                onSend={() => handleLaunchChat()}
                onOpenPlugins={() => setPluginsOpen(true)}
                placeholder={
                  studioMode === "sigil"
                    ? "Describe a sticker / Symoji, or upload an image…"
                    : studioMode === "code"
                    ? "Write, debug, or preview code…"
                    : "Message Symon…"
                }
                buildNote={activeModelLabel}
                disabled={showAdminPauseBanner}
                disabledPlaceholder={chatUi.placeholder || "Chat is temporarily unavailable."}
                disabledNote={publicChatState}
                statusLabel={showAdminPauseBanner ? publicChatState : "Ready"}
                statusTone={showAdminPauseBanner ? publicStatusTone : "ok"}
                mode={studioMode}
                onModeChange={setStudioMode}
                reasoningEnabled={reasoningEnabled}
                onToggleReasoning={setReasoningEnabled}
                reasoningEffort={reasoningEffort}
                onEffortChange={setReasoningEffort}
                attachedImage={attachedImage}
                onPickImage={handlePickImage}
                onClearImage={() => setAttachedImage(null)}
                modelOptions={commissionedModels}
                selectedModel={selectedModel}
                onSelectModel={setSelectedModel}
                defaultModelLabel={activeModelLabel}
              />
            </div>
          </div>

          <PluginPickerDialog
            open={pluginsOpen}
            onClose={() => setPluginsOpen(false)}
            authenticated={Boolean(user)}
            onStartSuggest={() =>
              navigateTo(
                user ? "/?view=suggest" : "/symonchat/?auth=signin&next=/%3Fview%3Dsuggest",
                { spa: true }
              )
            }
            onQuickPrompt={(p) => {
              setStudioMode("sigil");
              handleLaunchChat(p);
            }}
          />
        </div>
      )}
    </AppShell>
  );
}

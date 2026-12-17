import React, { useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import CreditsDialog, { DEFAULT_PURCHASE_OPTIONS } from "../components/CreditsDialog.jsx";
import ToolsPage from "../components/ToolsPage.jsx";
import { IconBrandGlyph } from "../components/Icons.jsx";
import { handleLinkClick, navigateTo } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";
import { WELCOME_TAGLINE, deriveChatUiState } from "../utils/chatStatus.js";

export default function LandingPage({ view = "overview" }) {
  const [user, setUser] = useState(null);
  const [chatStatus, setChatStatus] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [packsData, setPacksData] = useState({ stripe: null, packs: DEFAULT_PURCHASE_OPTIONS });
  const [subscription, setSubscription] = useState(null);
  const [buyingPackId, setBuyingPackId] = useState("");
  const [manageBusy, setManageBusy] = useState(false);
  const [billingMsg, setBillingMsg] = useState({ text: "", kind: "" });

  const [inputText, setInputText] = useState("");
  const [selectedModel, setSelectedModel] = useState("");
  const [commissionedModels, setCommissionedModels] = useState([]);
  const [attachedImage, setAttachedImage] = useState(null);
  const [attachedFiles, setAttachedFiles] = useState([]);
  const [mcpPrivacyMode] = useState("standard"); // Tools always run in Web + MCP mode (privacy switch removed)
  const [pluginsOpen, setPluginsOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/me")
      .then((res) => {
        if (alive && res.authenticated && res.user) {
          setUser(res.user);
          reqJson("/api/billing/balance")
            .then((bal) => {
              if (alive && bal?.subscription) setSubscription(bal.subscription);
            })
            .catch(() => {});
        }
      })
      .catch(() => {});
    reqJson("/api/billing/packs")
      .then((res) => {
        if (alive && Array.isArray(res?.packs)) setPacksData(res);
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
    setSubscription(null);
  }

  async function handleSelectPricingPack(pack) {
    if (!user) {
      navigateTo("/symonchat/?auth=signup&next=/pricing/", { spa: true });
      return;
    }
    setBillingMsg({ text: "", kind: "" });
    setBuyingPackId(pack.id);
    try {
      const res = await reqJson("/api/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ pack_id: pack.id }),
      });
      window.location.href = res.checkout_url;
    } catch (err) {
      setBillingMsg({ text: err?.message || "Could not start Checkout.", kind: "err" });
      setBuyingPackId("");
    }
  }

  async function handleManageSubscription() {
    setBillingMsg({ text: "", kind: "" });
    setManageBusy(true);
    try {
      const res = await reqJson("/api/billing/portal", { method: "POST" });
      window.location.href = res.portal_url;
    } catch (err) {
      setBillingMsg({ text: err?.message || "Could not open billing portal.", kind: "err" });
      setManageBusy(false);
    }
  }

  function handlePickImage(file) {
    if (!file || !file.type.startsWith("image/")) return;
    if (file.size > 15 * 1024 * 1024) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setAttachedImage({ name: file.name, dataUrl: reader.result });
      }
    };
    reader.readAsDataURL(file);
  }

  function handlePickFile(file) {
    if (!file || file.size > 512 * 1024) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        const kb = Math.max(1, Math.round(file.size / 1024));
        setAttachedFiles((prev) => [...prev.slice(-3), { name: file.name, sizeLabel: `${kb} KB`, text: reader.result }]);
      }
    };
    reader.readAsText(file);
  }

  function handleLaunchChat(overrideText = null) {
    const text = (overrideText !== null ? overrideText : inputText).trim();
    if (!text && !attachedImage && attachedFiles.length === 0) {
      navigateTo(user ? "/symonchat/" : "/symonchat/?auth=signin", { spa: true });
      return;
    }
    try {
      sessionStorage.setItem(
        "symon_handoff_v1",
        JSON.stringify({
          text,
          selectedModel,
          attachedImage,
          attachedFiles,
          mcpPrivacyMode,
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
    <section id="pricing" style={{ marginTop: 4 }}>
      <CreditsDialog
        inlinePreview={true}
        title="Tokens"
        packs={packsData.packs || DEFAULT_PURCHASE_OPTIONS}
        stripeMode={packsData.stripe?.mode || "unconfigured"}
        buyingPackId={buyingPackId}
        manageBusy={manageBusy}
        subscription={subscription}
        message={billingMsg}
        actionMode={user ? "buy" : "auth"}
        onSelectPack={handleSelectPricingPack}
        onManageSubscription={handleManageSubscription}
      />
    </section>
  );

  const termsSection = (
    <section className="compact-card" style={{ maxWidth: 680 }}>
      <div className="kicker">Commercial Billing Policy</div>
      <h2 style={{ margin: "4px 0 10px" }}>SyMoNeuRaL Terms &amp; Refund Policy</h2>
      <p style={{ fontSize: 13.5, lineHeight: 1.55, color: "var(--fg-secondary)" }}>
        One-time token packs grant non-expiring usage credits (`$9` Starter / `350,000`, `$24` Pro / `1,200,000`,
        `$59` Studio / `3,500,000`). Pro Monthly (`$19/mo`) grants `900,000` tokens on each billing cycle and
        can be cancelled anytime from the Stripe Billing Portal.
      </p>
      <ul style={{ fontSize: 13, lineHeight: 1.6, color: "var(--fg-secondary)", paddingLeft: 18, margin: "8px 0 0" }}>
        <li><strong>Usage Metering:</strong> Chat and Code bill prompt + completion tokens; raster images cost 500 tokens (750 tokens HD); photo sticker cutouts cost 25 tokens.</li>
        <li><strong>Failed Jobs Never Charged:</strong> Pre-execution token holds release automatically if inference fails before output is delivered.</li>
        <li><strong>Refunds:</strong> Unused token packs are eligible for a full refund within 7 days via <a href="mailto:support@symoneural.com">support@symoneural.com</a>. Consumed tokens are non-refundable unless caused by verified malfunction.</li>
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
        <li><strong>Direct Fetch Only (`direct_web`):</strong> Blocks third-party hosted remote MCP services; local CPU `stdio` tools still contact public origin websites (Wikipedia, PyPI, arXiv, DuckDuckGo, SEC EDGAR) directly.</li>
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
            <p className="welcome-tagline" style={{ textAlign: "center", margin: "4px auto 14px", maxWidth: "48ch" }}>
              {WELCOME_TAGLINE}
            </p>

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
                onOpenRavenCalc={() => navigateTo("/calculate/", { spa: true })}
                onStartSuggest={() => navigateTo("/suggest/", { spa: true })}
                placeholder="Ask Symon anything…"
                buildNote={activeModelLabel}
                disabled={showAdminPauseBanner}
                disabledPlaceholder={chatUi.placeholder || "Chat is temporarily unavailable."}
                disabledNote={publicChatState}
                statusLabel={showAdminPauseBanner ? publicChatState : "Ready"}
                statusTone={showAdminPauseBanner ? publicStatusTone : "ok"}
                attachedImage={attachedImage}
                onPickImage={handlePickImage}
                onClearImage={() => setAttachedImage(null)}
                attachedFiles={attachedFiles}
                onPickFile={handlePickFile}
                onClearFile={(idx) => setAttachedFiles((prev) => prev.filter((_, j) => j !== idx))}
                mcpPrivacyMode={mcpPrivacyMode}
              />
            </div>
          </div>

          <ToolsPage
            open={pluginsOpen}
            onClose={() => setPluginsOpen(false)}
            authenticated={Boolean(user)}
            mcpPrivacyMode={mcpPrivacyMode}
            onOpenRavenCalc={() => navigateTo("/calculate/", { spa: true })}
            onStartSuggest={() =>
              navigateTo(
                "/suggest/",
                { spa: true }
              )
            }
            onQuickPrompt={(p) => handleLaunchChat(p)}
          />
        </div>
      )}
    </AppShell>
  );
}

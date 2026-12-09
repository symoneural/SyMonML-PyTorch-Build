import React, { useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import { Toolbar } from "../components/TopBar.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import HistoryDialog from "../components/HistoryDialog.jsx";
import PluginPickerDialog from "../components/PluginPickerDialog.jsx";
import {
  IconCard,
  IconChat,
  IconClock,
  IconHome,
  IconSliders,
  IconSwatch,
} from "../components/Icons.jsx";
import { handleLinkClick } from "../nav/destinations.js";

const FAKE_PACKS = [
  {
    id: "starter",
    name: "Starter Pack",
    price_display: "$5",
    tokens: 250000,
    description: "250,000 SymonChat tokens (~180,000 words).",
  },
  {
    id: "pro",
    name: "Pro Pack",
    price_display: "$15",
    tokens: 1000000,
    description: "1,000,000 SymonChat tokens — best everyday value.",
  },
  {
    id: "power",
    name: "Power Pack",
    price_display: "$40",
    tokens: 3000000,
    description: "3,000,000 SymonChat tokens for heavy commercial usage.",
  },
];

const FAKE_LEDGER = [
  {
    id: 1,
    created_utc: "2026-12-07T23:12:04Z",
    kind: "chat_usage",
    delta_tokens: -119,
    balance_after: 249881,
    note: "stream:gpt-oss-20b (MXFP4 · Preview)",
  },
  {
    id: 2,
    created_utc: "2026-12-07T23:10:19Z",
    kind: "purchase",
    delta_tokens: 250000,
    balance_after: 250000,
    note: "Stripe Checkout starter (cs_test_fake_preview)",
  },
];

const SWATCHES = [
  { name: "--bg", hex: "#0A0A0C" },
  { name: "--surface", hex: "#141417" },
  { name: "--surface-2", hex: "#1C1C20" },
  { name: "--fg", hex: "#F5F5F7" },
  { name: "--fg-secondary", hex: "#9A9AA3" },
  { name: "--accent", hex: "#2DBE60" },
];

const VIEW_TITLES = {
  composer: "Composer Preview",
  credits: "Credits Preview",
  tokens: "Theme Tokens",
};

export default function DesignPreviewPage() {
  const [view, setView] = useState("composer");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [composerText, setComposerText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [zeroBalance, setZeroBalance] = useState(false);
  const [stripeMode, setStripeMode] = useState("test");
  const [buyingPackId, setBuyingPackId] = useState("");
  const [creditsMsg, setCreditsMsg] = useState({ text: "", kind: "" });
  const [creditsModalOpen, setCreditsModalOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [pluginsOpen, setPluginsOpen] = useState(false);
  const [eventLog, setEventLog] = useState("Synthetic data only — no API calls, no Stripe Checkout.");

  function handleFakeSend() {
    if (streaming) {
      setStreaming(false);
      setEventLog("Simulated Stop clicked (streaming paused).");
      return;
    }
    if (zeroBalance) {
      setCreditsModalOpen(true);
      setEventLog("Zero balance -> opened CreditsDialog (no network call).");
      return;
    }
    const text = composerText.trim() || "(empty prompt)";
    setComposerText("");
    setStreaming(true);
    setEventLog(`Simulated send: "${text.slice(0, 56)}" (fake stream active).`);
  }

  function handleFakeSelectPack(pack) {
    setBuyingPackId(pack.id);
    setCreditsMsg({
      text: `Simulated click on ${pack.name} (${pack.price_display}) — Stripe not called.`,
      kind: "ok",
    });
    setEventLog(`Fake pack selected: ${pack.name} (${pack.tokens.toLocaleString()} tok).`);
    setTimeout(() => setBuyingPackId(""), 700);
  }

  const selectView = (next) => {
    setView(next);
    setDrawerOpen(false);
  };

  const bottomTabs = [
    { id: "composer", label: "Composer", icon: <IconChat /> },
    { id: "credits", label: "Credits", icon: <IconCard /> },
    { id: "tokens", label: "Tokens", icon: <IconSwatch /> },
    { id: "live", label: "Live Chat", icon: <IconHome />, href: "/symonchat/" },
  ];

  const sidebarBody = (
    <>
      <div className="drawer-section">
        <div className="drawer-section-label">Preview Screens</div>
        <button
          type="button"
          className={`drawer-item ${view === "composer" ? "active" : ""}`}
          onClick={() => selectView("composer")}
        >
          <span className="drawer-item-icon"><IconChat /></span>
          <span>ChatComposer</span>
        </button>
        <button
          type="button"
          className={`drawer-item ${view === "credits" ? "active" : ""}`}
          onClick={() => selectView("credits")}
        >
          <span className="drawer-item-icon"><IconCard /></span>
          <span>CreditsDialog</span>
        </button>
        <button
          type="button"
          className={`drawer-item ${view === "tokens" ? "active" : ""}`}
          onClick={() => selectView("tokens")}
        >
          <span className="drawer-item-icon"><IconSwatch /></span>
          <span>Theme Tokens</span>
        </button>
      </div>

      <div className="drawer-section">
        <div className="drawer-section-label">Inspect Modals</div>
        <button
          type="button"
          className="drawer-item"
          onClick={() => {
            setDrawerOpen(false);
            setCreditsModalOpen(true);
          }}
        >
          <span className="drawer-item-icon"><IconCard /></span>
          <span>Open Credits Modal</span>
        </button>
        <button
          type="button"
          className="drawer-item"
          onClick={() => {
            setDrawerOpen(false);
            setHistoryOpen(true);
          }}
        >
          <span className="drawer-item-icon"><IconClock /></span>
          <span>Open History Modal</span>
        </button>
        <button
          type="button"
          className="drawer-item"
          onClick={() => {
            setDrawerOpen(false);
            setPluginsOpen(true);
          }}
        >
          <span className="drawer-item-icon"><IconSliders /></span>
          <span>Open Plugins Modal</span>
        </button>
      </div>

      <div className="drawer-section">
        <div className="drawer-section-label">App Pages</div>
        <a className="drawer-item" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
          <span className="drawer-item-icon"><IconHome /></span>
          <span>Overview</span>
        </a>
        <a className="drawer-item" href="/symonchat/" onClick={(e) => handleLinkClick(e, "/symonchat/", true, () => setDrawerOpen(false))}>
          <span className="drawer-item-icon"><IconChat /></span>
          <span>SymonChat</span>
        </a>
      </div>
    </>
  );

  const controlBar = (
    <Toolbar className="toolbar-fluid">
      <div className="bar-scroll-strip" role="toolbar" aria-label="Preview state controls">
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => setComposerText("Compare attention heads and KV-cache memory in two short bullets.")}
        >
          Fill Draft
        </button>
        <button type="button" className="btn btn-sm" onClick={() => setStreaming((v) => !v)}>
          {streaming ? "Stream: On" : "Stream: Off"}
        </button>
        <button type="button" className="btn btn-sm" onClick={() => setZeroBalance((v) => !v)}>
          {zeroBalance ? "Balance: 0" : "Balance: 249k"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => setStripeMode((m) => (m === "test" ? "live" : "test"))}
        >
          {stripeMode === "test" ? "Stripe: Sandbox" : "Stripe: Live"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() =>
            setCreditsMsg((m) =>
              m.text ? { text: "", kind: "" } : { text: "Example inline checkout error notice.", kind: "err" }
            )
          }
        >
          {creditsMsg.text ? "Clear Notice" : "Error Notice"}
        </button>
      </div>
    </Toolbar>
  );

  return (
    <>
      <AppShell
        title={VIEW_TITLES[view] || "Design Preview"}
        subtitle="Synthetic preview · 0 API calls"
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        sidebarHeader={
          <a className="brand" href="/">
            <span className="brand-mark">S</span>
            <span>Design Preview</span>
          </a>
        }
        sidebarBody={sidebarBody}
        topRight={
          <button
            type="button"
            className={`bar-pill ${zeroBalance ? "warn" : ""}`}
            onClick={() => setCreditsModalOpen(true)}
          >
            <span className={`status-dot ${zeroBalance ? "warn" : "ok"}`} />
            <span>{zeroBalance ? "0 tok" : "249,881 tok"}</span>
          </button>
        }
        subBar={controlBar}
        bottomBar={<BottomTabBar tabs={bottomTabs} activeId={view} onSelect={selectView} />}
      >
        {view === "composer" && (
          <div className="screen-pane screen-pane-top">
            <div className="notice ok" style={{ marginTop: 0, marginBottom: 14 }} role="status">
              {eventLog}
            </div>
            <div className="preview-frame" style={{ maxWidth: "100%", margin: 0 }}>
              {zeroBalance && (
                <Toolbar tone="warn" className="toolbar-fluid">
                  <span className="toolbar-msg">
                    <strong>0 tokens remaining.</strong> Tap the balance pill to top up.
                  </span>
                </Toolbar>
              )}
              <div className="preview-body">
                <div className="turn user">
                  <div className="bubble">In one sentence, what does a GPU do when training a model?</div>
                </div>
                <div className="turn assistant">
                  <div className="avatar">S</div>
                  <div className="asst-col">
                    <div className="asst-body">
                      <p>
                        A GPU executes thousands of parallel matrix operations to compute forward and
                        backward passes and update weights quickly.
                      </p>
                    </div>
                    <div className="asst-meta">
                      <span>119 tok · 2.1 tok/s · 249,881 left</span>
                    </div>
                  </div>
                </div>
              </div>
              <ChatComposer
                value={composerText}
                onChange={setComposerText}
                onSend={handleFakeSend}
                onOpenPlugins={() => setPluginsOpen(true)}
                streaming={streaming}
                buildNote="gpt-oss-20b (MXFP4) · Design Preview"
              />
            </div>
          </div>
        )}

        {view === "credits" && (
          <div className="screen-pane screen-pane-top">
            <div className="notice ok" style={{ marginTop: 0, marginBottom: 14 }} role="status">
              {eventLog}
            </div>
            <CreditsDialog
              open
              inlinePreview
              onClose={() => {}}
              packs={FAKE_PACKS}
              stripeMode={stripeMode}
              buyingPackId={buyingPackId}
              message={creditsMsg}
              onSelectPack={handleFakeSelectPack}
            />
          </div>
        )}

        {view === "tokens" && (
          <div className="screen-pane screen-pane-top">
            <div className="section-head">
              <h2>Shared Theme Tokens</h2>
              <p className="mono">portal/web/src/styles/theme.css</p>
            </div>
            <div className="swatch-row">
              {SWATCHES.map((s) => (
                <div className="swatch" key={s.name}>
                  <span className="swatch-chip" style={{ background: s.hex }} />
                  <div>
                    <div className="mono" style={{ fontSize: 11.5 }}>{s.name}</div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>{s.hex}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </AppShell>

      <CreditsDialog
        open={creditsModalOpen}
        onClose={() => setCreditsModalOpen(false)}
        packs={FAKE_PACKS}
        stripeMode={stripeMode}
        buyingPackId={buyingPackId}
        message={creditsMsg}
        onSelectPack={handleFakeSelectPack}
      />

      <HistoryDialog open={historyOpen} onClose={() => setHistoryOpen(false)} ledger={FAKE_LEDGER} />
      <PluginPickerDialog open={pluginsOpen} onClose={() => setPluginsOpen(false)} />
    </>
  );
}

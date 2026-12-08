import React, { useState } from "react";
import ChatComposer from "../components/ChatComposer.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import HistoryDialog from "../components/HistoryDialog.jsx";
import PluginPickerDialog from "../components/PluginPickerDialog.jsx";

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

export default function DesignPreviewPage() {
  const [composerText, setComposerText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [zeroBalance, setZeroBalance] = useState(false);
  const [stripeMode, setStripeMode] = useState("test");
  const [buyingPackId, setBuyingPackId] = useState("");
  const [creditsMsg, setCreditsMsg] = useState({ text: "", kind: "" });
  const [creditsModalOpen, setCreditsModalOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [pluginsOpen, setPluginsOpen] = useState(false);
  const [eventLog, setEventLog] = useState("Fake preview mode — no API calls, no Stripe Checkout, no charges.");

  function handleFakeSend() {
    if (streaming) {
      setStreaming(false);
      setEventLog("Simulated Stop clicked (streaming paused).");
      return;
    }
    if (zeroBalance) {
      setCreditsModalOpen(true);
      setEventLog("Zero balance state -> opened CreditsDialog (no network call).");
      return;
    }
    const text = composerText.trim() || "(empty prompt)";
    setComposerText("");
    setStreaming(true);
    setEventLog(`Simulated send: "${text.slice(0, 60)}" (fake stream active — click ■ to stop).`);
  }

  function handleFakeSelectPack(pack) {
    setBuyingPackId(pack.id);
    setCreditsMsg({ text: `Simulated click on ${pack.name} (${pack.price_display}) — Stripe not called.`, kind: "ok" });
    setEventLog(`Fake pack selected: ${pack.name} (${pack.tokens.toLocaleString()} tok).`);
    setTimeout(() => setBuyingPackId(""), 700);
  }

  return (
    <div className="landing-shell">
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <a className="brand" href="/">
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL · Design Preview</span>
          </a>
          <nav className="landing-links" aria-label="Preview links">
            <a className="nav-link" href="/">Landing</a>
            <a className="nav-link" href="/symonchat/">SymonChat</a>
            <button type="button" className="btn btn-sm" onClick={() => setCreditsModalOpen(true)}>
              Credits
            </button>
            <button type="button" className="btn btn-sm" onClick={() => setHistoryOpen(true)}>
              History
            </button>
          </nav>
        </div>
      </header>

      <main className="landing-main" style={{ paddingTop: 24 }}>
        <section className="section" style={{ marginBottom: 24 }}>
          <div className="section-head">
            <h2>Shared Theme Tokens</h2>
            <p className="mono">portal/web/src/styles/theme.css · 100% synthetic preview data</p>
          </div>
          <div className="notice ok" style={{ marginTop: 0, marginBottom: 12 }} role="status">
            {eventLog}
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
        </section>

        {/* 1. Reusable ChatComposer */}
        <section className="section" style={{ marginBottom: 28 }}>
          <div className="section-head">
            <h2>1. ChatComposer</h2>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setComposerText("Compare attention heads and KV-cache memory in two short bullets.")}
              >
                Fill draft
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setStreaming((v) => !v)}
              >
                {streaming ? "State: Streaming (■)" : "State: Ready (↑)"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setZeroBalance((v) => !v)}
              >
                {zeroBalance ? "Balance: 0 tok" : "Balance: 249,881 tok"}
              </button>
            </div>
          </div>

          <div className="preview-frame" style={{ maxWidth: "100%", margin: 0 }}>
            <div className="preview-bar">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <span className={`status-dot ${zeroBalance ? "warn" : "ok"}`} />
                <span className="mono">{zeroBalance ? "0 tok" : "249,881 tok"}</span>
              </span>
              <span className="model-chip">gpt-oss-20b (MXFP4 · Preview)</span>
            </div>

            <div className="preview-body" style={{ paddingBottom: 8 }}>
              {zeroBalance && (
                <div className="zero-strip" style={{ marginTop: 0 }}>
                  <div>
                    <strong>Token balance is 0.</strong>{" "}
                    <span style={{ color: "var(--fg-secondary)" }}>
                      Add a Starter ($5), Pro ($15), or Power ($40) pack to chat.
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => setCreditsModalOpen(true)}
                  >
                    Buy Tokens
                  </button>
                </div>
              )}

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
              buildNote="gpt-oss-20b (MXFP4) · Design Preview (Fake Data)"
            />
          </div>
        </section>

        {/* 2. Reusable CreditsDialog (Inline + Modal Preview) */}
        <section className="section" style={{ marginBottom: 28 }}>
          <div className="section-head">
            <h2>2. CreditsDialog</h2>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setStripeMode((m) => (m === "test" ? "live" : "test"))}
              >
                Mode: {stripeMode === "test" ? "Sandbox" : "Live"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  setCreditsMsg((m) =>
                    m.text
                      ? { text: "", kind: "" }
                      : { text: "Example inline checkout error notice.", kind: "err" }
                  )
                }
              >
                Toggle Error Notice
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => setCreditsModalOpen(true)}
              >
                Launch as Modal
              </button>
            </div>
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
        </section>
      </main>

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
    </div>
  );
}

import React, { useCallback, useEffect, useRef, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import {
  IconCard,
  IconChat,
  IconHome,
  IconLayers,
  IconShield,
  IconSwatch,
} from "../components/Icons.jsx";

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
  chat: "Chat with Symon",
};

// Guest chat state helpers
async function reqJson(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const err = new Error(data.detail || data.error || `HTTP ${res.status}`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function parseSsePayload(evt) {
  const out = { text: "", done: false, remaining: null };
  for (const line of evt.split("\n")) {
    if (!line.startsWith("data:")) continue;
    const payload = line.slice(5).trim();
    if (!payload) continue;
    if (payload === "[DONE]") {
      out.done = true;
      continue;
    }
    try {
      const obj = JSON.parse(payload);
      const delta = ((obj.choices || [{}])[0] || {}).delta || {};
      if (typeof delta.content === "string") out.text += delta.content;
      const rem = obj.usage && obj.usage.guest_remaining;
      if (typeof rem === "number") out.remaining = rem;
    } catch {
      /* ignore */
    }
  }
  return out;
}

export default function LandingPage() {
  const [view, setView] = useState("home");
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Guest chat state (lives at Landing root so counts persist across tab switches)
  const [guest, setGuest] = useState({ loaded: false, limit: 3, remaining: 3, buildNote: "" });
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [notice, setNotice] = useState("");
  const abortRef = useRef(null);

  const refreshGuestStatus = useCallback(async () => {
    try {
      // Use /symonchat/ prefix so Caddy's explicit flush_interval -1 on /symonchat*
      // applies to the SSE stream (the root catch-all relies on Caddy's default
      // flush-on-text/event-stream behavior which is safer not to depend on).
      const g = await reqJson("/symonchat/api/chat/guest-status");
      setGuest({
        loaded: true,
        limit: g.limit ?? 3,
        remaining: typeof g.remaining === "number" ? g.remaining : (g.limit ?? 3) - (g.used ?? 0),
        buildNote: g.build_note || "",
      });
    } catch {
      setGuest((g) => ({ ...g, loaded: true }));
    }
  }, []);

  useEffect(() => {
    refreshGuestStatus();
  }, [refreshGuestStatus]);

  const selectView = (next) => {
    setView(next);
    setDrawerOpen(false);
    if (next === "chat" && !guest.loaded) refreshGuestStatus();
  };

  const sendGuest = useCallback(async () => {
    const text = input.trim();
    if (!text || streaming) return;
    if (guest.remaining <= 0) {
      setNotice("Free trial used up — sign in to keep chatting.");
      return;
    }
    setNotice("");
    const userMsg = { role: "user", content: text };
    const asstMsg = { role: "assistant", content: "", streaming: true };
    const nextMessages = [...messages, userMsg, asstMsg];
    setMessages(nextMessages);
    setInput("");
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const res = await fetch("/symonchat/api/chat/guest", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({
          messages: nextMessages
            .filter((m) => m.role !== "assistant" || m.content)
            .map((m) => ({ role: m.role, content: m.content })),
          stream: true,
          max_tokens: 160,
          temperature: 0.7,
        }),
        signal: controller.signal,
      });

      if (res.status === 402) {
        setGuest((g) => ({ ...g, remaining: 0 }));
        setNotice("Free trial used up — sign in to keep chatting.");
        setMessages((prev) => prev.slice(0, -2));
        return;
      }
      if (!res.ok || !res.body) {
        throw new Error(`HTTP ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      let full = "";
      let doneSeen = false;
      let latestRemaining = null;
      while (!doneSeen) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf("\n\n")) !== -1) {
          const evt = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          const parsed = parseSsePayload(evt);
          if (parsed.text) {
            full += parsed.text;
            setMessages((prev) => {
              const copy = prev.slice();
              copy[copy.length - 1] = { role: "assistant", content: full, streaming: true };
              return copy;
            });
          }
          if (parsed.remaining !== null) latestRemaining = parsed.remaining;
          if (parsed.done) doneSeen = true;
        }
      }
      setMessages((prev) => {
        const copy = prev.slice();
        copy[copy.length - 1] = { role: "assistant", content: full, streaming: false };
        return copy;
      });
      if (latestRemaining !== null) {
        setGuest((g) => ({ ...g, remaining: latestRemaining }));
      } else {
        refreshGuestStatus();
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        setMessages((prev) => {
          const copy = prev.slice();
          copy[copy.length - 1] = {
            role: "assistant",
            content: `Chat unavailable: ${err.message}`,
            streaming: false,
            error: true,
          };
          return copy;
        });
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  }, [guest.remaining, input, messages, refreshGuestStatus, streaming]);

  const stopGuest = () => {
    if (abortRef.current) abortRef.current.abort();
  };

  const bottomTabs = [
    { id: "home", label: "Home", icon: <IconHome /> },
    { id: "stack", label: "Stack", icon: <IconLayers /> },
    { id: "pricing", label: "Pricing", icon: <IconCard /> },
    { id: "chat", label: "Chat", icon: <IconChat /> },
  ];

  const sidebarBody = (
    <>
      <div className="drawer-section">
        <div className="drawer-section-label">Explore</div>
        {bottomTabs.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`drawer-item ${view === t.id ? "active" : ""}`}
            onClick={() => selectView(t.id)}
          >
            <span className="drawer-item-icon">{t.icon}</span>
            <span>{t.label === "Home" ? "Overview" : t.label === "Stack" ? "Architecture" : t.label === "Pricing" ? "Prepaid Pricing" : "Chat with Symon"}</span>
          </button>
        ))}
      </div>

      <div className="drawer-section">
        <div className="drawer-section-label">Apps</div>
        <a className="drawer-item" href="/symonchat/">
          <span className="drawer-item-icon"><IconChat /></span>
          <span>Full SymonChat</span>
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

  const remainingLabel = guest.loaded
    ? `${Math.max(0, guest.remaining)} of ${guest.limit} free message${guest.limit === 1 ? "" : "s"} left`
    : "Loading trial…";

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
      bottomBar={
        view === "chat" ? (
          <ChatComposer
            value={input}
            onChange={setInput}
            onSend={streaming ? stopGuest : sendGuest}
            streaming={streaming}
            buildNote={guest.buildNote || "Guest preview · 3 free messages"}
            placeholder={guest.remaining > 0 ? "Ask Symon anything…" : "Sign in to continue chatting"}
          />
        ) : (
          <BottomTabBar tabs={bottomTabs} activeId={view} onSelect={selectView} />
        )
      }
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
            <div style={{ marginTop: 16, display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => selectView("chat")}
              >
                Try the 3-message trial
              </button>
              <a className="btn btn-sm" href="/symonchat/">
                Open full SymonChat
              </a>
            </div>
          </section>

          <section className="preview-frame" style={{ marginBottom: 16 }} aria-label="SymonChat preview">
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

          <section
            className="screen-pane"
            aria-label="Approved gallery"
            style={{ padding: 0, marginBottom: 0 }}
          >
            <div className="section-head" style={{ marginBottom: 8 }}>
              <h2 style={{ fontSize: 18 }}>Gallery</h2>
            </div>
            <div
              className="compact-card"
              style={{
                borderStyle: "dashed",
                color: "var(--fg-secondary)",
                fontSize: 13,
              }}
            >
              No approved SyMoNeuRaL images or product screenshots are currently bundled with
              this build. Place approved assets under <span className="mono">portal/web/public/gallery/</span>
              and wire them here before launch — the four private design reference screenshots
              are deliberately excluded.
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

          <details className="compact-card" style={{ marginTop: 16 }}>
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
        </div>
      )}

      {view === "chat" && (
        <div className="screen-pane" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div
            className="status-pill"
            style={{ alignSelf: "flex-start" }}
            aria-live="polite"
          >
            <span className={`status-dot ${guest.remaining > 0 ? "ok" : "warn"}`} />
            <span>{remainingLabel}</span>
          </div>

          {messages.length === 0 && !notice && (
            <div className="compact-card" style={{ color: "var(--fg-secondary)" }}>
              Ask Symon up to three questions as a guest. No sign-up required. For full history,
              model picker, and purchased tokens, <a href="/symonchat/">open the full app</a>.
            </div>
          )}

          {notice && (
            <div className="compact-card" role="alert" style={{ borderColor: "var(--amber, #d9a24a)" }}>
              {notice}{" "}
              <a href="/symonchat/" className="btn btn-primary btn-sm" style={{ marginLeft: 8 }}>
                Sign in
              </a>
            </div>
          )}

          <div className="chat-log" id="landing-chat-log" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {messages.map((m, i) => (
              <div key={i} className={m.role === "user" ? "pv-user" : "pv-asst"}>
                {m.role === "assistant" && <span className="brand-mark">S</span>}
                <div className={m.role === "assistant" ? "pv-asst-text" : undefined}>
                  <span className={m.streaming ? "cursor-blink" : ""}>
                    {m.content || (m.streaming ? "…" : "")}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </AppShell>
  );
}

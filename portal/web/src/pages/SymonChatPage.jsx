import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChatComposer from "../components/ChatComposer.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import HistoryDialog from "../components/HistoryDialog.jsx";
import PluginPickerDialog from "../components/PluginPickerDialog.jsx";

const STARTERS = [
  {
    title: "Explain a concept",
    subtitle: "How transformers use attention in plain English",
    prompt: "Explain how neural transformers use attention in plain English.",
  },
  {
    title: "Write Python code",
    subtitle: "Parse a CSV file and summarize column averages",
    prompt: "Write a clean Python function to parse a CSV file and summarize column averages.",
  },
  {
    title: "Systems advice",
    subtitle: "5 practical tips for a reliable Linux server",
    prompt: "Give me 5 practical tips for designing a fast, reliable Linux server.",
  },
  {
    title: "Brainstorm copy",
    subtitle: "Short tagline for a private local AI assistant",
    prompt: "Help me brainstorm a short, memorable product tagline for a private local AI assistant.",
  },
];

function basePrefix() {
  const origin = window.location.origin;
  const p = window.location.pathname || "/";
  if (p === "/symonchat" || p.startsWith("/symonchat/")) return `${origin}/symonchat`;
  return origin;
}

async function reqJson(path, opts = {}) {
  const res = await fetch(`${basePrefix()}${path}`, {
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
    throw err;
  }
  return data;
}

function storeKey(email) {
  return `symonchat_convs_${email || "anon"}`;
}

function loadConvs(email) {
  try {
    const raw = JSON.parse(localStorage.getItem(storeKey(email)) || "[]");
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function saveConvs(email, convs) {
  try {
    localStorage.setItem(storeKey(email), JSON.stringify(convs.slice(0, 40)));
  } catch {
    // ignore storage quota errors
  }
}

function renderInline(line, keyPrefix) {
  const tokens = [];
  const regex = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let lastIndex = 0;
  let m;
  let idx = 0;
  while ((m = regex.exec(line)) !== null) {
    if (m.index > lastIndex) tokens.push(line.slice(lastIndex, m.index));
    const seg = m[0];
    if (seg.startsWith("`")) {
      tokens.push(
        <code key={`${keyPrefix}-c-${idx++}`} className="inline">
          {seg.slice(1, -1)}
        </code>
      );
    } else if (seg.startsWith("**")) {
      tokens.push(<strong key={`${keyPrefix}-b-${idx++}`}>{seg.slice(2, -2)}</strong>);
    }
    lastIndex = m.index + seg.length;
  }
  if (lastIndex < line.length) tokens.push(line.slice(lastIndex));
  return tokens;
}

function CodeBlock({ lang, code }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="code-wrap">
      <div className="code-bar">
        <span>{lang || "code"}</span>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => {
            navigator.clipboard?.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1200);
          }}
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre>
        <code>{code}</code>
      </pre>
    </div>
  );
}

function MarkdownContent({ content }) {
  const text = String(content || "");
  const parts = text.split(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g);
  const nodes = [];

  for (let i = 0; i < parts.length; i++) {
    if (i % 3 === 0) {
      const blocks = parts[i].split(/\n{2,}/);
      blocks.forEach((blk, bi) => {
        const trimmed = blk.trim();
        if (!trimmed) return;
        const lines = trimmed.split("\n");
        if (lines.every((l) => /^[-*]\s+/.test(l.trim()))) {
          nodes.push(
            <ul key={`ul-${i}-${bi}`}>
              {lines.map((l, li) => (
                <li key={`li-${i}-${bi}-${li}`}>
                  {renderInline(l.trim().replace(/^[-*]\s+/, ""), `li-${i}-${bi}-${li}`)}
                </li>
              ))}
            </ul>
          );
        } else {
          nodes.push(
            <p key={`p-${i}-${bi}`}>
              {lines.map((l, li) => (
                <React.Fragment key={`ln-${i}-${bi}-${li}`}>
                  {li > 0 && <br />}
                  {renderInline(l, `p-${i}-${bi}-${li}`)}
                </React.Fragment>
              ))}
            </p>
          );
        }
      });
    } else if (i % 3 === 1) {
      const lang = parts[i] || "code";
      const code = (parts[i + 1] || "").replace(/\n$/, "");
      nodes.push(<CodeBlock key={`code-${i}`} lang={lang} code={code} />);
      i++;
    }
  }
  return <>{nodes.length ? nodes : <p />}</>;
}

export default function SymonChatPage() {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState(null);
  const [authMode, setAuthMode] = useState("signin");
  const [inEmail, setInEmail] = useState("");
  const [inPw, setInPw] = useState("");
  const [upEmail, setUpEmail] = useState("");
  const [upPw1, setUpPw1] = useState("");
  const [upPw2, setUpPw2] = useState("");
  const [authMsg, setAuthMsg] = useState({ text: "", kind: "" });

  const [wallet, setWallet] = useState({
    unlimited: false,
    balance_tokens: 0,
    ledger: [],
    active_model_label: "Symon 322M",
    build_note: "Symon 322M · Training build",
  });
  const [packsData, setPacksData] = useState({ stripe: null, packs: [] });
  const [packsOpen, setPacksOpen] = useState(false);
  const [packsMsg, setPacksMsg] = useState({ text: "", kind: "" });
  const [buyingPack, setBuyingPack] = useState("");
  const [ledgerOpen, setLedgerOpen] = useState(false);
  const [pluginsOpen, setPluginsOpen] = useState(false);

  const [convs, setConvs] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [railOpen, setRailOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [maxTokens, setMaxTokens] = useState(256);
  const [temperature, setTemperature] = useState(0.7);
  const [inputText, setInputText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [checkoutBanner, setCheckoutBanner] = useState({ text: "", kind: "ok" });
  const [copiedIdx, setCopiedIdx] = useState(-1);

  const abortRef = useRef(null);
  const scrollRef = useRef(null);
  const textareaRef = useRef(null);
  const settingsBtnRef = useRef(null);
  const settingsPopRef = useRef(null);
  const viewportRef = useRef(null);

  const activeConv = useMemo(
    () => convs.find((c) => c.id === activeConvId) || null,
    [convs, activeConvId]
  );

  // Sync visualViewport height/offset so composer stays visible above iPhone Safari keyboard
  useEffect(() => {
    const syncViewport = () => {
      const vv = window.visualViewport;
      const root = viewportRef.current;
      if (!root) return;
      if (vv) {
        root.style.setProperty("--vvh", `${Math.round(vv.height)}px`);
        root.style.setProperty("--vvt", `${Math.round(vv.offsetTop)}px`);
      } else {
        root.style.removeProperty("--vvh");
        root.style.removeProperty("--vvt");
      }
    };
    syncViewport();
    window.visualViewport?.addEventListener("resize", syncViewport);
    window.visualViewport?.addEventListener("scroll", syncViewport);
    window.addEventListener("resize", syncViewport);
    return () => {
      window.visualViewport?.removeEventListener("resize", syncViewport);
      window.visualViewport?.removeEventListener("scroll", syncViewport);
      window.removeEventListener("resize", syncViewport);
    };
  }, []);

  // Close Parameters popover on Escape or outside click
  useEffect(() => {
    if (!settingsOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setSettingsOpen(false);
        settingsBtnRef.current?.focus();
      }
    };
    const onPointerDown = (e) => {
      if (
        settingsPopRef.current &&
        !settingsPopRef.current.contains(e.target) &&
        settingsBtnRef.current &&
        !settingsBtnRef.current.contains(e.target)
      ) {
        setSettingsOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [settingsOpen]);

  const refreshBalance = useCallback(async () => {
    const data = await reqJson("/api/billing/balance");
    setWallet((prev) => ({ ...prev, ...data }));
    return data;
  }, []);

  const loadPacks = useCallback(async () => {
    const data = await reqJson("/api/billing/packs");
    setPacksData(data);
  }, []);

  const openPacksModal = useCallback(async () => {
    setPacksMsg({ text: "", kind: "" });
    setPacksOpen(true);
    try {
      await loadPacks();
    } catch (err) {
      setPacksMsg({ text: err.message, kind: "err" });
    }
  }, [loadPacks]);

  const openLedgerModal = useCallback(async () => {
    setLedgerOpen(true);
    try {
      await refreshBalance();
    } catch {
      // ignore transient error
    }
  }, [refreshBalance]);

  const boot = useCallback(async () => {
    const params = new URLSearchParams(window.location.search);
    const checkoutState = params.get("checkout");
    const sessionId = params.get("session_id");

    if (checkoutState === "success") {
      setCheckoutBanner({
        text: "Returned from Stripe. Check History for the purchase once the credit posts.",
        kind: "ok",
      });
    } else if (checkoutState === "cancelled") {
      setCheckoutBanner({
        text: "Stripe Checkout cancelled — no charge was made.",
        kind: "",
      });
    }

    try {
      const me = await reqJson("/api/auth/me");
      if (!me.authenticated || !me.user) {
        setUser(null);
        setAuthReady(true);
        return;
      }
      setUser(me.user);
      const loaded = loadConvs(me.user.email);
      setConvs(loaded);
      setActiveConvId(loaded[0]?.id || null);

      if (checkoutState === "success" && sessionId && sessionId.startsWith("cs_")) {
        try {
          const verified = await reqJson("/api/billing/verify-session", {
            method: "POST",
            body: JSON.stringify({ session_id: sessionId }),
          });
          if (verified.paid) {
            setCheckoutBanner({
              text: "Stripe payment confirmed — tokens credited. See History for details.",
              kind: "ok",
            });
          }
          window.history.replaceState({}, "", window.location.pathname);
        } catch {
          // Keep neutral redirect notice if Stripe verification cannot complete yet
        }
      }

      const bal = await refreshBalance();
      if (!bal.unlimited && Number(bal.balance_tokens || 0) <= 0) {
        openPacksModal();
      }
    } catch (err) {
      setUser(null);
      setAuthMsg({ text: `Service unavailable: ${err.message}`, kind: "err" });
    } finally {
      setAuthReady(true);
    }
  }, [openPacksModal, refreshBalance]);

  useEffect(() => {
    boot();
  }, [boot]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [inputText]);

  const scrollToBottom = useCallback(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, []);

  async function handleSignIn(e) {
    e.preventDefault();
    setAuthMsg({ text: "", kind: "" });
    try {
      await reqJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: inEmail.trim(), password: inPw }),
      });
      setInPw("");
      await boot();
    } catch (err) {
      setAuthMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleSignUp(e) {
    e.preventDefault();
    setAuthMsg({ text: "", kind: "" });
    if (upPw1 !== upPw2) {
      setAuthMsg({ text: "Passwords do not match.", kind: "err" });
      return;
    }
    try {
      await reqJson("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email: upEmail.trim(), password: upPw1 }),
      });
      setUpPw1("");
      setUpPw2("");
      await boot();
    } catch (err) {
      setAuthMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
    setActiveConvId(null);
    setRailOpen(false);
    setPacksOpen(false);
    setLedgerOpen(false);
  }

  function handleNewChat() {
    setActiveConvId(null);
    setRailOpen(false);
    textareaRef.current?.focus();
  }

  function handleDeleteConv(id) {
    setConvs((prev) => {
      const next = prev.filter((c) => c.id !== id);
      saveConvs(user?.email, next);
      if (activeConvId === id) setActiveConvId(next[0]?.id || null);
      return next;
    });
  }

  async function handleBuyPack(pack) {
    setPacksMsg({ text: "", kind: "" });
    setBuyingPack(pack.id);
    try {
      const res = await reqJson("/api/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ pack_id: pack.id }),
      });
      window.location.href = res.checkout_url;
    } catch (err) {
      setPacksMsg({ text: err.message, kind: "err" });
      setBuyingPack("");
    }
  }

  async function sendMessage(overrideText = null) {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setStreaming(false);
      return;
    }

    const text = (overrideText !== null ? overrideText : inputText).trim();
    if (!text) return;

    if (!wallet.unlimited && Number(wallet.balance_tokens || 0) <= 0) {
      openPacksModal();
      return;
    }

    setInputText("");
    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const priorMessages = existing ? existing.messages : [];
    const nextHistory = [...priorMessages, { role: "user", content: text }]
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }));

    setConvs((prev) => {
      const list = [...prev];
      const idx = list.findIndex((c) => c.id === convId);
      if (idx === -1) {
        list.unshift({
          id: convId,
          title: text.slice(0, 44),
          messages: [
            { role: "user", content: text },
            { role: "assistant", content: "", meta: "generating...", streaming: true },
          ],
        });
      } else {
        list[idx] = {
          ...list[idx],
          messages: [
            ...list[idx].messages,
            { role: "user", content: text },
            { role: "assistant", content: "", meta: "generating...", streaming: true },
          ],
        };
      }
      saveConvs(user?.email, list);
      return list;
    });
    setActiveConvId(convId);
    setTimeout(scrollToBottom, 20);

    const updateLastAssistant = (patch, removeUserOn402 = false) => {
      setConvs((prev) => {
        const next = prev.map((c) => {
          if (c.id !== convId) return c;
          const msgs = [...c.messages];
          if (removeUserOn402 && msgs.length >= 2) {
            msgs.splice(msgs.length - 2, 1);
          }
          const last = msgs[msgs.length - 1];
          if (last && last.role === "assistant") {
            msgs[msgs.length - 1] = { ...last, ...patch };
          }
          return { ...c, messages: msgs };
        });
        saveConvs(user?.email, next);
        return next;
      });
    };

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setStreaming(true);

    let fullReply = "";
    let usage = null;
    try {
      const res = await fetch(`${basePrefix()}/v1/chat/completions`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          messages: nextHistory,
          max_tokens: Number(maxTokens || 256),
          temperature: Number(temperature ?? 0.7),
          stream: true,
        }),
      });

      if (res.status === 402) {
        updateLastAssistant(
          {
            content: "Out of SymonChat tokens. Choose a token pack to continue.",
            meta: "0 tokens",
            streaming: false,
            tone: "warn",
          },
          true
        );
        setWallet((prev) => ({ ...prev, balance_tokens: 0 }));
        refreshBalance().catch(() => {});
        openPacksModal();
        return;
      }
      if (!res.ok) {
        const errText = await res.text();
        throw new Error(errText || `HTTP ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const raw of lines) {
          const line = raw.trim();
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (payload === "[DONE]") continue;
          try {
            const chunk = JSON.parse(payload);
            const delta = chunk.choices?.[0]?.delta?.content;
            if (delta) {
              fullReply += delta;
              updateLastAssistant({ content: fullReply, streaming: true });
              scrollToBottom();
            }
            if (chunk.usage) usage = chunk.usage;
          } catch {
            // ignore partial JSON chunks
          }
        }
      }

      let metaText = "done";
      if (usage) {
        const rem =
          usage.remaining_tokens !== undefined
            ? ` · ${Number(usage.remaining_tokens).toLocaleString()} left`
            : "";
        const tps =
          usage.tok_per_sec !== undefined && usage.tok_per_sec !== null
            ? ` · ${usage.tok_per_sec} tok/s`
            : "";
        metaText = `${usage.total_tokens} tok${tps}${rem}`;
        if (usage.remaining_tokens !== undefined) {
          setWallet((prev) => ({ ...prev, balance_tokens: usage.remaining_tokens }));
        }
      }
      updateLastAssistant({ content: fullReply, meta: metaText, streaming: false });
      refreshBalance().catch(() => {});
    } catch (err) {
      if (err.name === "AbortError") {
        updateLastAssistant({ content: fullReply, meta: "stopped", streaming: false });
      } else {
        updateLastAssistant({
          content: `[Error: ${err.message}]`,
          meta: "failed",
          streaming: false,
          tone: "err",
        });
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  const isAdmin = user && (user.role === "owner" || user.role === "admin");
  const balanceNum = Number(wallet.balance_tokens || 0);
  const stripeMode = packsData.stripe?.mode || "unconfigured";

  return (
    <div ref={viewportRef} className="chat-viewport">
      {/* AUTH SCREEN */}
      <div
        id="sc-auth-view"
        className="auth-screen"
        style={{ display: authReady && !user ? "flex" : "none" }}
      >
        <header className="auth-header">
          <a className="brand" href="/">
            <span className="brand-mark">S</span>
            <span>SymonChat</span>
          </a>
          <a className="btn btn-sm" href="/">
            ← SyMoNeuRaL
          </a>
        </header>

        <div className="auth-center">
          <div className="auth-sheet">
            <h1>SymonChat</h1>
            <p className="auth-sub">Sign in or create an account to chat with Symon.</p>

            <div className="segmented" role="tablist" aria-label="Authentication mode">
              <button
                id="tab-signin"
                type="button"
                className={`seg-btn ${authMode === "signin" ? "active" : ""}`}
                onClick={() => {
                  setAuthMode("signin");
                  setAuthMsg({ text: "", kind: "" });
                }}
              >
                Sign In
              </button>
              <button
                id="tab-signup"
                type="button"
                className={`seg-btn ${authMode === "signup" ? "active" : ""}`}
                onClick={() => {
                  setAuthMode("signup");
                  setAuthMsg({ text: "", kind: "" });
                }}
              >
                Create Account
              </button>
            </div>

            {authMode === "signin" ? (
              <form id="sc-signin-form" onSubmit={handleSignIn}>
                <label className="field">
                  <span>Email</span>
                  <input
                    id="sc-in-email"
                    type="email"
                    autoComplete="username"
                    placeholder="you@example.com"
                    required
                    value={inEmail}
                    onChange={(e) => setInEmail(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span>Password</span>
                  <input
                    id="sc-in-pw"
                    type="password"
                    autoComplete="current-password"
                    required
                    value={inPw}
                    onChange={(e) => setInPw(e.target.value)}
                  />
                </label>
                <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 42 }}>
                  Continue
                </button>
              </form>
            ) : (
              <form id="sc-signup-form" onSubmit={handleSignUp}>
                <label className="field">
                  <span>Email</span>
                  <input
                    id="sc-up-email"
                    type="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    required
                    value={upEmail}
                    onChange={(e) => setUpEmail(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span>Password (min 8 characters)</span>
                  <input
                    id="sc-up-pw1"
                    type="password"
                    minLength={8}
                    autoComplete="new-password"
                    required
                    value={upPw1}
                    onChange={(e) => setUpPw1(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span>Confirm Password</span>
                  <input
                    id="sc-up-pw2"
                    type="password"
                    minLength={8}
                    autoComplete="new-password"
                    required
                    value={upPw2}
                    onChange={(e) => setUpPw2(e.target.value)}
                  />
                </label>
                <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 42 }}>
                  Create Commercial Account
                </button>
                <p className="auth-note">Prepaid token packs starting at $5 via Stripe Checkout.</p>
              </form>
            )}

            {authMsg.text && (
              <div id="sc-auth-msg" className={`notice ${authMsg.kind}`}>
                {authMsg.text}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* CHAT WORKSPACE */}
      <div
        id="sc-chat-view"
        className="workspace"
        style={{ display: user ? "grid" : "none" }}
      >
        <div
          className={`rail-backdrop ${railOpen ? "open" : ""}`}
          onClick={() => setRailOpen(false)}
        />

        <aside id="sc-rail" className={`rail ${railOpen ? "open" : ""}`}>
          <div className="rail-head">
            <div className="rail-head-row">
              <a className="brand" href="/">
                <span className="brand-mark">S</span>
                <span>SymonChat</span>
              </a>
              <a className="btn btn-ghost btn-sm" href="/">
                Home
              </a>
            </div>
            <button
              id="btn-new-chat"
              type="button"
              className="btn new-chat-btn"
              onClick={handleNewChat}
            >
              + New Chat
            </button>
          </div>

          <div id="conv-list" className="conv-list">
            {convs.length === 0 ? (
              <div className="conv-empty">No conversations yet.</div>
            ) : (
              convs.map((c) => (
                <div
                  key={c.id}
                  className={`conv-item ${c.id === activeConvId ? "active" : ""}`}
                  onClick={() => {
                    setActiveConvId(c.id);
                    setRailOpen(false);
                  }}
                >
                  <span className="conv-title">{c.title || "New Chat"}</span>
                  <button
                    type="button"
                    className="conv-del"
                    title="Delete chat"
                    aria-label={`Delete ${c.title || "New Chat"}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      handleDeleteConv(c.id);
                    }}
                  >
                    ×
                  </button>
                </div>
              ))
            )}
          </div>

          <div className="rail-foot">
            <div className="wallet-card">
              <div className="wallet-top">
                <span id="sc-balance-pill" className="wallet-bal">
                  {wallet.unlimited ? (
                    <>
                      <span className="status-dot ok" />
                      <span>UNLIMITED</span>
                    </>
                  ) : (
                    <>
                      <span className={`status-dot ${balanceNum > 0 ? "ok" : "warn"}`} />
                      <span>{balanceNum.toLocaleString()} tok</span>
                    </>
                  )}
                </span>
                <button
                  id="btn-toggle-packs"
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    setRailOpen(false);
                    openPacksModal();
                  }}
                >
                  Buy Tokens
                </button>
              </div>
              <div id="sc-user-sub" className="wallet-email">
                {user?.email || "—"}
              </div>
            </div>

            <div className="rail-foot-actions">
              <button
                id="btn-toggle-ledger"
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setRailOpen(false);
                  openLedgerModal();
                }}
              >
                History
              </button>
              {isAdmin && (
                <a id="sc-admin-link" className="btn btn-sm" href="/administration/">
                  Admin
                </a>
              )}
              <button
                id="btn-sc-logout"
                type="button"
                className="btn btn-sm btn-danger"
                onClick={handleLogout}
              >
                Sign Out
              </button>
            </div>
          </div>
        </aside>

        <main className="stage">
          <header className="stage-top">
            <div className="stage-title">
              <button
                id="btn-mobile-rail"
                type="button"
                className="btn btn-sm mobile-menu-btn"
                aria-label="Conversations"
                onClick={() => setRailOpen((v) => !v)}
              >
                ☰
              </button>
              <span id="active-conv-title">{activeConv?.title || "New Chat"}</span>
              <span id="sc-model-chip" className="model-chip">
                {wallet.active_model_label || "Symon 322M"}
              </span>
            </div>

            <button
              ref={settingsBtnRef}
              id="btn-settings"
              type="button"
              className="btn btn-sm"
              aria-controls="settings-pop"
              aria-expanded={String(settingsOpen)}
              onClick={() => setSettingsOpen((v) => !v)}
            >
              Parameters
            </button>

            <div
              ref={settingsPopRef}
              id="settings-pop"
              className={`settings-pop ${settingsOpen ? "open" : ""}`}
              role="group"
              aria-labelledby="settings-label"
            >
              <div id="settings-label" className="settings-title">
                Generation settings
              </div>
              <label className="field">
                <span>Max Tokens</span>
                <input
                  id="sc-max-tokens"
                  type="number"
                  min={16}
                  max={1024}
                  value={maxTokens}
                  onChange={(e) => setMaxTokens(e.target.value)}
                />
              </label>
              <label className="field" style={{ marginBottom: 0 }}>
                <span>Temperature (0.0 – 1.5)</span>
                <input
                  id="sc-temp"
                  type="number"
                  step={0.1}
                  min={0}
                  max={1.5}
                  value={temperature}
                  onChange={(e) => setTemperature(e.target.value)}
                />
              </label>
            </div>
          </header>

          <div className="banner-slot">
            {checkoutBanner.text && (
              <div id="sc-checkout-banner" className={`notice ${checkoutBanner.kind}`}>
                {checkoutBanner.text}
              </div>
            )}
            <div
              id="sc-zero-banner"
              className="zero-strip"
              style={{ display: !wallet.unlimited && balanceNum <= 0 ? "flex" : "none" }}
            >
              <div>
                <strong>Token balance is 0.</strong>{" "}
                <span style={{ color: "var(--fg-secondary)" }}>
                  Add a Starter ($5), Pro ($15), or Power ($40) pack to chat.
                </span>
              </div>
              <button
                id="btn-zero-buy"
                type="button"
                className="btn btn-primary btn-sm"
                onClick={openPacksModal}
              >
                Buy Tokens
              </button>
            </div>
          </div>

          <div ref={scrollRef} id="sc-scroll" className="thread-scroll">
            {!activeConv || activeConv.messages.length === 0 ? (
              <div id="sc-welcome" className="welcome">
                <div className="welcome-logo">S</div>
                <h2>How can Symon help?</h2>
                <p>Dedicated local inference on SyMoNeuRaL hardware. Pick a prompt or start typing.</p>
                <div className="starter-grid">
                  {STARTERS.map((s) => (
                    <button
                      key={s.title}
                      type="button"
                      className="starter-card"
                      onClick={() => sendMessage(s.prompt)}
                    >
                      <strong>{s.title}</strong>
                      <span>{s.subtitle}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div id="sc-log" className="thread">
                {activeConv.messages.map((m, i) =>
                  m.role === "user" ? (
                    <div key={`u-${i}`} className="turn user">
                      <div className="bubble">{m.content}</div>
                    </div>
                  ) : (
                    <div key={`a-${i}`} className="turn assistant">
                      <div className="avatar">S</div>
                      <div className="asst-col">
                        <div
                          className={`asst-body ${m.streaming ? "cursor-blink" : ""}`}
                          style={
                            m.tone === "warn"
                              ? { color: "var(--amber)" }
                              : m.tone === "err"
                              ? { color: "var(--red)" }
                              : undefined
                          }
                        >
                          <MarkdownContent content={m.content} />
                        </div>
                        <div className="asst-meta">
                          <span>{m.meta || ""}</span>
                          {!m.streaming && m.content && (
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              style={{ minHeight: 24, padding: "0 6px", fontSize: 11 }}
                              onClick={() => {
                                navigator.clipboard?.writeText(m.content);
                                setCopiedIdx(i);
                                setTimeout(() => setCopiedIdx(-1), 1200);
                              }}
                            >
                              {copiedIdx === i ? "Copied" : "Copy"}
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  )
                )}
              </div>
            )}
          </div>

          <ChatComposer
            value={inputText}
            onChange={setInputText}
            onSend={() => sendMessage()}
            onOpenPlugins={() => setPluginsOpen(true)}
            streaming={streaming}
            buildNote={wallet.build_note || "Symon 322M · Training build"}
            inputRef={textareaRef}
          />
        </main>
      </div>

      <CreditsDialog
        open={packsOpen}
        onClose={() => setPacksOpen(false)}
        packs={packsData.packs || []}
        stripeMode={stripeMode}
        buyingPackId={buyingPack}
        message={packsMsg}
        onSelectPack={handleBuyPack}
      />

      <HistoryDialog open={ledgerOpen} onClose={() => setLedgerOpen(false)} ledger={wallet.ledger || []} />

      <PluginPickerDialog open={pluginsOpen} onClose={() => setPluginsOpen(false)} />
    </div>
  );
}

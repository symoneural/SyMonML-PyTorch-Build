import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
  IconLogOut,
  IconNewChat,
  IconShield,
  IconSliders,
  IconSwatch,
} from "../components/Icons.jsx";

const TIGHT_TIERS = [
  {
    name: "Starter",
    price: "$5",
    tokens: "250,000 tok",
    desc: "Instant Stripe top-up · ~180k words",
    featured: false,
  },
  {
    name: "Pro",
    price: "$15",
    tokens: "1,000,000 tok",
    desc: "4× tokens · No monthly subscription",
    featured: true,
  },
  {
    name: "Power",
    price: "$40",
    tokens: "3,000,000 tok",
    desc: "Lowest rate for sustained workloads",
    featured: false,
  },
];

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

function convKey(email) {
  return `symonchat_convs_v2_${email || "guest"}`;
}

function loadConvs(email) {
  try {
    const parsed = JSON.parse(localStorage.getItem(convKey(email)) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveConvs(email, list) {
  try {
    localStorage.setItem(convKey(email), JSON.stringify(list.slice(0, 40)));
  } catch {
    // ignore quota errors
  }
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
          style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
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

function renderInline(line, keyPrefix) {
  const tokens = [];
  const regex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let m;
  let idx = 0;
  while ((m = regex.exec(line)) !== null) {
    if (m.index > last) tokens.push(line.slice(last, m.index));
    const part = m[0];
    if (part.startsWith("**")) {
      tokens.push(<strong key={`${keyPrefix}-b-${idx++}`}>{part.slice(2, -2)}</strong>);
    } else {
      tokens.push(
        <code key={`${keyPrefix}-c-${idx++}`} className="inline">
          {part.slice(1, -1)}
        </code>
      );
    }
    last = m.index + part.length;
  }
  if (last < line.length) tokens.push(line.slice(last));
  return tokens;
}

function MarkdownContent({ content }) {
  if (!content) return <p />;
  const parts = String(content).split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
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
  const [user, setUser] = useState(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authMode, setAuthMode] = useState("signin");
  const [inEmail, setInEmail] = useState("");
  const [inPw, setInPw] = useState("");
  const [upEmail, setUpEmail] = useState("");
  const [upPw1, setUpPw1] = useState("");
  const [upPw2, setUpPw2] = useState("");
  const [authMsg, setAuthMsg] = useState({ text: "", kind: "" });

  const [panelView, setPanelView] = useState("chat"); // "chat" | "pricing"
  const [guest, setGuest] = useState({
    limit: 3,
    remaining: 3,
    max_tokens: 160,
    active_model_label: "Symon 322M",
    build_note: "Limited guest preview",
  });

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

  // Close Parameters or Auth modal on Escape
  useEffect(() => {
    if (!settingsOpen && !authModalOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") {
        setSettingsOpen(false);
        setAuthModalOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [settingsOpen, authModalOpen]);

  const refreshBalance = useCallback(async () => {
    const data = await reqJson("/api/billing/balance");
    setWallet((prev) => ({ ...prev, ...data }));
    return data;
  }, []);

  const refreshGuestStatus = useCallback(async () => {
    try {
      const g = await reqJson("/api/chat/guest-status");
      setGuest((prev) => ({ ...prev, ...g }));
    } catch {
      // keep default guest state
    }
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

  const openAuth = useCallback((mode = "signin", notice = "") => {
    setAuthMode(mode);
    setAuthMsg(notice ? { text: notice, kind: "" } : { text: "", kind: "" });
    setAuthModalOpen(true);
  }, []);

  const boot = useCallback(async () => {
    const params = new URLSearchParams(window.location.search);
    const checkoutState = params.get("checkout");
    const sessionId = params.get("session_id");
    const authParam = params.get("auth");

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
        await refreshGuestStatus();
        if (authParam === "signin" || authParam === "signup") {
          setAuthMode(authParam);
          setAuthModalOpen(true);
        }
        return;
      }
      setUser(me.user);
      setAuthModalOpen(false);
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
          // keep neutral redirect notice
        }
      }

      const bal = await refreshBalance();
      if (!bal.unlimited && Number(bal.balance_tokens || 0) <= 0) {
        openPacksModal();
      }
    } catch {
      setUser(null);
      await refreshGuestStatus();
    }
  }, [openPacksModal, refreshBalance, refreshGuestStatus]);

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

  // FormData fallback ensures iPhone Safari Keychain AutoFill always submits the filled values
  async function handleSignIn(e) {
    e.preventDefault();
    setAuthMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || inEmail || "").trim();
    const password = String(fd.get("password") || inPw || "");
    try {
      await reqJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setInPw("");
      setAuthModalOpen(false);
      await boot();
    } catch (err) {
      setAuthMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleSignUp(e) {
    e.preventDefault();
    setAuthMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || upEmail || "").trim();
    const pw1 = String(fd.get("password") || upPw1 || "");
    const pw2 = String(fd.get("password2") || upPw2 || "");
    if (pw1 !== pw2) {
      setAuthMsg({ text: "Passwords do not match.", kind: "err" });
      return;
    }
    try {
      await reqJson("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password: pw1 }),
      });
      setUpPw1("");
      setUpPw2("");
      setAuthModalOpen(false);
      await boot();
    } catch (err) {
      setAuthMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
    setConvs([]);
    setActiveConvId(null);
    setRailOpen(false);
    setPacksOpen(false);
    setLedgerOpen(false);
    setSettingsOpen(false);
    await refreshGuestStatus();
  }

  function handleNewChat() {
    setPanelView("chat");
    setActiveConvId(null);
    setRailOpen(false);
    textareaRef.current?.focus();
  }

  function handleDeleteConv(id) {
    setConvs((prev) => {
      const next = prev.filter((c) => c.id !== id);
      if (user) saveConvs(user.email, next);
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

    const isGuest = !user;
    if (isGuest) {
      if (Number(guest.remaining || 0) <= 0) {
        openAuth("signup", `You've used your ${guest.limit} free guest messages. Sign in or create an account to continue.`);
        return;
      }
    } else if (!wallet.unlimited && Number(wallet.balance_tokens || 0) <= 0) {
      openPacksModal();
      return;
    }

    setPanelView("chat");
    setInputText("");
    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const priorMessages = existing ? existing.messages : [];
    const nextHistory = [...priorMessages, { role: "user", content: text }]
      .slice(isGuest ? -4 : -10)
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
      if (user) saveConvs(user.email, list);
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
        if (user) saveConvs(user.email, next);
        return next;
      });
    };

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setStreaming(true);

    let fullReply = "";
    let usage = null;
    try {
      const endpoint = isGuest ? "/api/chat/guest" : "/v1/chat/completions";
      const res = await fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          messages: nextHistory,
          max_tokens: isGuest ? Number(guest.max_tokens || 160) : Number(maxTokens || 256),
          temperature: Number(temperature ?? 0.7),
          stream: true,
        }),
      });

      if (res.status === 402) {
        if (isGuest) {
          setGuest((prev) => ({ ...prev, remaining: 0 }));
          updateLastAssistant(
            {
              content: `Free preview limit reached (${guest.limit} messages). Sign in or create an account to keep chatting.`,
              meta: "0 free left",
              streaming: false,
              tone: "warn",
            },
            true
          );
          openAuth("signup", "Create an account or sign in to continue chatting with Symon.");
        } else {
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
        }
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
        if (isGuest && usage.guest_remaining !== undefined) {
          setGuest((prev) => ({ ...prev, remaining: usage.guest_remaining }));
          const tps = usage.tok_per_sec ? ` · ${usage.tok_per_sec} tok/s` : "";
          metaText = `${usage.guest_remaining} free left${tps}`;
        } else {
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
      }
      updateLastAssistant({ content: fullReply, meta: metaText, streaming: false });
      if (!isGuest) refreshBalance().catch(() => {});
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
  const activeModelLabel = user
    ? wallet.active_model_label || "Symon 322M"
    : guest.active_model_label || "Symon 322M";
  const activeBuildNote = user
    ? wallet.build_note || "Symon 322M · Training build"
    : `${guest.build_note || activeModelLabel} · ${guest.remaining} of ${guest.limit} free`;

  const pricingTabs = [
    { id: "chat", label: "Chat", icon: <IconChat /> },
    { id: "pricing", label: "Pricing", icon: <IconCard /> },
    user
      ? { id: "buy", label: "Buy", icon: <IconNewChat /> }
      : { id: "signin", label: "Sign in", icon: <IconShield /> },
  ];

  const handlePricingTab = (id) => {
    if (id === "chat") setPanelView("chat");
    else if (id === "pricing") setPanelView("pricing");
    else if (id === "buy") openPacksModal();
    else if (id === "signin") openAuth("signin");
  };

  return (
    <div ref={viewportRef} className="chat-viewport">
      <AppShell
        id="sc-chat-view"
        title={
          <span id="active-conv-title">
            {panelView === "pricing" ? "Pricing" : activeConv?.title || "SymonChat"}
          </span>
        }
        subtitle={<span id="sc-model-chip">{activeModelLabel}</span>}
        drawerOpen={railOpen}
        onToggleDrawer={() => setRailOpen((v) => !v)}
        onCloseDrawer={() => setRailOpen(false)}
        sidebarHeader={
          <a className="brand" href="/">
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={
          <>
            <div className="drawer-section">
              <button
                id="btn-rail-new-chat"
                type="button"
                className={`drawer-item ${panelView === "chat" ? "active" : ""}`}
                onClick={handleNewChat}
              >
                <span className="drawer-item-icon"><IconNewChat /></span>
                <span>New Chat</span>
              </button>
              <button
                type="button"
                className={`drawer-item ${panelView === "pricing" ? "active" : ""}`}
                onClick={() => {
                  setPanelView("pricing");
                  setRailOpen(false);
                }}
              >
                <span className="drawer-item-icon"><IconCard /></span>
                <span>Pricing</span>
              </button>
              {user && (
                <>
                  <button
                    type="button"
                    className="drawer-item"
                    onClick={() => {
                      setRailOpen(false);
                      openPacksModal();
                    }}
                  >
                    <span className="drawer-item-icon"><IconCard /></span>
                    <span>Buy Tokens</span>
                  </button>
                  <button
                    id="btn-toggle-ledger"
                    type="button"
                    className="drawer-item"
                    onClick={() => {
                      setRailOpen(false);
                      openLedgerModal();
                    }}
                  >
                    <span className="drawer-item-icon"><IconClock /></span>
                    <span>Usage History</span>
                  </button>
                  <button
                    id="btn-settings"
                    type="button"
                    className="drawer-item"
                    aria-controls="settings-pop"
                    aria-expanded={String(settingsOpen)}
                    onClick={() => {
                      setRailOpen(false);
                      setSettingsOpen(true);
                    }}
                  >
                    <span className="drawer-item-icon"><IconSliders /></span>
                    <span>Parameters</span>
                  </button>
                </>
              )}
              {(isAdmin || !user) && (
                <a id="sc-admin-link" className="drawer-item" href="/administration/">
                  <span className="drawer-item-icon"><IconShield /></span>
                  <span>Administration</span>
                </a>
              )}
              <a className="drawer-item" href="/design-preview/">
                <span className="drawer-item-icon"><IconSwatch /></span>
                <span>Design Preview</span>
              </a>
            </div>

            {user && (
              <div className="drawer-section">
                <div className="drawer-section-label">Recent</div>
                <div id="conv-list">
                  {convs.length === 0 ? (
                    <div className="conv-empty">No conversations yet.</div>
                  ) : (
                    convs.map((c) => (
                      <div
                        key={c.id}
                        className={`conv-item ${c.id === activeConvId ? "active" : ""}`}
                        onClick={() => {
                          setPanelView("chat");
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
              </div>
            )}
          </>
        }
        sidebarFooter={
          user ? (
            <>
              <div id="sc-user-sub" className="wallet-email">
                {user.email}
              </div>
              <button
                id="btn-sc-logout"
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
            <button
              type="button"
              className="btn btn-primary"
              style={{ width: "100%" }}
              onClick={() => {
                setRailOpen(false);
                openAuth("signin");
              }}
            >
              Sign in / Create account
            </button>
          )
        }
        topRight={
          user ? (
            <>
              <button
                id="btn-new-chat"
                type="button"
                className="bar-icon-btn"
                title="New Chat"
                aria-label="New Chat"
                onClick={handleNewChat}
              >
                <IconNewChat />
              </button>
              <button
                id="btn-toggle-packs"
                type="button"
                className={`bar-pill ${!wallet.unlimited && balanceNum <= 0 ? "warn" : ""}`}
                title="Token balance & top-up"
                onClick={openPacksModal}
              >
                <span className={`status-dot ${wallet.unlimited || balanceNum > 0 ? "ok" : "warn"}`} />
                <span id="sc-balance-pill">
                  {wallet.unlimited ? "UNLIMITED" : `${balanceNum.toLocaleString()} tok`}
                </span>
              </button>
            </>
          ) : (
            <>
              <span
                id="sc-guest-pill"
                className={`bar-pill ${guest.remaining <= 0 ? "warn" : ""}`}
                style={{ cursor: "default" }}
              >
                <span className={`status-dot ${guest.remaining > 0 ? "ok" : "warn"}`} />
                <span>{guest.remaining} free</span>
              </span>
              <button
                id="btn-open-auth"
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => openAuth("signin")}
              >
                Sign in
              </button>
            </>
          )
        }
        subBar={
          <>
            {checkoutBanner.text && (
              <Toolbar id="sc-checkout-banner" tone={checkoutBanner.kind} className="toolbar-fluid">
                <span className={`toolbar-msg ${checkoutBanner.kind}`}>{checkoutBanner.text}</span>
              </Toolbar>
            )}
            <Toolbar
              id="sc-zero-banner"
              tone="warn"
              className="toolbar-fluid"
              style={{ display: user && !wallet.unlimited && balanceNum <= 0 ? "block" : "none" }}
            >
              <span className="toolbar-msg">
                <strong>0 tokens remaining.</strong> Add a token pack to continue.
              </span>
              <button
                id="btn-zero-buy"
                type="button"
                className="btn btn-primary btn-sm"
                onClick={openPacksModal}
              >
                Add Credits
              </button>
            </Toolbar>
          </>
        }
        bottomBar={
          panelView === "pricing" ? (
            <BottomTabBar tabs={pricingTabs} activeId="pricing" onSelect={handlePricingTab} />
          ) : (
            <ChatComposer
              value={inputText}
              onChange={setInputText}
              onSend={() => sendMessage()}
              onOpenPlugins={() => setPluginsOpen(true)}
              streaming={streaming}
              buildNote={activeBuildNote}
              inputRef={textareaRef}
            />
          )
        }
      >
        {panelView === "pricing" ? (
          <div className="screen-pane">
            <div className="section-head" style={{ marginBottom: 12 }}>
              <h2>Prepaid Token Packs</h2>
              <p>Pay only for what you use · Stripe Checkout.</p>
            </div>
            <div className="pricing-tight">
              {TIGHT_TIERS.map((t) => (
                <div className={`pricing-tight-row ${t.featured ? "featured" : ""}`} key={t.name}>
                  <div className="pricing-tight-left">
                    <div className="pricing-tight-top">
                      <span className="pricing-tight-name">{t.name}</span>
                      {t.featured && <span className="tier-tag">Best value</span>}
                    </div>
                    <div className="pricing-tight-desc">{t.desc}</div>
                  </div>
                  <div className="pricing-tight-right">
                    <div className="pricing-tight-price">{t.price}</div>
                    <div className="pricing-tight-tok">{t.tokens}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div ref={scrollRef} id="sc-scroll" className="thread-scroll">
            {!activeConv || activeConv.messages.length === 0 ? (
              <div id="sc-welcome" className="welcome">
                <div className="welcome-logo">S</div>
                <h2>Ask Symon</h2>
                <p>
                  {user
                    ? "Dedicated local inference on SyMoNeuRaL hardware."
                    : `Try Symon free (${guest.remaining} of ${guest.limit} guest messages left), or sign in for full access.`}
                </p>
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
                              className="meta-copy"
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
        )}
      </AppShell>

      {/* Sign In / Create Account Modal (FormData + Safari AutoFill safe) */}
      <div
        id="sc-auth-view"
        className={`modal-backdrop ${authModalOpen ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setAuthModalOpen(false);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 400 }} role="dialog" aria-label="Sign in to SymonChat">
          <div className="modal-head">
            <div>
              <h2>SymonChat</h2>
              <span className="modal-sub">Sign in or create an account to continue.</span>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setAuthModalOpen(false)}>
              Close
            </button>
          </div>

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
                  name="email"
                  type="email"
                  autoComplete="username"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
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
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={inPw}
                  onChange={(e) => setInPw(e.target.value)}
                />
              </label>
              <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
                Continue
              </button>
            </form>
          ) : (
            <form id="sc-signup-form" onSubmit={handleSignUp}>
              <label className="field">
                <span>Email</span>
                <input
                  id="sc-up-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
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
                  name="password"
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
                  name="password2"
                  type="password"
                  minLength={8}
                  autoComplete="new-password"
                  required
                  value={upPw2}
                  onChange={(e) => setUpPw2(e.target.value)}
                />
              </label>
              <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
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

      {/* Parameters Modal Sheet */}
      <div
        id="settings-pop"
        className={`modal-backdrop ${settingsOpen ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setSettingsOpen(false);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-labelledby="settings-label">
          <div className="modal-head">
            <div>
              <h2 id="settings-label">Generation Parameters</h2>
              <span className="modal-sub">{activeModelLabel}</span>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setSettingsOpen(false)}>
              Done
            </button>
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

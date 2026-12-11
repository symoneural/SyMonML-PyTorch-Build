import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav, { PublicBottomBar } from "../components/SiteDrawerNav.jsx";
import { Toolbar } from "../components/TopBar.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import HistoryDialog from "../components/HistoryDialog.jsx";
import ApiKeysDialog from "../components/ApiKeysDialog.jsx";
import SymonDotDialog from "../components/SymonDotDialog.jsx";
import PluginPickerDialog from "../components/PluginPickerDialog.jsx";
import {
  IconClock,
  IconNewChat,
  IconShield,
  IconSliders,
} from "../components/Icons.jsx";
import { handleLinkClick, isAdminOnlyPath, isAdminUser, navigateTo, sanitizeNextPath } from "../nav/destinations.js";
import { formatApiError, reqJson } from "../utils/api.js";
import { deriveChatUiState } from "../utils/chatStatus.js";

function convKey(email) {
  return `symonchat_convs_v2_${email || "user"}`;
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
    build_note: "Symon 322M · Dedicated local compute",
  });
  const [packsData, setPacksData] = useState({ stripe: null, packs: [] });
  const [packsOpen, setPacksOpen] = useState(false);
  const [packsMsg, setPacksMsg] = useState({ text: "", kind: "" });
  const [buyingPack, setBuyingPack] = useState("");
  const [ledgerOpen, setLedgerOpen] = useState(false);
  const [apiKeysOpen, setApiKeysOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("view") === "keys";
    } catch {
      return false;
    }
  });
  const [dotOpen, setDotOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("view") === "dot";
    } catch {
      return false;
    }
  });
  const [pluginsOpen, setPluginsOpen] = useState(false);

  const [convs, setConvs] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [railOpen, setRailOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [maxTokens, setMaxTokens] = useState(512);
  const [temperature, setTemperature] = useState(0.7);
  const [commissionedModels, setCommissionedModels] = useState([]);
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const [selectedModel, setSelectedModel] = useState("");
  const [inputText, setInputText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [checkoutBanner, setCheckoutBanner] = useState({ text: "", kind: "ok" });
  const [copiedIdx, setCopiedIdx] = useState(-1);
  // Customer Chat switch & runtime readiness (Administration-controlled server-side).
  // We read from GET /api/chat/status and /v1/models on boot, focus, and poll.
  const [chatStatus, setChatStatus] = useState({
    customer_chat_enabled: true,
    backend_ready: true,
    active_model_enabled: true,
    active_model_servable: true,
    label: "Customer Chat",
    message: null,
  });

  const abortRef = useRef(null);
  const scrollRef = useRef(null);
  const textareaRef = useRef(null);
  const viewportRef = useRef(null);

  const activeConv = useMemo(
    () => convs.find((c) => c.id === activeConvId) || null,
    [convs, activeConvId]
  );

  // Sync visualViewport height/offset so composer stays pinned above iPhone Safari keyboard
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

  useEffect(() => {
    if (!settingsOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") setSettingsOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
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

  const refreshAvailability = useCallback(async () => {
    try {
      const mRes = await reqJson("/v1/models");
      setCommissionedModels(Array.isArray(mRes.commissioned_models) ? mRes.commissioned_models : []);
      setModelsLoaded(true);
    } catch {
      // ignore if endpoint temporarily unavailable
    }

    try {
      const cs = await reqJson("/api/chat/status");
      setChatStatus({
        ...cs,
        customer_chat_enabled: Boolean(cs.customer_chat_enabled),
        label: cs.label || "Customer Chat",
        message: cs.message || null,
      });
      return cs;
    } catch {
      return null;
    }
  }, []);

  const boot = useCallback(async () => {
    const params = new URLSearchParams(window.location.search);
    const checkoutState = params.get("checkout");
    const sessionId = params.get("session_id");
    const authParam = params.get("auth");

    if (authParam === "signup") {
      setAuthMode("signup");
    } else if (authParam === "signin") {
      setAuthMode("signin");
    }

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

    // Public: load live Customer Chat switch, model activation, and runtime state immediately.
    await refreshAvailability();

    try {
      const me = await reqJson("/api/auth/me");
      if (!me.authenticated || !me.user) {
        setUser(null);
        setAuthReady(true);
        return;
      }

      setUser(me.user);
      setAuthReady(true);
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
      setAuthReady(true);
    }
  }, [openPacksModal, refreshAvailability, refreshBalance]);

  useEffect(() => {
    boot();
  }, [boot]);

  // Re-fetch Customer Chat switch, model activation, and backend health on focus and periodic tick
  // so stale tabs reflect admin toggles promptly without a full page reload.
  useEffect(() => {
    const onVis = () => {
      if (document.visibilityState === "visible") refreshAvailability();
    };
    const timer = setInterval(refreshAvailability, 15000);
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", refreshAvailability);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", refreshAvailability);
    };
  }, [refreshAvailability]);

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
      const loginRes = await reqJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setInPw("");
      const nextParam = sanitizeNextPath(new URLSearchParams(window.location.search).get("next"));
      if (nextParam && loginRes.user && (isAdminUser(loginRes.user) || !isAdminOnlyPath(nextParam))) {
        navigateTo(nextParam, { spa: true, replace: true });
        return;
      }
      if (window.location.search) {
        window.history.replaceState({}, "", "/symonchat/");
      }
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
      if (window.location.search) {
        window.history.replaceState({}, "", "/symonchat/");
      }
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
  }

  function handleNewChat() {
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
    if (!user) return;
    if (chatUi.composerDisabled) {
      await refreshAvailability();
      return;
    }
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
      saveConvs(user.email, list);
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
        saveConvs(user.email, next);
        return next;
      });
    };

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setStreaming(true);

    let fullReply = "";
    let usage = null;
    let toolExecutions = [];
    try {
      // /symonchat/ prefix guarantees Caddy flush_interval -1 applies to SSE chunks
      const res = await fetch("/symonchat/v1/chat/completions", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          ...(selectedModel ? { model: selectedModel } : {}),
          messages: nextHistory,
          max_tokens: Number(maxTokens || 256),
          temperature: Number(temperature ?? 0.7),
          stream: true,
        }),
      });

      if (res.status === 401) {
        setUser(null);
        setAuthMsg({ text: "Session expired — sign in to continue chatting.", kind: "err" });
        return;
      }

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
        let errJson = null;
        try {
          errJson = errText ? JSON.parse(errText) : null;
        } catch {
          errJson = null;
        }
        refreshAvailability().catch(() => {});
        throw new Error(errJson ? formatApiError(errJson, res.status) : (errText || `HTTP ${res.status}`));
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
            if (Array.isArray(chunk.tool_executions) && chunk.tool_executions.length > 0) {
              const verified = chunk.tool_executions.filter(
                (rec) => rec && rec.verified === true && typeof rec.execution_id === "string" && rec.executed_at_utc
              );
              if (verified.length > 0) {
                toolExecutions = verified;
                updateLastAssistant({ toolExecutions: verified });
              }
            }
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
      updateLastAssistant({
        content: fullReply,
        meta: metaText,
        streaming: false,
        ...(toolExecutions.length > 0 ? { toolExecutions } : {}),
      });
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

  const balanceNum = Number(wallet.balance_tokens || 0);
  const stripeMode = packsData.stripe?.mode || "unconfigured";
  const activeModelLabel = wallet.active_model_label || chatStatus.active_model_label || "Symon 322M";
  const activeBuildNote = wallet.build_note || "Symon 322M · Dedicated local compute";
  const chatUi = deriveChatUiState(chatStatus, {
    isAdmin: isAdminUser(user),
    selectedModel,
    commissionedModels,
    modelsLoaded,
    streaming,
    unlimited: Boolean(wallet.unlimited),
    balanceNum,
  });

  // Signed-out state: clear, finished Design Preview sign-in card inside shared AppShell (ZERO guest trial)
  if (!user) {
    const publicSignInUi = deriveChatUiState(chatStatus, {
      isAdmin: false,
      modelsLoaded,
      commissionedModels,
      unlimited: true,
    });
    return (
      <div ref={viewportRef} className="chat-viewport">
        <AppShell
          id="sc-auth-shell"
          title="SymonChat"
          subtitle={publicSignInUi.subtitleSuffix ? `Sign in · ${publicSignInUi.subtitleSuffix}` : "Sign in to chat"}
          drawerOpen={railOpen}
          onToggleDrawer={() => setRailOpen((v) => !v)}
          onCloseDrawer={() => setRailOpen(false)}
          sidebarBody={
            <SiteDrawerNav user={null} activeId="symonchat" onNavigate={() => setRailOpen(false)} />
          }
          sidebarFooter={<DrawerSessionFooter user={null} />}
          bottomBar={<PublicBottomBar activeId="symonchat" onSelect={() => setRailOpen(false)} />}
        >
          <div className="screen-pane">
            {!authReady ? (
              <div className="modal-card" style={{ maxWidth: 420, margin: "0 auto" }}>
                <p className="mono" style={{ margin: 0, color: "var(--fg-secondary)" }}>
                  Checking session…
                </p>
              </div>
            ) : (
              <div
                id="sc-auth-view"
                data-auth-state="signed-out"
                className="modal-card"
                style={{ maxWidth: 420, margin: "0 auto" }}
                role="region"
                aria-label="Sign in to SymonChat"
              >
                <div className="modal-head">
                  <div>
                    <h2>Sign in to SymonChat</h2>
                    <span className="modal-sub">
                      Sign in or create an account to chat with Symon on dedicated local compute.
                    </span>
                  </div>
                </div>

                {publicSignInUi.bannerTitle && (
                  <div
                    className={`notice ${publicSignInUi.tone}`}
                    data-chat-status-banner="1"
                    style={{ marginTop: 0, marginBottom: 12 }}
                    role="status"
                  >
                    <strong>{publicSignInUi.bannerTitle}</strong> {publicSignInUi.bannerDetail}
                  </div>
                )}

                <div className="segmented" role="tablist" aria-label="Authentication mode">
                  <button
                    id="tab-signin"
                    type="button"
                    role="tab"
                    aria-selected={authMode === "signin"}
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
                    role="tab"
                    aria-selected={authMode === "signup"}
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
                      Continue to SymonChat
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
                      Create Account
                    </button>
                    <p className="auth-note">Prepaid token packs starting at $5 via Stripe Checkout.</p>
                  </form>
                )}

                {authMsg.text && (
                  <div id="sc-auth-msg" className={`notice ${authMsg.kind}`} role="alert">
                    {authMsg.text}
                  </div>
                )}
              </div>
            )}
          </div>
        </AppShell>
      </div>
    );
  }

  const chatActionsSlot = (
    <div className="drawer-section" data-nav-group="chat-actions">
      <div className="drawer-section-label">Options</div>
      <button
        id="btn-toggle-dot"
        type="button"
        className="drawer-item"
        onClick={() => {
          setRailOpen(false);
          setDotOpen(true);
        }}
      >
        <span className="drawer-item-icon"><IconSliders /></span>
        <span className="drawer-item-label">Meet Your Dot</span>
      </button>
      <button
        id="btn-toggle-apikeys"
        type="button"
        className="drawer-item"
        onClick={() => {
          setRailOpen(false);
          setApiKeysOpen(true);
        }}
      >
        <span className="drawer-item-icon"><IconShield /></span>
        <span className="drawer-item-label">API Keys</span>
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
    </div>
  );

  const recentConvsSlot = (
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
  );

  return (
    <div ref={viewportRef} className="chat-viewport">
      <AppShell
        id="sc-chat-view"
        title={<span id="active-conv-title">{activeConv?.title || "SymonChat"}</span>}
        subtitle={
          <span id="sc-model-chip">
            {chatUi.subtitleSuffix ? `${activeModelLabel} · ${chatUi.subtitleSuffix}` : activeModelLabel}
          </span>
        }
        drawerOpen={railOpen}
        onToggleDrawer={() => setRailOpen((v) => !v)}
        onCloseDrawer={() => setRailOpen(false)}
        sidebarHeader={
          <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setRailOpen(false))}>
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={
          <SiteDrawerNav
            user={user}
            activeId="symonchat"
            onNavigate={() => setRailOpen(false)}
            topSlot={chatActionsSlot}
            bottomSlot={recentConvsSlot}
          />
        }
        sidebarFooter={
          <DrawerSessionFooter
            user={user}
            onLogout={handleLogout}
            emailId="sc-user-sub"
            logoutId="btn-sc-logout"
          />
        }
        topRight={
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
              style={{ display: !wallet.unlimited && balanceNum <= 0 ? "block" : "none" }}
            >
              <span className="toolbar-msg">
                <strong>0 tokens remaining.</strong> Add a token pack to continue.
              </span>
              <button id="btn-zero-buy" type="button" className="btn btn-primary btn-sm" onClick={openPacksModal}>
                Add Credits
              </button>
            </Toolbar>
            {chatUi.bannerTitle && (
              <Toolbar
                id="sc-chat-paused-banner"
                tone={chatUi.tone === "err" ? "err" : "warn"}
                className="toolbar-fluid"
                role="status"
                aria-live="polite"
              >
                <span className="toolbar-msg" data-chat-paused={chatUi.bannerDataAttr}>
                  <strong>{chatUi.bannerTitle}</strong> {chatUi.bannerDetail}
                </span>
                {isAdminUser(user) && chatUi.adminFixHref && (
                  <a
                    className="btn btn-sm"
                    href={chatUi.adminFixHref}
                    onClick={(e) => handleLinkClick(e, chatUi.adminFixHref, true)}
                  >
                    {chatUi.adminFixLabel}
                  </a>
                )}
              </Toolbar>
            )}
          </>
        }
        bottomBar={
          <ChatComposer
            value={inputText}
            onChange={setInputText}
            onSend={() => sendMessage()}
            onOpenPlugins={() => setPluginsOpen(true)}
            streaming={streaming}
            placeholder={chatUi.placeholder || "Message Symon…"}
            buildNote={chatUi.composerNote || activeBuildNote}
            inputRef={textareaRef}
            disabled={chatUi.composerDisabled}
            disabledPlaceholder={chatUi.placeholder || "Chat is temporarily unavailable."}
            disabledNote={chatUi.composerNote || "Administrator paused new chat generations · server-enforced"}
            statusLabel={chatUi.badgeText}
            statusTone={chatUi.tone}
          />
        }
      >
        <div ref={scrollRef} id="sc-scroll" className="thread-scroll">
          {!activeConv || activeConv.messages.length === 0 ? (
            <div id="sc-welcome" className="welcome">
              <div className="welcome-logo">S</div>
              <h2>Ask Symon</h2>
              <p>Dedicated local inference on SyMoNeuRaL hardware.</p>
              {chatUi.bannerTitle && (
                <div className={`notice ${chatUi.tone}`} style={{ maxWidth: 440, marginTop: 12 }} role="status">
                  <strong>{chatUi.bannerTitle}</strong> {chatUi.bannerDetail}
                </div>
              )}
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
                      {Array.isArray(m.toolExecutions) && m.toolExecutions.length > 0 && (
                        <div className="tool-attr-list" data-tool-executions="true" aria-label="Verified server tool executions">
                          {m.toolExecutions.map((rec) => (
                            <div
                              key={rec.execution_id}
                              className="tool-attr-chip"
                              data-tool-execution-id={rec.execution_id}
                              data-connector-id={rec.connector_id}
                              data-connector-state={rec.connector_state}
                              data-tool-name={rec.tool_name}
                              data-tool-status={rec.status}
                            >
                              <span
                                className={`status-dot ${
                                  rec.status === "ok" && rec.connector_state === "connected"
                                    ? "ok"
                                    : rec.status === "error" || rec.connector_state === "unavailable"
                                    ? "err"
                                    : "warn"
                                }`}
                              />
                              <strong>{rec.connector_label || rec.connector_id}</strong>
                              <span className="mono">{rec.tool_name}</span>
                              <span className="badge">{String(rec.connector_state || rec.status).replace(/_/g, " ")}</span>
                              <span className="mono tool-attr-meta">
                                {rec.read_only ? "read-only" : ""} · {rec.execution_id}
                                {rec.latency_ms !== undefined ? ` · ${rec.latency_ms}ms` : ""}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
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
      </AppShell>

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
          {(commissionedModels.length > 0 || modelsLoaded) && (
            <label className="field">
              <span>Commissioned Model</span>
              <select
                id="sc-model-select"
                className="select-field"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
              >
                <option value="">
                  Default ({activeModelLabel}{chatStatus.active_model_enabled === false ? " · disabled" : ""})
                </option>
                {commissionedModels.map((cm) => (
                  <option key={cm.id} value={cm.id}>
                    {cm.name} ({cm.servable ? "ready" : "weights pending"})
                  </option>
                ))}
              </select>
              {modelsLoaded && commissionedModels.length === 0 && (
                <div className="notice err" style={{ marginTop: 8 }}>
                  All models are currently disabled in Administration → Models.
                </div>
              )}
            </label>
          )}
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
      <ApiKeysDialog open={apiKeysOpen} onClose={() => setApiKeysOpen(false)} />
      <SymonDotDialog
        open={dotOpen}
        onClose={() => setDotOpen(false)}
        onBalanceChange={(bal) => setWallet((prev) => ({ ...prev, balance_tokens: bal }))}
      />

      <PluginPickerDialog open={pluginsOpen} onClose={() => setPluginsOpen(false)} authenticated={Boolean(user)} />
    </div>
  );
}

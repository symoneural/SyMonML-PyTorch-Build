import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import GpuHealthCard from "../components/GpuHealthCard.jsx";
import { IconCalculator, IconShare } from "../components/Icons.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";
import { Toolbar } from "../components/TopBar.jsx";
import ChatComposer from "../components/ChatComposer.jsx";
import ArtifactDrawer from "../components/ArtifactDrawer.jsx";
import RichMarkdown, { StickerAttachmentCard, ThinkingTrace } from "../components/RichMessageRenderer.jsx";
import FirstPartyAppCard from "../components/FirstPartyAppCard.jsx";
import WaitingLoungeCard from "../components/WaitingLoungeCard.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import HistoryDialog from "../components/HistoryDialog.jsx";
import ApiKeysDialog from "../components/ApiKeysDialog.jsx";
import ShareChatDialog from "../components/ShareChatDialog.jsx";
import SymonDotDialog from "../components/SymonDotDialog.jsx";
import ToolsPage from "../components/ToolsPage.jsx";
import {
  IconBrandGlyph,
  IconChat,
  IconCheckSimple,
  IconClock,
  IconClose,
  IconCopy,
  IconDownload,
  IconNewChat,
  IconPencil,
  IconRefresh,
  IconShield,
  IconSliders,
  IconThumbUp,
  IconUsers,
} from "../components/Icons.jsx";
import { handleLinkClick, isAdminOnlyPath, isAdminUser, NAV_EVENT, navigateTo, sanitizeNextPath } from "../nav/destinations.js";
import { formatApiError, reqJson } from "../utils/api.js";
import { WELCOME_MESSAGE, WELCOME_TAGLINE, deriveChatUiState } from "../utils/chatStatus.js";
import { ChatAccountModal, ChatSettingsModal } from "../components/ChatModals.jsx";
import { GitHubOAuthButton, PasswordInput, PasswordResetPanel } from "../components/AuthOAuthControls.jsx";
import {
  PRIVACY_BADGE_LABELS,
  exportConversationMarkdown,
  filterNonSuggestMessages,
  loadConvs,
  saveConvs,
} from "../utils/chatStorage.js";

const SUGGEST_CANCEL_RE = /^(?:cancel|discard|never\s*mind|nevermind|abort|exit|quit|stop|no)[.!]?$/i;

const RAVENCALC_TRY_PROMPT = "Integrate x^2 sin(x), show the steps, then put it in the calculator and graph it.";

/** One compact front-page feature: RavenCalc, Garrett's exact-math calculator that Symon can drive. */
function RavenCalcFeature({ onTry = null }) {
  return (
    <div className="welcome-feature" id="sc-ravencalc-feature">
      <a className="welcome-feature-main" href="/calculate/" onClick={(e) => handleLinkClick(e, "/calculate/", true)}>
        <span className="welcome-feature-icon"><IconCalculator /></span>
        <span className="welcome-feature-text">
          <strong>RavenCalc</strong>
          <span>Exact calculus with every step and live graphs. Symon can work any problem in it with you.</span>
        </span>
      </a>
      {onTry && (
        <button type="button" id="btn-ravencalc-try" className="welcome-feature-try" onClick={onTry}>
          Try: ∫ x² sin(x) dx, then graph it
        </button>
      )}
    </div>
  );
}

export default function SymonChatPage({ homeMode = false, initialSuggest = false }) {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState(null);
  const [authMode, setAuthMode] = useState("signin");
  const [inEmail, setInEmail] = useState("");
  const [inPw, setInPw] = useState("");
  const [upEmail, setUpEmail] = useState("");
  const [upPw1, setUpPw1] = useState("");
  const [upPw2, setUpPw2] = useState("");
  const [recoverToken, setRecoverToken] = useState("");
  const [authMsg, setAuthMsg] = useState({ text: "", kind: "" });

  const [accountOpen, setAccountOpen] = useState(false);
  const [pwCurrent, setPwCurrent] = useState("");
  const [pwNew1, setPwNew1] = useState("");
  const [pwNew2, setPwNew2] = useState("");
  const [pwMsg, setPwMsg] = useState({ text: "", kind: "" });

  const [convSearch, setConvSearch] = useState("");
  const [renamingConvId, setRenamingConvId] = useState(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [editingMsgIdx, setEditingMsgIdx] = useState(-1);
  const [editDraftText, setEditDraftText] = useState("");

  const [wallet, setWallet] = useState({
    unlimited: false,
    balance_tokens: 0,
    ledger: [],
    active_model_label: "Symon 27B",
    build_note: "Symon 27B",
  });
  const [packsData, setPacksData] = useState({ stripe: null, packs: [] });
  const [packsOpen, setPacksOpen] = useState(false);
  const [packsMsg, setPacksMsg] = useState({ text: "", kind: "" });
  const [buyingPack, setBuyingPack] = useState("");
  const [manageSubBusy, setManageSubBusy] = useState(false);
  const [ledgerOpen, setLedgerOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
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
  const [customMcpNotice, setCustomMcpNotice] = useState("");

  // Returning from a custom MCP server's OAuth sign-in: show the result in the Tools dialog,
  // then remove the one-time query parameters from the address bar.
  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const result = params.get("custom_mcp");
      if (!result) return;
      setCustomMcpNotice(
        result === "connected"
          ? `Connected ${params.get("server") || "your MCP server"}. Its tools are available in chat in Web + MCP mode.`
          : `MCP sign-in did not finish: ${params.get("reason") || "unknown error"}`
      );
      ["custom_mcp", "server", "reason"].forEach((k) => params.delete(k));
      const qs = params.toString();
      window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`);
      setPluginsOpen(true);
    } catch {
      /* URL APIs unavailable: nothing to show */
    }
  }, []);

  const [convs, setConvs] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [railOpen, setRailOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [maxTokens, setMaxTokens] = useState(2560);
  const [temperature, setTemperature] = useState(0.45);
  const [mcpPrivacyMode] = useState("standard"); // Tools always run in Web + MCP mode (privacy switch removed)
  const [activeArtifact, setActiveArtifact] = useState(null);
  const [attachedImage, setAttachedImage] = useState(null);
  const [attachedFiles, setAttachedFiles] = useState([]);
  const [feedbackMap, setFeedbackMap] = useState({});
  const [commissionedModels, setCommissionedModels] = useState([]);
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const [selectedModel, setSelectedModel] = useState("");
  const [inputText, setInputText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [checkoutBanner, setCheckoutBanner] = useState({ text: "", kind: "ok" });
  const [copiedIdx, setCopiedIdx] = useState(-1);
  const [guestFeed, setGuestFeed] = useState([]);
  const [myFeedback, setMyFeedback] = useState([]);
  const [pendingSuggestOnBoot, setPendingSuggestOnBoot] = useState(Boolean(initialSuggest));
  const guestSuggestBootedRef = useRef(false);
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
    let prevVvh = window.visualViewport?.height || window.innerHeight;
    const syncViewport = () => {
      const vv = window.visualViewport;
      const root = viewportRef.current;
      if (!root) return;
      if (vv) {
        const nextH = Math.round(vv.height);
        root.style.setProperty("--vvh", `${nextH}px`);
        root.style.setProperty("--vvt", `${Math.round(vv.offsetTop)}px`);
        if (nextH < prevVvh - 80 && document.activeElement?.id === "sc-input") {
          requestAnimationFrame(() => scrollToBottom(true));
        }
        prevVvh = nextH;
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
    if (!settingsOpen && !accountOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") {
        setSettingsOpen(false);
        setAccountOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [settingsOpen, accountOpen]);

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
    const setupParam = params.get("setup");

    if (setupParam && setupParam.trim()) {
      setRecoverToken(setupParam.trim());
      setAuthMode("recover");
    } else if (authParam === "signup") {
      setAuthMode("signup");
    } else if (authParam === "signin") {
      setAuthMode("signin");
    } else if (authParam === "recover" || authParam === "reset") {
      setAuthMode("recover");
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

    // Hydrate non-autoSend prompt handoff for guests (e.g. Gallery -> Try prompt on /),
    // while keeping autoSend handoffs stored until user completes authentication.
    const applyHandoffIfReady = (isAuthed) => {
      try {
        const rawHandoff = sessionStorage.getItem("symon_handoff_v1");
        if (!rawHandoff) return;
        const hd = JSON.parse(rawHandoff);
        if (!isAuthed && hd.autoSend) return;
        sessionStorage.removeItem("symon_handoff_v1");
        if (hd.selectedModel) setSelectedModel(hd.selectedModel);
        if (hd.attachedImage) setAttachedImage(hd.attachedImage);
        if (Array.isArray(hd.attachedFiles)) setAttachedFiles(hd.attachedFiles);
        if (hd.text) setInputText(hd.text);
      } catch {
        // ignore handoff parse issues
      }
    };

    try {
      const me = await reqJson("/api/auth/me");
      if (!me.authenticated || !me.user) {
        setUser(null);
        setAuthReady(true);
        applyHandoffIfReady(false);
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
          window.history.replaceState({}, "", homeMode ? "/" : "/symonchat/");
        } catch {
          // keep neutral redirect notice
        }
      }

      const bal = await refreshBalance();
      reqJson("/api/feedback/mine").then((d) => {
        if (Array.isArray(d?.items)) setMyFeedback(d.items);
      }).catch(() => {});
      if (params.get("packs") === "1") {
        openPacksModal();
      } else if (initialSuggest || params.get("view") === "suggest") {
        setPendingSuggestOnBoot(true);
        if (params.get("view") === "suggest") {
          window.history.replaceState({}, "", homeMode ? "/" : "/symonchat/");
        }
      }

      applyHandoffIfReady(true);
    } catch {
      setUser(null);
      setAuthReady(true);
    }
  }, [openPacksModal, refreshAvailability, refreshBalance]);

  useEffect(() => {
    boot();
    const syncNav = () => boot();
    window.addEventListener("popstate", syncNav);
    window.addEventListener(NAV_EVENT, syncNav);
    return () => {
      window.removeEventListener("popstate", syncNav);
      window.removeEventListener(NAV_EVENT, syncNav);
    };
  }, [boot]);

  useEffect(() => {
    if (pendingSuggestOnBoot && authReady && user) {
      setPendingSuggestOnBoot(false);
      startSuggestFlow("");
    } else if (
      initialSuggest &&
      authReady &&
      !user &&
      !guestSuggestBootedRef.current &&
      guestFeed.length === 0
    ) {
      guestSuggestBootedRef.current = true;
      submitGuestPrompt("/suggest");
    }
  });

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

  const scrollToBottom = useCallback((force = false) => {
    const el = scrollRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 140;
    if (force || nearBottom) {
      el.scrollTop = el.scrollHeight;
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
      const regRes = await reqJson("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password: pw1 }),
      });
      setUpPw1("");
      setUpPw2("");
      const nextParam = sanitizeNextPath(new URLSearchParams(window.location.search).get("next"));
      if (nextParam && regRes.user && (isAdminUser(regRes.user) || !isAdminOnlyPath(nextParam))) {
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

  async function handleChangePassword(e) {
    e.preventDefault();
    setPwMsg({ text: "", kind: "" });
    if (pwNew1 !== pwNew2) {
      setPwMsg({ text: "New passwords do not match.", kind: "err" });
      return;
    }
    try {
      const hadPassword = Boolean(user?.has_password);
      await reqJson("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: pwCurrent, new_password: pwNew1 }),
      });
      setPwCurrent("");
      setPwNew1("");
      setPwNew2("");
      setUser((prev) => (prev ? { ...prev, has_password: true } : prev));
      setPwMsg({
        text: hadPassword ? "Password changed cleanly." : "Optional password saved cleanly.",
        kind: "ok",
      });
    } catch (err) {
      setPwMsg({ text: err.message, kind: "err" });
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
    setAccountOpen(false);
  }

  /** Remember (or forget) the shared link for a conversation; it lives with the chat in this browser. */
  function setConversationShare(convId, share) {
    setConvs((prev) => {
      const next = prev.map((c) => (c.id === convId ? { ...c, share: share || undefined } : c));
      if (user) saveConvs(user.email, next);
      return next;
    });
  }

  function handleNewChat() {
    setActiveConvId(null);
    setEditingMsgIdx(-1);
    setRailOpen(false);
    textareaRef.current?.focus();
  }

  function handleSaveRename(id) {
    const clean = renameDraft.trim().slice(0, 64);
    setRenamingConvId(null);
    setRenameDraft("");
    if (!clean) return;
    setConvs((prev) => {
      const next = prev.map((c) => (c.id === id ? { ...c, title: clean } : c));
      if (user) saveConvs(user.email, next);
      return next;
    });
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

  async function handleManageSubscription() {
    setPacksMsg({ text: "", kind: "" });
    setManageSubBusy(true);
    try {
      const res = await reqJson("/api/billing/portal", { method: "POST" });
      window.location.href = res.portal_url;
    } catch (err) {
      setPacksMsg({ text: err.message, kind: "err" });
      setManageSubBusy(false);
    }
  }

  function handlePickImage(file) {
    if (!file || !file.type.startsWith("image/")) return;
    if (file.size > 15 * 1024 * 1024) {
      setPacksMsg({ text: "Image must be under 15 MB.", kind: "err" });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setAttachedImage({ name: file.name, dataUrl: reader.result });
      }
    };
    reader.readAsDataURL(file);
  }

  function handlePickFile(file) {
    if (!file) return;
    if (file.size > 512 * 1024) {
      setPacksMsg({ text: "Attached file must be under 512 KB.", kind: "err" });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        const kb = Math.max(1, Math.round(file.size / 1024));
        setAttachedFiles((prev) => [
          ...prev.slice(-3),
          { name: file.name, sizeLabel: `${kb} KB`, text: reader.result.slice(0, 24000) },
        ]);
      }
    };
    reader.readAsText(file);
  }

  function buildConversationExcerpt(msgs) {
    return filterNonSuggestMessages(msgs)
      .filter((m) => typeof m.content === "string" && m.content.trim())
      .slice(-6)
      .map((m) => `${m.role === "user" ? "User" : "Symon"}: ${String(m.content).trim().slice(0, 320)}`)
      .join("\n\n");
  }

  function updateSuggestTurnState(convId, msgIndex, nextSuggestState, nextContent = null, nextMeta = null) {
    setConvs((prev) => {
      const next = prev.map((c) => {
        if (c.id !== convId) return c;
        const msgs = [...c.messages];
        const cur = msgs[msgIndex];
        if (!cur) return c;
        msgs[msgIndex] = {
          ...cur,
          ...(nextContent !== null ? { content: nextContent } : {}),
          ...(nextMeta !== null ? { meta: nextMeta } : {}),
          suggestTurn: true,
          suggestState: nextSuggestState,
        };
        return { ...c, messages: msgs };
      });
      if (user) saveConvs(user.email, next);
      return next;
    });
  }

  function cancelSuggestFlow(convId, msgIndex, userCancelText = "") {
    setConvs((prev) => {
      const next = prev.map((c) => {
        if (c.id !== convId) return c;
        const msgs = c.messages.map((m, idx) =>
          idx === msgIndex && m?.suggestState
            ? { ...m, suggestTurn: true, suggestState: { mode: "resolved" } }
            : m
        );
        if (userCancelText) msgs.push({ role: "user", content: userCancelText, suggestTurn: true });
        msgs.push({
          role: "assistant",
          content: "Suggestion cancelled — feel free to keep chatting.",
          reasoningEffort: "off",
          meta: "0 tokens · cancelled",
          streaming: false,
          suggestTurn: true,
          suggestState: { mode: "cancelled" },
        });
        return { ...c, messages: msgs };
      });
      if (user) saveConvs(user.email, next);
      return next;
    });
    setTimeout(() => scrollToBottom(true), 25);
  }

  async function submitOrganizedSuggestion(convId, msgIndex, payload, idemKey, userConfirmText = "") {
    const targetConv = convs.find((c) => c.id === convId) || null;
    const refMessages = filterNonSuggestMessages(targetConv?.messages || []);
    const res = await reqJson("/api/feedback", {
      method: "POST",
      body: JSON.stringify({
        category: payload.category,
        title: payload.title,
        description: payload.description,
        conversation_consent: Boolean(payload.conversationConsent),
        conversation_id: payload.conversationConsent && targetConv ? targetConv.id : "",
        conversation_title: payload.conversationConsent && targetConv ? (targetConv.title || "SymonChat") : "",
        conversation_excerpt: payload.conversationConsent ? buildConversationExcerpt(refMessages) : "",
        source: "chat_suggest",
        idempotency_key: idemKey,
      }),
    });
    const ticket = res?.feedback;
    if (ticket) {
      setMyFeedback((prev) => [ticket, ...prev.filter((x) => x.id !== ticket.id)]);
      const submittedMsg = {
        role: "assistant",
        content: `Submitted **${ticket.ticket_ref}** (${ticket.category_label}) to the SyMoNeuRaL product team (**0 tokens**).`,
        reasoningEffort: "off",
        meta: "0 tokens · feedback submitted",
        streaming: false,
        suggestTurn: true,
        suggestState: { mode: "submitted", ticket },
        suggestTicketRef: ticket.ticket_ref,
      };
      setConvs((prev) => {
        const next = prev.map((c) => {
          if (c.id !== convId) return c;
          const msgs = c.messages.map((m, idx) =>
            idx === msgIndex && m?.suggestState
              ? { ...m, suggestTurn: true, suggestState: { mode: "resolved" } }
              : m
          );
          if (userConfirmText) msgs.push({ role: "user", content: userConfirmText, suggestTurn: true });
          msgs.push(submittedMsg);
          return { ...c, messages: msgs };
        });
        if (user) saveConvs(user.email, next);
        return next;
      });
    }
    return res;
  }

  function openRavenCalcInline(seedRequest = null) {
    if (!user) {
      navigateTo("/calculate/", { spa: true });
      return;
    }
    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const calcTurn = {
      role: "assistant",
      content: "",
      reasoningEffort: "off",
      meta: "RavenCalc · interactive",
      streaming: false,
      appCards: [
        {
          app_id: "ravencalc",
          kind: "interactive",
          title: "RavenCalc",
          standalone_href: "/calculate/",
          request:
            seedRequest && typeof seedRequest === "object" && seedRequest.expression
              ? seedRequest
              : { operation: "differentiate", expression: "x**3 * sin(x)", variable: "x" },
        },
      ],
    };
    setConvs((prev) => {
      const list = [...prev];
      const idx = list.findIndex((c) => c.id === convId);
      if (idx === -1) {
        list.unshift({ id: convId, title: "RavenCalc Workbench", messages: [calcTurn] });
      } else {
        list[idx] = { ...list[idx], messages: [...list[idx].messages, calcTurn] };
      }
      saveConvs(user.email, list);
      return list;
    });
    setActiveConvId(convId);
    setTimeout(() => scrollToBottom(true), 30);
  }

  /** Confirm or decline Symon's offer to open the RavenCalc Workbench (an inferred math turn). */
  function resolveAppOffer(msgIndex, accepted, typedReply = "") {
    const conv = activeConv;
    const offer = conv?.messages?.[msgIndex]?.appOffer;
    if (!conv || !offer || offer.state !== "pending") return;
    setConvs((prev) => {
      const next = prev.map((c) => {
        if (c.id !== conv.id) return c;
        const msgs = c.messages.map((m, idx) =>
          idx === msgIndex ? { ...m, appOffer: { ...offer, state: accepted ? "accepted" : "dismissed" } } : m
        );
        if (typedReply) {
          msgs.push({ role: "user", content: typedReply });
          if (!accepted) {
            msgs.push({
              role: "assistant",
              content: "Okay — staying in chat.",
              reasoningEffort: "off",
              meta: "0 tokens · cancelled",
              streaming: false,
            });
          }
        }
        return { ...c, messages: msgs };
      });
      if (user) saveConvs(user.email, next);
      return next;
    });
    if (accepted) openRavenCalcInline(offer.request || null);
    else setTimeout(() => scrollToBottom(true), 25);
  }

  function startSuggestFlow(categoryHint = "") {
    if (!user) {
      setInputText("/suggest ");
      textareaRef.current?.focus();
      return;
    }
    reqJson("/api/feedback/mine").then((d) => {
      if (Array.isArray(d?.items)) setMyFeedback(d.items);
    }).catch(() => {});

    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const promptTurn = {
      role: "assistant",
      content: "What would you like to suggest or report? Describe your idea, bug, or improvement here — I'll organize it for your confirmation before sending (**0 tokens**), or reply **cancel** to return to chat.",
      reasoningEffort: "off",
      meta: "0 tokens · /suggest",
      streaming: false,
      suggestTurn: true,
      suggestState: {
        mode: "prompt",
        categoryHint: categoryHint || "",
      },
    };
    setConvs((prev) => {
      const list = [...prev];
      const idx = list.findIndex((c) => c.id === convId);
      if (idx === -1) {
        list.unshift({ id: convId, title: "Feedback (/suggest)", messages: [promptTurn] });
      } else {
        list[idx] = { ...list[idx], messages: [...list[idx].messages, promptTurn] };
      }
      saveConvs(user.email, list);
      return list;
    });
    setActiveConvId(convId);
    setTimeout(() => {
      scrollToBottom(true);
      textareaRef.current?.focus();
    }, 30);
  }

  async function runSuggestOrganizeTurn(rawText, categoryHint = "", mergeDraft = null) {
    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const nonSuggestCount = filterNonSuggestMessages(existing?.messages || []).length;
    const draftIdem = `sug_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const prevRaw = String(mergeDraft?.rawText || mergeDraft?.description || "").trim();
    const cleanRev = String(rawText || "").trim();
    const revLine = `Revision requested: ${cleanRev}`;
    const organizeInput = mergeDraft
      ? prevRaw.endsWith(revLine) || prevRaw.toLowerCase() === cleanRev.toLowerCase()
        ? prevRaw
        : `${prevRaw}\n\n${revLine}`
      : rawText;

    const orgRes = await reqJson("/api/feedback/organize", {
      method: "POST",
      body: JSON.stringify({
        text: organizeInput,
        category_hint: categoryHint || mergeDraft?.category || "",
        conversation_title: existing?.title || "",
      }),
    });
    const draft = orgRes?.draft || {};

    if (draft.needs_details && !mergeDraft) {
      startSuggestFlow(categoryHint);
      return;
    }

    const categoryLabel = draft.category_label || draft.category || "Improvement";
    const summaryLines = [
      `I organized this under **${categoryLabel}** (**0 tokens**):`,
      "",
      `- **Title:** ${draft.title || rawText.slice(0, 120)}`,
      `- **Details:** ${draft.description || rawText}`,
    ];
    if (nonSuggestCount > 0) {
      summaryLines.push("");
      summaryLines.push(
        "Reply **confirm** to submit privately, **confirm with chat** to include a reference to this conversation, describe any edits, or say **cancel**."
      );
    } else {
      summaryLines.push("");
      summaryLines.push("Reply **confirm** to submit, describe any edits, or say **cancel**.");
    }

    const userMsg = { role: "user", content: rawText, suggestTurn: true };
    const asstMsg = {
      role: "assistant",
      content: summaryLines.join("\n"),
      reasoningEffort: "off",
      meta: "0 tokens · awaiting confirmation",
      streaming: false,
      suggestTurn: true,
      suggestState: {
        mode: "confirm",
        category: draft.category || mergeDraft?.category || "feature_request",
        title: draft.title || mergeDraft?.title || rawText.slice(0, 120),
        description: draft.description || mergeDraft?.description || rawText,
        rawText: organizeInput,
        conversationConsent: false,
        convTitle: existing?.title || "",
        convMessageCount: nonSuggestCount,
        idempotencyKey: draftIdem,
      },
    };
    setConvs((prev) => {
      const list = [...prev];
      const idx = list.findIndex((c) => c.id === convId);
      if (idx === -1) {
        list.unshift({
          id: convId,
          title: `Suggest: ${(asstMsg.suggestState.title || rawText).slice(0, 34)}`,
          messages: [userMsg, asstMsg],
        });
      } else {
        const cleanedMsgs = list[idx].messages.map((m) =>
          m?.suggestState?.mode === "prompt" || m?.suggestState?.mode === "confirm"
            ? { ...m, suggestTurn: true, suggestState: { mode: "resolved" } }
            : m
        );
        list[idx] = { ...list[idx], messages: [...cleanedMsgs, userMsg, asstMsg] };
      }
      saveConvs(user.email, list);
      return list;
    });
    setActiveConvId(convId);
    setTimeout(() => scrollToBottom(true), 25);
  }

  async function sendMessage(overrideText = null, sendOpts = {}) {
    if (!user) return;
    const { truncateAtIdx = null, skipAbortToggle = false } = sendOpts || {};
    if (abortRef.current && !skipAbortToggle) {
      abortRef.current.abort();
      abortRef.current = null;
      setStreaming(false);
      return;
    }

    const imgUpload = overrideText === null ? attachedImage : null;
    const fileUploads = overrideText === null ? attachedFiles : [];
    const text = (overrideText !== null ? overrideText : inputText).trim();
    if (!text && !imgUpload && fileUploads.length === 0) return;

    // First-party /suggest feedback command (NEVER gated by wallet balance & NEVER consumes tokens)
    const activeLastMsg = activeConv?.messages?.[activeConv.messages.length - 1] || null;
    const activeSuggest = activeLastMsg?.suggestState || null;
    if (/^\/suggest(?:\s+|$)/i.test(text)) {
      setInputText("");
      await runSuggestOrganizeTurn(text);
      return;
    }
    if (activeSuggest?.mode === "prompt" && !imgUpload && fileUploads.length === 0) {
      setInputText("");
      if (SUGGEST_CANCEL_RE.test(text)) {
        cancelSuggestFlow(activeConv.id, activeConv.messages.length - 1, text);
        return;
      }
      await runSuggestOrganizeTurn(text, activeSuggest.categoryHint || "");
      return;
    }
    if (activeSuggest?.mode === "confirm" && !imgUpload && fileUploads.length === 0) {
      if (/^(?:confirm(?:\s+with\s+chat)?|yes(?:\s*,?\s*(?:include|with)\s+chat)?|submit|send(?:\s+it)?|looks\s+good)[.!]?$/i.test(text)) {
        const includeChat = /(?:with|include)\s+chat/i.test(text);
        setInputText("");
        try {
          await submitOrganizedSuggestion(
            activeConv.id,
            activeConv.messages.length - 1,
            {
              category: activeSuggest.category,
              title: activeSuggest.title,
              description: activeSuggest.description,
              conversationConsent: includeChat || Boolean(activeSuggest.conversationConsent),
            },
            activeSuggest.idempotencyKey || "",
            text
          );
        } catch (err) {
          updateSuggestTurnState(
            activeConv.id,
            activeConv.messages.length - 1,
            activeSuggest,
            `Could not submit suggestion: ${err?.message || "request failed"}. Reply **confirm** to retry or **cancel** to discard.`,
            "0 tokens · feedback error"
          );
        }
        return;
      }
      if (SUGGEST_CANCEL_RE.test(text)) {
        setInputText("");
        cancelSuggestFlow(activeConv.id, activeConv.messages.length - 1, text);
        return;
      }
      setInputText("");
      await runSuggestOrganizeTurn(text, activeSuggest.category || "", activeSuggest);
      return;
    }

    const pendingOfferIndex =
      activeLastMsg?.appOffer?.state === "pending" ? activeConv.messages.length - 1 : -1;
    if (pendingOfferIndex >= 0 && !imgUpload && fileUploads.length === 0) {
      if (/^(?:yes|yep|yeah|sure|ok(?:ay)?|confirm|do\s+it|open(?:\s+it)?|open\s+(?:the\s+)?(?:workbench|calculator|ravencalc))[.!]?$/i.test(text)) {
        setInputText("");
        resolveAppOffer(pendingOfferIndex, true, text);
        return;
      }
      if (/^(?:no|nope|cancel|not\s+now|no\s+thanks|never\s*mind)[.!]?$/i.test(text)) {
        setInputText("");
        resolveAppOffer(pendingOfferIndex, false, text);
        return;
      }
      resolveAppOffer(pendingOfferIndex, false); // anything else: keep chatting, the offer lapses
    }

    if (chatUi.composerDisabled) {
      await refreshAvailability();
      return;
    }

    if (!wallet.unlimited && Number(wallet.balance_tokens || 0) <= 0) {
      openPacksModal();
      return;
    }

    setInputText("");
    setEditingMsgIdx(-1);
    if (imgUpload) setAttachedImage(null);
    if (fileUploads.length > 0) setAttachedFiles([]);

    const existing = convs.find((c) => c.id === activeConvId) || null;
    const convId = existing
      ? existing.id
      : `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const rawPrior = existing ? existing.messages : [];
    const priorMessages = truncateAtIdx !== null ? rawPrior.slice(0, truncateAtIdx) : rawPrior;

    const attachedFileNames = fileUploads.map((f) => f.name);
    const userDisplayText =
      text ||
      (imgUpload
        ? `Attached photo: ${imgUpload.name}`
        : `Attached files: ${attachedFileNames.join(", ")}`);
    const filesContextBlock =
      fileUploads.length > 0
        ? "\n\n" +
          fileUploads
            .map((f) => `<attached_file name="${f.name}">\n${f.text}\n</attached_file>`)
            .join("\n\n")
        : "";
    const promptForModel = `${userDisplayText}${filesContextBlock}`.trim();

    const latestUserContent = imgUpload
      ? [
          { type: "image_url", image_url: { url: imgUpload.dataUrl } },
          { type: "text", text: promptForModel },
        ]
      : promptForModel;

    const cleanPrior = filterNonSuggestMessages(priorMessages)
      .filter(
        (m) =>
          m &&
          (m.role === "user" || m.role === "assistant") &&
          m.tone !== "err" &&
          !m.guestAuthPrompt &&
          ((typeof m.content === "string" && m.content.trim().length > 0) ||
            (Array.isArray(m.stickers) && m.stickers.length > 0))
      )
      .map((m) => {
        let contentStr = String(m.modelContextText || m.content || "").trim();
        if (m.role === "user" && m.uploadPreview && !contentStr.includes("[Photo attached]")) {
          contentStr = `[Photo attached by user]\n${contentStr}`;
        }
        if (m.role === "assistant" && Array.isArray(m.stickers) && m.stickers.length > 0) {
          const mediaSummary = m.stickers
            .map((st) => `[Displayed ${st.kind === "image" ? "generated image" : "transparent PNG sticker"}: ${st.alt || "visual artifact"}]`)
            .join(" ");
          contentStr = contentStr ? `${mediaSummary}\n${contentStr}` : mediaSummary;
        }
        return { role: m.role, content: contentStr };
      });

    const reqMessages = [...cleanPrior, { role: "user", content: latestUserContent }].slice(-10);
    const reqStartedMs = Date.now();
    const privacyLabel = PRIVACY_BADGE_LABELS[mcpPrivacyMode] || "Web + MCP";
    const userBubbleMsg = {
      role: "user",
      content: userDisplayText,
      ...(imgUpload ? { uploadPreview: imgUpload.dataUrl } : {}),
      ...(attachedFileNames.length > 0 ? { attachedFileNames } : {}),
      ...(filesContextBlock ? { modelContextText: promptForModel } : {}),
    };

    setConvs((prev) => {
      const list = [...prev];
      const idx = list.findIndex((c) => c.id === convId);
      const pendingTurn = {
        role: "assistant",
        content: "",
        reasoning: "",
        privacyLabel,
        startedAtMs: reqStartedMs,
        meta: "thinking...",
        streaming: true,
      };
      if (idx === -1) {
        list.unshift({
          id: convId,
          title: userDisplayText.slice(0, 44),
          messages: [userBubbleMsg, pendingTurn],
        });
      } else {
        const baseMsgs = truncateAtIdx !== null ? list[idx].messages.slice(0, truncateAtIdx) : list[idx].messages;
        list[idx] = {
          ...list[idx],
          messages: [...baseMsgs, userBubbleMsg, pendingTurn],
        };
      }
      saveConvs(user.email, list);
      return list;
    });
    setActiveConvId(convId);
    setTimeout(() => scrollToBottom(true), 20);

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
        if (!patch.streaming) {
          saveConvs(user.email, next);
        }
        return next;
      });
    };

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setStreaming(true);

    let fullReply = "";
    let fullReasoning = "";
    let usage = null;
    let toolExecutions = [];
    let appCards = [];
    let appOffer = null;
    let stickers = [];
    let streamError = null;
    const reqMaxTokens = Math.min(4096, Math.max(Number(maxTokens || 2560), 2560));
    try {
      // /symonchat/ prefix guarantees Caddy flush_interval -1 applies to SSE chunks
      const res = await fetch("/symonchat/v1/chat/completions", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          ...(selectedModel ? { model: selectedModel } : {}),
          messages: reqMessages,
          max_tokens: reqMaxTokens,
          temperature: Number(temperature ?? 0.45),
          mcp_privacy_mode: mcpPrivacyMode || "standard",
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
            if (chunk.error) {
              streamError = chunk.error;
            }
            if (Array.isArray(chunk.stickers) && chunk.stickers.length > 0) {
              stickers = chunk.stickers;
              updateLastAssistant({ stickers, streaming: true });
            }
            if (Array.isArray(chunk.app_offers) && chunk.app_offers.length > 0) {
              appOffer = { ...chunk.app_offers[0], state: "pending" };
              updateLastAssistant({ appOffer, streaming: true });
            }
            if (Array.isArray(chunk.app_cards) && chunk.app_cards.length > 0) {
              appCards = chunk.app_cards;
              updateLastAssistant({ appCards, streaming: true });
            }
            if (chunk.queue) {
              updateLastAssistant({ queue: chunk.queue, streaming: true });
            }
            if (chunk.mcp_status) {
              const phase = chunk.mcp_status.phase;
              updateLastAssistant({
                meta: phase === "executing_tools" ? "running tools..." : "selecting tools...",
                streaming: true,
              });
            }
            const rDelta = chunk.choices?.[0]?.delta?.reasoning_content;
            if (rDelta) {
              fullReasoning += rDelta;
              updateLastAssistant({ reasoning: fullReasoning, streaming: true });
              scrollToBottom();
            }
            const delta = chunk.choices?.[0]?.delta?.content;
            if (delta) {
              fullReply += delta;
              updateLastAssistant({ content: fullReply, reasoning: fullReasoning, queue: null, streaming: true });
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

      if (streamError) {
        if (Number(streamError.status) === 402) {
          updateLastAssistant(
            {
              content: streamError.detail || "Insufficient SymonChat tokens. Choose a token pack to continue.",
              meta: "0 tokens",
              streaming: false,
              tone: "warn",
            },
            true
          );
          refreshBalance().catch(() => {});
          openPacksModal();
          return;
        }
        throw new Error(streamError.detail || "Generation failed.");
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
        const displayTok = usage.billed_tokens ?? usage.total_tokens;
        metaText = `${displayTok} tok${tps}${rem}`;
        if (usage.remaining_tokens !== undefined) {
          setWallet((prev) => ({ ...prev, balance_tokens: usage.remaining_tokens }));
        }
      }
      updateLastAssistant({
        content: fullReply,
        reasoning: fullReasoning,
        queue: null,
        meta: metaText,
        streaming: false,
        ...(toolExecutions.length > 0 ? { toolExecutions } : {}),
        ...(appCards.length > 0 ? { appCards } : {}),
        ...(appOffer ? { appOffer } : {}),
        ...(stickers.length > 0 ? { stickers } : {}),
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
  const activeModelLabel = wallet.active_model_label || chatStatus.active_model_label || "Symon 27B";
  const activeBuildNote = wallet.build_note || "Symon 27B";
  const chatUi = deriveChatUiState(chatStatus, {
    isAdmin: isAdminUser(user),
    selectedModel,
    commissionedModels,
    modelsLoaded,
    streaming,
    unlimited: Boolean(wallet.unlimited),
    balanceNum,
  });

  function submitGuestPrompt(overrideText = null) {
    const imgUpload = overrideText === null ? attachedImage : null;
    const fileUploads = overrideText === null ? attachedFiles : [];
    const text = (overrideText !== null ? overrideText : inputText).trim();
    const label =
      text ||
      (imgUpload
        ? `Attached photo: ${imgUpload.name}`
        : fileUploads.length > 0
        ? `Attached files: ${fileUploads.map((f) => f.name).join(", ")}`
        : "Message Symon");
    try {
      if (text || imgUpload || fileUploads.length > 0) {
        sessionStorage.setItem(
          "symon_handoff_v1",
          JSON.stringify({
            text,
            selectedModel,
            attachedImage: imgUpload,
            attachedFiles: fileUploads,
            mcpPrivacyMode,
          })
        );
      }
    } catch {
      // ignore quota error
    }
    setInputText("");
    setAttachedImage(null);
    if (fileUploads.length > 0) setAttachedFiles([]);
    const isSuggestGuest = /^\/suggest(?:\s+|$)/i.test(label);
    setGuestFeed((prev) => [
      ...prev,
      { role: "user", content: label, ...(imgUpload ? { uploadPreview: imgUpload.dataUrl } : {}) },
      {
        role: "assistant",
        guestAuthPrompt: true,
        suggestAuthPrompt: isSuggestGuest,
        content: isSuggestGuest
          ? "Sign in or create a free account to send `/suggest` feedback directly to the SyMoNeuRaL product team (**0 tokens** required — no credit card needed)."
          : "Sign in, create an account, or purchase tokens in the **top right** to continue — your session will bring you right back here.",
      },
    ]);
    setTimeout(() => scrollToBottom(true), 20);
  }

  if (!user && homeMode) {
    const guestUi = deriveChatUiState(chatStatus, {
      isAdmin: false,
      selectedModel,
      commissionedModels,
      modelsLoaded,
      unlimited: true,
    });
    const publicChatState = guestUi.bannerDataAttr === "1"
      ? "Chat disabled"
      : guestUi.bannerDataAttr === "model-disabled"
      ? "Model disabled"
      : "Chat Ready";
    const showAdminPauseBanner = publicChatState === "Chat disabled" || publicChatState === "Model disabled";
    const navActiveId = "overview";

    return (
      <div ref={viewportRef} className="chat-viewport">
        <AppShell
          id="sc-home-chat"
          title="SyMoNeuRaL"
          subtitle=""
          drawerOpen={railOpen}
          onToggleDrawer={() => setRailOpen((v) => !v)}
          onCloseDrawer={() => setRailOpen(false)}
          sidebarHeader={
            <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setRailOpen(false))}>
              <span className="brand-mark">
                <IconBrandGlyph size={20} />
              </span>
              <span>SyMoNeuRaL</span>
            </a>
          }
          sidebarBody={
            <SiteDrawerNav
              user={null}
              activeId={navActiveId}
              onNavigate={() => setRailOpen(false)}
              onOpenSuggest={() => {
                setRailOpen(false);
                setInputText("/suggest ");
                submitGuestPrompt("/suggest");
              }}
            />
          }
          sidebarStatus={<GpuHealthCard />}
          sidebarFooter={<DrawerSessionFooter user={null} />}
          topRight={<PublicTopRight user={null} />}
          bottomBar={
            <ChatComposer
              value={inputText}
              onChange={setInputText}
              onFocusInput={() => setTimeout(() => textareaRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }), 140)}
              onSend={() => submitGuestPrompt()}
              onOpenPlugins={() => setPluginsOpen(true)}
              onOpenRavenCalc={() => navigateTo("/calculate/", { spa: true })}
              onStartSuggest={() => {
                setInputText("/suggest ");
                submitGuestPrompt("/suggest");
              }}
              placeholder={
                showAdminPauseBanner
                  ? guestUi.placeholder
                  : "Ask Symon anything…"
              }
              buildNote={activeModelLabel}
              inputRef={textareaRef}
              disabled={showAdminPauseBanner}
              disabledPlaceholder={guestUi.placeholder || "Chat is temporarily unavailable."}
              disabledNote={publicChatState}
              statusLabel={showAdminPauseBanner ? publicChatState : "Ready"}
              statusTone={showAdminPauseBanner ? guestUi.tone : "ok"}
              attachedImage={attachedImage}
              onPickImage={handlePickImage}
              onClearImage={() => setAttachedImage(null)}
              attachedFiles={attachedFiles}
              onPickFile={handlePickFile}
              onClearFile={(idx) => setAttachedFiles((prev) => prev.filter((_, j) => j !== idx))}
              mcpPrivacyMode={mcpPrivacyMode}
            />
          }
        >
          <div className="chat-workspace-row">
            <div ref={scrollRef} id="sc-scroll" className="thread-scroll">
              {guestFeed.length === 0 ? (
                <div id="sc-welcome" className="welcome">
                  <div className="welcome-logo" style={{ background: "transparent", border: "none", width: 72, height: 72 }}>
                    <IconBrandGlyph size={72} />
                  </div>
                  <h2>Symon 27B</h2>
                  <p className="welcome-tagline">{WELCOME_TAGLINE}</p>
                  <p className="welcome-onboarding">{WELCOME_MESSAGE}</p>
                  <RavenCalcFeature />
                  {showAdminPauseBanner ? (
                    <span className={`status-pill tone-${guestUi.tone}`} data-public-chat-state={publicChatState}>
                      <span className={`status-dot ${guestUi.tone}`} />
                      <span>{publicChatState}</span>
                    </span>
                  ) : (
                    <span data-public-chat-state={publicChatState} hidden />
                  )}
                </div>
              ) : (
                <div id="sc-log" className="thread">
                  <span data-public-chat-state={publicChatState} hidden />
                  {guestFeed.map((m, i) =>
                    m.role === "user" ? (
                      <div key={`gu-${i}`} className="turn user">
                        <div className="bubble">
                          {m.uploadPreview && (
                            <img className="user-upload-thumb" src={m.uploadPreview} alt="Uploaded source" />
                          )}
                          <div>{m.content}</div>
                        </div>
                      </div>
                    ) : (
                      <div key={`ga-${i}`} className="turn assistant" data-guest-auth-prompt="1">
                        <div className="asst-col">
                          <div className="asst-header-bar">
                            <div className="asst-header-left">
                              <div className="avatar" aria-hidden="true">
                                <IconBrandGlyph size={16} alt="" />
                              </div>
                              <span className="asst-model-title">{activeModelLabel}</span>
                            </div>
                          </div>
                          <div className="asst-body">
                            <RichMarkdown content={m.content} />
                            <div className="guest-feed-cta-row">
                              <a
                                id="guest-signin-cta"
                                className="btn btn-primary btn-sm"
                                href={m.suggestAuthPrompt ? "/symonchat/?auth=signin&next=%2Fsuggest%2F" : "/symonchat/?auth=signin&next=/"}
                                onClick={(e) =>
                                  handleLinkClick(
                                    e,
                                    m.suggestAuthPrompt ? "/symonchat/?auth=signin&next=%2Fsuggest%2F" : "/symonchat/?auth=signin&next=/",
                                    true
                                  )
                                }
                              >
                                Sign in
                              </a>
                              <a
                                className="btn btn-sm"
                                href={m.suggestAuthPrompt ? "/symonchat/?auth=signup&next=%2Fsuggest%2F" : "/symonchat/?auth=signup&next=/"}
                                onClick={(e) =>
                                  handleLinkClick(
                                    e,
                                    m.suggestAuthPrompt ? "/symonchat/?auth=signup&next=%2Fsuggest%2F" : "/symonchat/?auth=signup&next=/",
                                    true
                                  )
                                }
                              >
                                Create account
                              </a>
                              {!m.suggestAuthPrompt && (
                                <a
                                  className="btn btn-sm"
                                  href="/pricing/?next=/"
                                  onClick={(e) => handleLinkClick(e, "/pricing/?next=/", true)}
                                >
                                  Buy Tokens
                                </a>
                              )}
                            </div>
                          </div>
                        </div>
                      </div>
                    )
                  )}
                </div>
              )}
            </div>
          </div>
        </AppShell>

        <ToolsPage
          open={pluginsOpen}
          onClose={() => setPluginsOpen(false)}
          authenticated={false}
          notice={customMcpNotice}
          mcpPrivacyMode={mcpPrivacyMode}
          onStartSuggest={() => {
            setInputText("/suggest ");
            submitGuestPrompt("/suggest");
          }}
          onQuickPrompt={(p) => submitGuestPrompt(p)}
        />
      </div>
    );
  }

  // Signed-out state on /symonchat/: clear sign-in card inside shared AppShell (ZERO guest trial)
  if (!user) {
    const signInParams = new URLSearchParams(window.location.search);
    const nextParam = signInParams.get("next") || "";
    const forApps = nextParam === "/apps/" || nextParam.startsWith("/apps/") || nextParam.startsWith("/apps?");
    const sessionExpired = signInParams.get("reason") === "expired";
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
          title={forApps ? "Symon Portal" : "SymonChat"}
          subtitle={forApps ? "Sign in" : publicSignInUi.subtitleSuffix ? `Sign in · ${publicSignInUi.subtitleSuffix}` : "Sign in to chat"}
          drawerOpen={railOpen}
          onToggleDrawer={() => setRailOpen((v) => !v)}
          onCloseDrawer={() => setRailOpen(false)}
          sidebarBody={
            <SiteDrawerNav
              user={null}
              activeId="symonchat"
              onNavigate={() => setRailOpen(false)}
              onOpenSuggest={() => {
                setRailOpen(false);
                navigateTo("/symonchat/?auth=signin&next=%2Fsuggest%2F", { spa: true });
                setAuthMode("signin");
                setAuthMsg({ text: "Sign in to submit /suggest feedback (0 tokens).", kind: "ok" });
              }}
            />
          }
          sidebarStatus={<GpuHealthCard />}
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
                className="modal-card auth-card-commercial"
                style={{ maxWidth: 424, margin: "0 auto" }}
                role="region"
                aria-label={forApps ? "Sign in to Symon Portal" : "Sign in to SymonChat"}
              >
                <div className="auth-brand-row">
                  <span className="brand-mark" aria-hidden="true">
                    <IconBrandGlyph size={22} />
                  </span>
                  <div>
                    <h2>
                      {authMode === "recover"
                        ? "Reset your password"
                        : authMode === "signup"
                          ? "Create your SyMoNeuRaL account"
                          : forApps
                            ? "Sign in to Symon Portal"
                            : "Sign in to SymonChat"}
                    </h2>
                    <p className="auth-card-sub">
                      {authMode === "recover"
                        ? "Secure single-use password recovery for your account."
                        : forApps
                          ? "Use your SyMoNeuRaL account to open your apps."
                          : "Dedicated local compute — no third-party model APIs."}
                    </p>
                  </div>
                </div>

                {sessionExpired && (
                  <div
                    className="notice warn"
                    data-session-expired="1"
                    style={{ marginTop: 0, marginBottom: 12 }}
                    role="alert"
                  >
                    <strong>Session expired.</strong> Please sign in again to return to your apps.
                  </div>
                )}

                {!forApps && publicSignInUi.bannerTitle && (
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
                  <>
                    <GitHubOAuthButton
                      nextPath={nextParam || "/symonchat/"}
                      mode="signin"
                      prefillEmail={inEmail}
                      onOAuthError={(msg) => setAuthMsg({ text: msg, kind: "err" })}
                      onAuthNotice={(n) => setAuthMsg(n)}
                      onAuthSuccess={async (res) => {
                        const targetNext = sanitizeNextPath(new URLSearchParams(window.location.search).get("next"));
                        if (targetNext && res?.user && (isAdminUser(res.user) || !isAdminOnlyPath(targetNext))) {
                          navigateTo(targetNext, { spa: true, replace: true });
                          return;
                        }
                        if (window.location.search) window.history.replaceState({}, "", "/symonchat/");
                        await boot();
                      }}
                    />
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
                        <PasswordInput
                          id="sc-in-pw"
                          name="password"
                          autoComplete="current-password"
                          required
                          value={inPw}
                          onChange={(e) => setInPw(e.target.value)}
                        />
                      </label>
                      <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
                        Continue to SymonChat
                      </button>
                      <button
                        id="btn-auth-recover-open"
                        type="button"
                        className="auth-recover-link"
                        onClick={() => {
                          setAuthMode("recover");
                          setAuthMsg({ text: "", kind: "" });
                        }}
                      >
                        Forgot password?
                      </button>
                    </form>
                  </>
                ) : authMode === "recover" ? (
                  <PasswordResetPanel
                    initialToken={recoverToken}
                    initialEmail={inEmail}
                    nextPath={nextParam || "/symonchat/"}
                    onMessage={setAuthMsg}
                    onSuccess={(resetEmail) => {
                      setRecoverToken("");
                      setAuthMode("signin");
                      if (resetEmail) setInEmail(resetEmail);
                      if (window.location.search.includes("setup=")) {
                        window.history.replaceState({}, "", "/symonchat/");
                      }
                      setAuthMsg({ text: "Password updated. Sign in with your new password.", kind: "ok" });
                    }}
                    onBack={() => {
                      setRecoverToken("");
                      setAuthMode("signin");
                      setAuthMsg({ text: "", kind: "" });
                    }}
                  />
                ) : (
                  <>
                    <GitHubOAuthButton
                      nextPath={nextParam || "/symonchat/"}
                      mode="signup"
                      prefillEmail={upEmail}
                      onOAuthError={(msg) => setAuthMsg({ text: msg, kind: "err" })}
                      onAuthNotice={(n) => setAuthMsg(n)}
                      onAuthSuccess={async (res) => {
                        const targetNext = sanitizeNextPath(new URLSearchParams(window.location.search).get("next"));
                        if (targetNext && res?.user && (isAdminUser(res.user) || !isAdminOnlyPath(targetNext))) {
                          navigateTo(targetNext, { spa: true, replace: true });
                          return;
                        }
                        if (window.location.search) window.history.replaceState({}, "", "/symonchat/");
                        await boot();
                      }}
                    />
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
                        <PasswordInput
                          id="sc-up-pw1"
                          name="password"
                          minLength={8}
                          autoComplete="new-password"
                          required
                          value={upPw1}
                          onChange={(e) => setUpPw1(e.target.value)}
                        />
                      </label>
                      <label className="field">
                        <span>Confirm Password</span>
                        <PasswordInput
                          id="sc-up-pw2"
                          name="password2"
                          minLength={8}
                          autoComplete="new-password"
                          required
                          value={upPw2}
                          onChange={(e) => setUpPw2(e.target.value)}
                        />
                      </label>
                      <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 42 }}>
                        Create Account
                      </button>
                      <p className="auth-note">
                        Prepaid token packs start at $9 via Stripe Checkout. Accounts activate immediately without email verification. By creating an account you agree to our{" "}
                        <a href="/terms/" onClick={(e) => handleLinkClick(e, "/terms/", true)}>
                          Terms
                        </a>{" "}
                        and{" "}
                        <a href="/privacy/" onClick={(e) => handleLinkClick(e, "/privacy/", true)}>
                          Privacy Policy
                        </a>.
                      </p>
                    </form>
                  </>
                )}

                {authMsg.text && (
                  <div id="sc-auth-msg" className={`notice ${authMsg.kind}`} role="alert">
                    {authMsg.text}
                  </div>
                )}

                <div className="auth-footer-links">
                  <a href="/terms/" onClick={(e) => handleLinkClick(e, "/terms/", true)}>Terms</a>
                  <span aria-hidden="true">·</span>
                  <a href="/privacy/" onClick={(e) => handleLinkClick(e, "/privacy/", true)}>Privacy</a>
                  <span aria-hidden="true">·</span>
                  <a href="/pricing/" onClick={(e) => handleLinkClick(e, "/pricing/", true)}>Pricing</a>
                  <span aria-hidden="true">·</span>
                  <a href="mailto:support@symoneural.com">Support</a>
                </div>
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
          setPluginsOpen(true);
        }}
      >
        <span className="drawer-item-icon"><IconSliders /></span>
        <span className="drawer-item-label">Tools</span>
      </button>
      <button
        id="btn-toggle-feedback"
        type="button"
        className="drawer-item"
        title="Suggest a feature, report a bug, or share feedback (/suggest · 0 tokens)"
        onClick={() => {
          setRailOpen(false);
          startSuggestFlow("");
        }}
      >
        <span className="drawer-item-icon"><IconChat /></span>
        <span className="drawer-item-label">/suggest</span>
        <span className="drawer-item-hint">0t</span>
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
      <button
        id="btn-toggle-account"
        type="button"
        className="drawer-item"
        aria-controls="account-pop"
        aria-expanded={String(accountOpen)}
        onClick={() => {
          setRailOpen(false);
          setPwMsg({ text: "", kind: "" });
          setAccountOpen(true);
        }}
      >
        <span className="drawer-item-icon"><IconUsers /></span>
        <span>Account</span>
      </button>
      {activeConv && activeConv.messages.length > 0 && (
        <button
          id="btn-export-conv"
          type="button"
          className="drawer-item"
          onClick={() => {
            setRailOpen(false);
            exportConversationMarkdown(activeConv, activeModelLabel);
          }}
        >
          <span className="drawer-item-icon"><IconChat /></span>
          <span>Export .md</span>
        </button>
      )}
    </div>
  );

  const searchLower = convSearch.trim().toLowerCase();
  const filteredConvs = searchLower
    ? convs.filter((c) => {
        if (String(c.title || "").toLowerCase().includes(searchLower)) return true;
        return Array.isArray(c.messages) && c.messages.some((m) => String(m?.content || "").toLowerCase().includes(searchLower));
      })
    : convs;

  const recentConvsSlot = (
    <div className="drawer-section">
      <div className="drawer-section-label">Recent</div>
      {convs.length > 0 && (
        <div className="conv-search-wrap">
          <input
            id="conv-search-input"
            type="search"
            className="conv-search-input"
            placeholder="Search chats..."
            aria-label="Search conversations"
            value={convSearch}
            onChange={(e) => setConvSearch(e.target.value)}
          />
          {convSearch && (
            <button
              type="button"
              className="conv-search-clear"
              aria-label="Clear search"
              onClick={() => setConvSearch("")}
            >
              ×
            </button>
          )}
        </div>
      )}
      <div id="conv-list">
        {filteredConvs.length === 0 ? (
          <div className="conv-empty">{convs.length === 0 ? "No conversations yet." : "No matching chats."}</div>
        ) : (
          filteredConvs.map((c) => (
            <div
              key={c.id}
              className={`conv-item ${c.id === activeConvId ? "active" : ""}`}
              onClick={() => {
                if (renamingConvId === c.id) return;
                setActiveConvId(c.id);
                setEditingMsgIdx(-1);
                setRailOpen(false);
              }}
            >
              {renamingConvId === c.id ? (
                <input
                  type="text"
                  className="conv-rename-input"
                  value={renameDraft}
                  autoFocus
                  aria-label="Rename conversation"
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => setRenameDraft(e.target.value)}
                  onBlur={() => handleSaveRename(c.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleSaveRename(c.id);
                    } else if (e.key === "Escape") {
                      e.preventDefault();
                      setRenamingConvId(null);
                    }
                  }}
                />
              ) : (
                <span className="conv-title">{c.title || "New Chat"}</span>
              )}
              <div className="conv-actions">
                <button
                  type="button"
                  className="conv-rename"
                  title="Rename chat"
                  aria-label={`Rename ${c.title || "New Chat"}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setRenamingConvId(c.id);
                    setRenameDraft(c.title || "New Chat");
                  }}
                >
                  ✎
                </button>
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
            <span className="brand-mark">
              <IconBrandGlyph size={20} />
            </span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={
          <SiteDrawerNav
            user={user}
            activeId={homeMode ? "overview" : "symonchat"}
            onNavigate={() => setRailOpen(false)}
            topSlot={chatActionsSlot}
            bottomSlot={recentConvsSlot}
            showSuggest={false}
          />
        }
        sidebarStatus={<GpuHealthCard />}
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
            {activeConv && activeConv.messages.length > 0 && (
              <button
                id="btn-share-chat"
                type="button"
                className={`bar-icon-btn ${activeConv.share ? "active" : ""}`}
                title={activeConv.share ? "Shared — manage link" : "Share chat"}
                aria-label={activeConv.share ? "Shared chat: manage link" : "Share chat"}
                onClick={() => setShareOpen(true)}
              >
                <IconShare />
              </button>
            )}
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
              className="toolbar-fluid toolbar-zero"
              style={{ display: !wallet.unlimited && balanceNum <= 0 ? "block" : "none" }}
            >
              <span className="toolbar-msg">
                <strong>0 tokens</strong> · Top up to continue.
              </span>
              <button id="btn-zero-buy" type="button" className="btn btn-zero-buy btn-sm" onClick={openPacksModal}>
                Buy Credits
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
              </Toolbar>
            )}
          </>
        }
        bottomBar={
          <ChatComposer
            value={inputText}
            onChange={setInputText}
            onFocusInput={() => setTimeout(() => scrollToBottom(true), 140)}
            onSend={() => sendMessage()}
            onOpenPlugins={() => setPluginsOpen(true)}
            onOpenRavenCalc={openRavenCalcInline}
            onStartSuggest={() => startSuggestFlow("")}
            streaming={streaming}
            placeholder={
              activeConv?.messages?.[activeConv.messages.length - 1]?.suggestState?.mode === "prompt"
                ? "Describe your suggestion, or type 'cancel' to return to chat…"
                : activeConv?.messages?.[activeConv.messages.length - 1]?.suggestState?.mode === "confirm"
                ? "Reply 'confirm' to submit, describe edits, or type 'cancel' to return to chat…"
                : chatUi.placeholder || "Ask Symon anything…"
            }
            buildNote={chatUi.composerNote || activeBuildNote}
            inputRef={textareaRef}
            disabled={chatUi.composerDisabled}
            disabledPlaceholder={chatUi.placeholder || "Chat is temporarily unavailable."}
            disabledNote={chatUi.composerNote || "Administrator paused new chat generations · server-enforced"}
            statusLabel={chatUi.badgeText}
            statusTone={chatUi.tone}
            attachedImage={attachedImage}
            onPickImage={handlePickImage}
            onClearImage={() => setAttachedImage(null)}
            attachedFiles={attachedFiles}
            onPickFile={handlePickFile}
            onClearFile={(idx) => setAttachedFiles((prev) => prev.filter((_, j) => j !== idx))}
            mcpPrivacyMode={mcpPrivacyMode}
          />
        }
      >
        <div className="chat-workspace-row">
          <div ref={scrollRef} id="sc-scroll" className="thread-scroll">
            {!activeConv || activeConv.messages.length === 0 ? (
              <div id="sc-welcome" className="welcome">
                <div className="welcome-logo" style={{ background: "transparent", border: "none", width: 56, height: 56 }}>
                  <IconBrandGlyph size={52} />
                </div>
                <h2>Symon 27B</h2>
                <p className="welcome-tagline">{WELCOME_TAGLINE}</p>
                <p className="welcome-onboarding">{WELCOME_MESSAGE}</p>
                <RavenCalcFeature onTry={() => setInputText(RAVENCALC_TRY_PROMPT)} />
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
                      <div className="bubble">
                        {m.uploadPreview && (
                          <img className="user-upload-thumb" src={m.uploadPreview} alt="Uploaded source" />
                        )}
                        {Array.isArray(m.attachedFileNames) && m.attachedFileNames.length > 0 && (
                          <div className="user-attach-pills">
                            {m.attachedFileNames.map((fn, fi) => (
                              <span key={`${fn}-${fi}`} className="user-attach-pill mono">{fn}</span>
                            ))}
                          </div>
                        )}
                        {editingMsgIdx === i ? (
                          <div className="user-edit-box">
                            <textarea
                              className="user-edit-textarea"
                              aria-label="Edit message"
                              value={editDraftText}
                              onChange={(e) => setEditDraftText(e.target.value)}
                            />
                            <div className="user-edit-bar">
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() => {
                                  setEditingMsgIdx(-1);
                                  setEditDraftText("");
                                }}
                              >
                                Cancel
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                onClick={() => {
                                  const nextText = editDraftText.trim();
                                  setEditingMsgIdx(-1);
                                  if (!nextText) return;
                                  sendMessage(nextText, { truncateAtIdx: i, skipAbortToggle: true });
                                }}
                              >
                                Save &amp; Send
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div>{m.content}</div>
                        )}
                      </div>
                      {!streaming && editingMsgIdx !== i && !m.uploadPreview && (
                        <div className="user-turn-actions">
                          <button
                            type="button"
                            className="meta-copy icon-action-btn"
                            data-action="edit"
                            aria-label="Edit message"
                            title="Edit message"
                            onClick={() => {
                              setEditingMsgIdx(i);
                              setEditDraftText(m.content || "");
                            }}
                          >
                            <IconPencil />
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div key={`a-${i}`} className="turn assistant">
                      <div className="asst-col">
                        <div className="asst-header-bar">
                          <div className="asst-header-left">
                            <div className="avatar" aria-hidden="true">
                              <IconBrandGlyph size={16} alt="" />
                            </div>
                            <span className="asst-model-title">{activeModelLabel}</span>
                            {m.privacyLabel && (
                              <span className="asst-privacy-tag" title="Privacy & data egress tier used for this turn">
                                {m.privacyLabel}
                              </span>
                            )}
                          </div>
                        </div>
                        {(m.reasoning || (m.streaming && !m.content && !m.queue && !Array.isArray(m.stickers))) && (
                          <ThinkingTrace
                            reasoning={m.reasoning}
                            streaming={Boolean(m.streaming)}
                            hasAnswer={Boolean(m.content)}
                            effort=""
                            startedAtMs={m.startedAtMs}
                          />
                        )}
                        {m.queue && m.streaming && !m.content && (
                          <WaitingLoungeCard queue={m.queue} />
                        )}
                        {Array.isArray(m.toolExecutions) && m.toolExecutions.length > 0 && (
                          <details className="tool-disclosure" open={m.toolExecutions.length <= 2}>
                            <summary>
                              <span>
                                Verified tools · {m.toolExecutions.length} run{m.toolExecutions.length > 1 ? "s" : ""}
                              </span>
                            </summary>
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
                                  <span className="mono tool-attr-meta" title={rec.execution_id || undefined}>
                                    {[rec.read_only ? "read-only" : "", rec.latency_ms !== undefined ? `${rec.latency_ms}ms` : ""].filter(Boolean).join(" · ")}
                                  </span>
                                </div>
                              ))}
                            </div>
                          </details>
                        )}
                        <div
                          className={`asst-body ${m.streaming ? "cursor-blink" : ""}`}
                          data-suggest-mode={m.suggestState?.mode || undefined}
                          data-suggest-ticket={m.suggestTicketRef || m.suggestState?.ticket?.ticket_ref || undefined}
                          style={
                            m.tone === "warn"
                              ? { color: "var(--amber)" }
                              : m.tone === "err"
                              ? { color: "var(--red)" }
                              : undefined
                          }
                        >
                          {Array.isArray(m.appCards) &&
                            m.appCards.map((ac, ai) => (
                              <FirstPartyAppCard
                                key={`app-${ai}`}
                                card={ac}
                                onOpenArtifact={setActiveArtifact}
                                onBalanceUpdate={(rem) => setWallet((prev) => ({ ...prev, balance_tokens: rem }))}
                                onRequireCredits={openPacksModal}
                                onAskSymon={(promptText) => sendMessage(promptText)}
                                onCardUpdate={(updatedCard) => {
                                  setConvs((prev) => {
                                    const next = prev.map((c) => {
                                      if (c.id !== activeConv.id) return c;
                                      const msgs = c.messages.map((msg, mi) => {
                                        if (mi !== i) return msg;
                                        const nextCards = Array.isArray(msg.appCards) ? [...msg.appCards] : [];
                                        nextCards[ai] = updatedCard;
                                        return { ...msg, appCards: nextCards };
                                      });
                                      return { ...c, messages: msgs };
                                    });
                                    saveConvs(user.email, next);
                                    return next;
                                  });
                                }}
                              />
                            ))}
                          {Array.isArray(m.stickers) &&
                            m.stickers.map((st, si) => (
                              <StickerAttachmentCard
                                key={`stk-${si}`}
                                sticker={st}
                                onOpenArtifact={setActiveArtifact}
                              />
                            ))}
                          {m.streaming && !m.content && (!m.reasoningEffort || m.reasoningEffort === "off") && /image|sticker|sigil/i.test(m.meta || "") && (
                            <div className="media-generating-card" role="status">
                              <span className="thinking-pulse" aria-hidden="true">
                                <span />
                                <span />
                                <span />
                              </span>
                              <span>{m.meta}</span>
                            </div>
                          )}
                          <RichMarkdown content={m.content} streaming={Boolean(m.streaming)} onOpenArtifact={setActiveArtifact} />
                          {m.suggestState?.mode === "prompt" && !m.streaming && (
                            <div className="suggest-action-row" role="group" aria-label="Suggestion prompt actions">
                              <button
                                type="button"
                                className="btn btn-sm"
                                data-suggest-cancel
                                onClick={() => cancelSuggestFlow(activeConv.id, i)}
                              >
                                Cancel
                              </button>
                            </div>
                          )}
                          {m.suggestState?.mode === "confirm" && !m.streaming && (
                            <div className="suggest-action-row" role="group" aria-label="Suggestion confirmation actions">
                              <button
                                type="button"
                                className="btn btn-sm btn-primary"
                                data-suggest-confirm
                                onClick={() =>
                                  submitOrganizedSuggestion(
                                    activeConv.id,
                                    i,
                                    {
                                      category: m.suggestState.category,
                                      title: m.suggestState.title,
                                      description: m.suggestState.description,
                                      conversationConsent: false,
                                    },
                                    m.suggestState.idempotencyKey || "",
                                  ).catch((err) =>
                                    updateSuggestTurnState(
                                      activeConv.id,
                                      i,
                                      m.suggestState,
                                      `Could not submit suggestion: ${err?.message || "request failed"}. Click **Submit** to retry or **Cancel** to discard.`,
                                      "0 tokens · feedback error",
                                    ),
                                  )
                                }
                              >
                                Submit
                              </button>
                              {Number(m.suggestState.convMessageCount || 0) > 0 && (
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  data-suggest-confirm-chat
                                  onClick={() =>
                                    submitOrganizedSuggestion(
                                      activeConv.id,
                                      i,
                                      {
                                        category: m.suggestState.category,
                                        title: m.suggestState.title,
                                        description: m.suggestState.description,
                                        conversationConsent: true,
                                      },
                                      m.suggestState.idempotencyKey || "",
                                    ).catch((err) =>
                                      updateSuggestTurnState(
                                        activeConv.id,
                                        i,
                                        m.suggestState,
                                        `Could not submit suggestion: ${err?.message || "request failed"}. Click **Submit** to retry or **Cancel** to discard.`,
                                        "0 tokens · feedback error",
                                      ),
                                    )
                                  }
                                >
                                  Submit with chat
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn btn-sm"
                                data-suggest-cancel
                                onClick={() => cancelSuggestFlow(activeConv.id, i)}
                              >
                                Cancel
                              </button>
                            </div>
                          )}
                          {m.appOffer?.state === "pending" && !m.streaming && (
                            <div className="app-offer" role="group" aria-label="RavenCalc offer" data-app-offer={m.appOffer.app_id}>
                              <span className="app-offer-icon"><IconCalculator /></span>
                              <span className="app-offer-text">
                                <strong>Work this in the RavenCalc Workbench?</strong>
                                {m.appOffer.request?.expression && <code>{m.appOffer.request.expression}</code>}
                              </span>
                              <span className="app-offer-actions">
                                <button type="button" className="btn btn-sm btn-primary" data-offer-accept onClick={() => resolveAppOffer(i, true)}>
                                  Open Workbench
                                </button>
                                <button type="button" className="btn btn-sm" data-offer-dismiss onClick={() => resolveAppOffer(i, false)}>
                                  Not now
                                </button>
                              </span>
                            </div>
                          )}
                        </div>
                        <div className="asst-meta">
                          <span>{m.meta || ""}</span>
                          {!m.streaming && (m.content || m.tone === "err" || m.tone === "warn") && (
                            <div className="asst-meta-actions">
                              {i > 0 && activeConv.messages[i - 1]?.role === "user" && !activeConv.messages[i - 1]?.uploadPreview && (
                                <button
                                  type="button"
                                  className="meta-copy icon-action-btn"
                                  data-action="retry"
                                  aria-label="Retry response"
                                  title="Retry response"
                                  onClick={() => {
                                    const prevPrompt = m.retryPrompt || activeConv.messages[i - 1]?.content || "";
                                    if (!prevPrompt) return;
                                    sendMessage(prevPrompt, {
                                      truncateAtIdx: i - 1,
                                      skipAbortToggle: true,
                                    });
                                  }}
                                >
                                  <IconRefresh width={15} height={15} />
                                </button>
                              )}
                              {m.content && (
                                <>
                                  <button
                                    type="button"
                                    className={`meta-copy icon-action-btn${feedbackMap[i] === "up" ? " active" : ""}`}
                                    data-action="good"
                                    aria-label={feedbackMap[i] === "up" ? "Marked helpful" : "Mark response helpful"}
                                    title={feedbackMap[i] === "up" ? "Helpful" : "Helpful"}
                                    onClick={() => setFeedbackMap((prev) => ({ ...prev, [i]: prev[i] === "up" ? "" : "up" }))}
                                  >
                                    <IconThumbUp active={feedbackMap[i] === "up"} />
                                  </button>
                                  <button
                                    type="button"
                                    className={`meta-copy icon-action-btn${copiedIdx === i ? " active" : ""}`}
                                    data-action="copy"
                                    aria-label={copiedIdx === i ? "Copied response" : "Copy response"}
                                    title={copiedIdx === i ? "Copied" : "Copy response"}
                                    onClick={() => {
                                      navigator.clipboard?.writeText(m.content);
                                      setCopiedIdx(i);
                                      setTimeout(() => setCopiedIdx(-1), 1200);
                                    }}
                                  >
                                    {copiedIdx === i ? <IconCheckSimple /> : <IconCopy />}
                                  </button>
                                </>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  )
                )}
              </div>
            )}
          </div>
          <ArtifactDrawer artifact={activeArtifact} onClose={() => setActiveArtifact(null)} />
        </div>
      </AppShell>

      <ChatSettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        activeModelLabel={activeModelLabel}
        commissionedModels={commissionedModels}
        modelsLoaded={modelsLoaded}
        chatStatus={chatStatus}
        selectedModel={selectedModel}
        onSelectModel={setSelectedModel}
        maxTokens={maxTokens}
        onMaxTokensChange={setMaxTokens}
        temperature={temperature}
        onTemperatureChange={setTemperature}
      />

      <ChatAccountModal
        open={accountOpen}
        onClose={() => setAccountOpen(false)}
        user={user}
        mcpPrivacyMode={mcpPrivacyMode}
        pwCurrent={pwCurrent}
        onPwCurrentChange={setPwCurrent}
        pwNew1={pwNew1}
        onPwNew1Change={setPwNew1}
        pwNew2={pwNew2}
        onPwNew2Change={setPwNew2}
        pwMsg={pwMsg}
        onSubmitPassword={handleChangePassword}
        onUserUpdated={setUser}
      />

      <CreditsDialog
        open={packsOpen}
        onClose={() => setPacksOpen(false)}
        packs={packsData.packs || []}
        stripeMode={stripeMode}
        buyingPackId={buyingPack}
        manageBusy={manageSubBusy}
        subscription={wallet.subscription || null}
        message={packsMsg}
        onSelectPack={handleBuyPack}
        onManageSubscription={handleManageSubscription}
      />

      <HistoryDialog open={ledgerOpen} onClose={() => setLedgerOpen(false)} ledger={wallet.ledger || []} />
      <ApiKeysDialog open={apiKeysOpen} onClose={() => setApiKeysOpen(false)} />
      <ShareChatDialog
        open={shareOpen}
        conversation={activeConv}
        onClose={() => setShareOpen(false)}
        onShareChange={setConversationShare}
      />
      <SymonDotDialog
        open={dotOpen}
        onClose={() => setDotOpen(false)}
        onBalanceChange={(bal) => setWallet((prev) => ({ ...prev, balance_tokens: bal }))}
      />

      <ToolsPage
        open={pluginsOpen}
        onClose={() => setPluginsOpen(false)}
        authenticated={Boolean(user)}
        notice={customMcpNotice}
        mcpPrivacyMode={mcpPrivacyMode}
        onOpenDot={() => setDotOpen(true)}
        onOpenRavenCalc={openRavenCalcInline}
        onStartSuggest={() => startSuggestFlow("")}
        onQuickPrompt={(p) => sendMessage(p)}
      />
    </div>
  );
}

export const WELCOME_TAGLINE =
  "Just really fast local math — no pretend brains. Human minds don't run on matrix multiplication; ours proudly does.";

export const WELCOME_MESSAGE =
  "Hi, Symon here. Want to connect tools like Facebook, Kalshi, or local weather? Tell me which site or account you want synced and I'll walk you through it — and show you everything their API offers before we connect.";

/**
 * Shared live chat availability derivation used by LandingPage, SymonChatPage,
 * and AdministrationPage so every indicator reflects real server state.
 */
export function deriveChatUiState(
  chatStatus,
  {
    isAdmin = false,
    selectedModel = "",
    commissionedModels = [],
    modelsLoaded = false,
    streaming = false,
    unlimited = false,
    balanceNum = 0,
  } = {},
) {
  const custSwitchOff = chatStatus?.customer_chat_enabled === false;
  const backendReady = chatStatus?.backend_ready !== false;
  const activeModelEnabled = chatStatus?.active_model_enabled !== false;
  const activeModelServable = chatStatus?.active_model_servable !== false;
  const noModelsEnabled = modelsLoaded && commissionedModels.length === 0;
  const selectedDisabled = Boolean(
    selectedModel && modelsLoaded && !commissionedModels.some((m) => m.id === selectedModel),
  );
  const modelBlocked = selectedDisabled || (!selectedModel && (!activeModelEnabled || !activeModelServable)) || noModelsEnabled;

  if (modelBlocked) {
    return {
      composerDisabled: true,
      tone: "err",
      badgeText: "Model Disabled",
      subtitleSuffix: "Model disabled",
      publicShortLabel: "Model disabled",
      publicUnavailable: true,
      bannerDataAttr: "model-disabled",
      bannerTitle: "Chat model disabled.",
      bannerDetail: selectedDisabled
        ? "The selected model is disabled in Administration → Models. Select an enabled model or re-enable it."
        : "No enabled servable model is available in Administration → Models.",
      composerNote: "Model disabled · enforced server-side",
      placeholder: "Model disabled in Administration.",
      adminFixHref: "/administration/models/",
      adminFixLabel: "Models →",
    };
  }

  if (!backendReady) {
    return {
      composerDisabled: true,
      tone: "err",
      badgeText: "Unavailable",
      subtitleSuffix: "Temporarily unavailable",
      publicShortLabel: "Unavailable",
      publicUnavailable: true,
      bannerDataAttr: "backend-offline",
      bannerTitle: "Chat temporarily unavailable.",
      bannerDetail: "Please check back in a few minutes.",
      composerNote: "Symon 27B · Temporarily unavailable",
      placeholder: "Chat temporarily unavailable.",
      adminFixHref: "/portal/system/",
      adminFixLabel: "System →",
    };
  }

  if (custSwitchOff && !isAdmin) {
    return {
      composerDisabled: true,
      tone: "warn",
      badgeText: "Disabled",
      subtitleSuffix: "Disabled",
      publicShortLabel: "Chat disabled",
      publicUnavailable: true,
      bannerDataAttr: "1",
      bannerTitle: "Chat is disabled.",
      bannerDetail:
        chatStatus?.message ||
        "An administrator has paused new chat generations. Sign-in, history, and other features remain available.",
      composerNote: "Administrator paused new chat generations · server-enforced",
      placeholder: "Chat is temporarily unavailable.",
      adminFixHref: "/administration/settings/",
      adminFixLabel: "Settings →",
    };
  }

  if (custSwitchOff && isAdmin) {
    return {
      composerDisabled: false,
      tone: "warn",
      badgeText: streaming ? "Streaming..." : "Cust Chat Disabled",
      subtitleSuffix: "Customer Chat Disabled",
      publicShortLabel: "Chat disabled",
      publicUnavailable: true,
      bannerDataAttr: "admin-bypass",
      bannerTitle: "Customer Chat is DISABLED.",
      bannerDetail: "Customer generations are blocked server-side. Owner/admin probe messages remain enabled.",
      composerNote: "Customer Chat DISABLED · Admin bypass active",
      placeholder: "Admin probe (Customer Chat is disabled)…",
      adminFixHref: "/administration/settings/",
      adminFixLabel: "Settings →",
    };
  }

  if (!unlimited && balanceNum <= 0) {
    return {
      composerDisabled: false,
      tone: "warn",
      badgeText: streaming ? "Streaming..." : "0 tokens",
      subtitleSuffix: "",
      publicShortLabel: "Account required",
      publicUnavailable: false,
      bannerDataAttr: "",
      bannerTitle: null,
      bannerDetail: "",
      composerNote: "",
      placeholder: "Ask Symon anything…",
      adminFixHref: "",
      adminFixLabel: "",
    };
  }

  return {
    composerDisabled: false,
    tone: "ok",
    badgeText: streaming ? "Streaming..." : "Ready",
    subtitleSuffix: "",
    publicShortLabel: "Account required",
    publicUnavailable: false,
    bannerDataAttr: "",
    bannerTitle: null,
    bannerDetail: "",
    composerNote: "",
    placeholder: "Ask Symon anything…",
    adminFixHref: "",
    adminFixLabel: "",
  };
}

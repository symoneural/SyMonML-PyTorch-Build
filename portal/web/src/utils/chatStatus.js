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
      badgeText: "Offline",
      subtitleSuffix: "Inference offline",
      publicShortLabel: "Inference offline",
      publicUnavailable: true,
      bannerDataAttr: "backend-offline",
      bannerTitle: "Inference runtime offline.",
      bannerDetail: `The configured ${chatStatus?.active_backend || "local"} inference backend is currently offline.`,
      composerNote: "Inference runtime offline",
      placeholder: "Inference runtime is offline.",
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
      placeholder: "Message Symon…",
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
    placeholder: "Message Symon…",
    adminFixHref: "",
    adminFixLabel: "",
  };
}

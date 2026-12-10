import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import TrainingStudio from "../components/TrainingStudio.jsx";
import { Toolbar, TopBar } from "../components/TopBar.jsx";
import {
  IconCard,
  IconClock,
  IconCpu,
  IconDatabase,
  IconLayers,
  IconLogOut,
  IconRefresh,
  IconRoute,
  IconSearch,
  IconSliders,
  IconUsers,
} from "../components/Icons.jsx";
import {
  ADMIN_TABS,
  getVisibleGroups,
  handleLinkClick,
  isAdminOnlyPath,
  isAdminUser,
  navigateTo,
  sanitizeNextPath,
} from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

const TAB_TITLES = {
  settings: "Settings",
  training: "Monitoring",
  models: "Models",
  users: "Users",
  billing: "Billing & Tokens",
  routes: "Routes",
  sessions: "Sessions",
  minio: "MinIO Checkpoints",
};

const TAB_HREFS = {
  settings: "/administration/settings/",
  training: "/administration/training/",
  models: "/administration/models/",
  users: "/administration/users/",
  billing: "/administration/billing/",
  routes: "/administration/routes/",
  sessions: "/administration/sessions/",
  minio: "/administration/minio/",
};

const CATEGORY_LABELS = {
  all: "All",
  checkpoint: "Checkpoints",
  dataset_shard: "Datasets",
  hf_export: "HF Exports",
  gguf_export: "GGUF Exports",
  cache: "Cache",
};

function formatHumanBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KiB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MiB`;
  return `${(n / 1024 ** 3).toFixed(2)} GiB`;
}

function formatDateShort(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toISOString().slice(0, 16).replace("T", " ") + "Z";
  } catch {
    return iso;
  }
}

export default function AdministrationPage({ activeTab = "users", search = "" }) {
  const params = useMemo(() => new URLSearchParams(search || window.location.search), [search]);
  const nextPath = useMemo(() => sanitizeNextPath(params.get("next")), [params]);
  const setupToken = useMemo(() => (params.get("setup") || "").trim(), [params]);

  const [authReady, setAuthReady] = useState(false);
  const tabStripRef = useRef(null);
  const [sessionUser, setSessionUser] = useState(null);
  const [authMode, setAuthMode] = useState("signin");
  const [checkingAccess, setCheckingAccess] = useState(false);
  const [loginMsg, setLoginMsg] = useState({ text: "", kind: "" });
  const [setupMsg, setSetupMsg] = useState({ text: "", kind: "" });
  const [setupDone, setSetupDone] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [users, setUsers] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [tokens, setTokens] = useState([]);
  const [billing, setBilling] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [minioData, setMinioData] = useState({
    loaded: false,
    ok: false,
    bucket: "symon-model-training",
    count: 0,
    total_bytes: 0,
    total_gib: 0,
    tracks: [],
    items: [],
    error: "",
  });
  const [minioQuery, setMinioQuery] = useState("");
  const [minioCategory, setMinioCategory] = useState("all");

  const [statusMsg, setStatusMsg] = useState({ text: "", kind: "" });
  const [loading, setLoading] = useState(false);

  // Modals for quick actions
  const [addUserOpen, setAddUserOpen] = useState(false);
  const [grantTarget, setGrantTarget] = useState(null);
  const [inviteOut, setInviteOut] = useState("");

  // Site-wide settings (Customer Chat on/off switch + audit history).
  // The switch is server-authoritative: this UI only requests the change; the
  // server independently enforces admin role before writing or gating chat.
  const [settingsData, setSettingsData] = useState({
    loaded: false,
    settings: {},
    audit: [],
    customer_chat_status: { customer_chat_enabled: true, label: "Customer Chat", message: null },
  });
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [confirmSwitch, setConfirmSwitch] = useState(null); // { target: bool }

  // --- Training Monitoring (Read-Only) + Model Commissioning State ---
  const [training, setTraining] = useState({
    loaded: false,
    simplified: null,
    overview: null,
    metrics: null,
    preflight7h: null,
    preflight2day: null,
    error: "",
  });
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [adminActiveRunId, setAdminActiveRunId] = useState("");
  const [modelLineupFilter, setModelLineupFilter] = useState("all");
  const [adminRunLog, setAdminRunLog] = useState("");

  const [adminModels, setAdminModels] = useState({
    loaded: false,
    models: [],
    audit: [],
    error: "",
  });
  const [modelToggleBusy, setModelToggleBusy] = useState(false);
  const [confirmModelToggle, setConfirmModelToggle] = useState(null); // { model, targetEnabled }
  const [modelToggleNote, setModelToggleNote] = useState("");

  const tab = TAB_TITLES[activeTab] ? activeTab : "users";

  useEffect(() => {
    const activeEl = tabStripRef.current?.querySelector('[aria-selected="true"]');
    if (activeEl && typeof activeEl.scrollIntoView === "function") {
      activeEl.scrollIntoView({ inline: "nearest", block: "nearest" });
    }
  }, [tab, authReady]);

  const loadMinio = useCallback(async () => {
    try {
      const mRes = await reqJson("/api/admin/minio/checkpoints");
      setMinioData({
        loaded: true,
        ok: Boolean(mRes.ok),
        bucket: mRes.bucket || "symon-model-training",
        count: Number(mRes.count || 0),
        total_bytes: Number(mRes.total_bytes || 0),
        total_gib: Number(mRes.total_gib || 0),
        tracks: mRes.tracks || [],
        items: mRes.items || [],
        error: mRes.error || "",
      });
    } catch (err) {
      setMinioData((prev) => ({
        ...prev,
        loaded: true,
        ok: false,
        error: err.message || "Checkpoint storage is currently unavailable.",
      }));
    }
  }, []);

  const loadSettings = useCallback(async () => {
    try {
      const res = await reqJson("/api/admin/settings");
      setSettingsData({
        loaded: true,
        settings: res.settings || {},
        audit: res.audit || [],
        customer_chat_status: res.customer_chat_status || {
          customer_chat_enabled: true,
          label: "Customer Chat",
          message: null,
        },
      });
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
      setSettingsData((prev) => ({ ...prev, loaded: true }));
    }
  }, []);

  const applyCustomerChatSwitch = useCallback(
    async (target) => {
      setSettingsBusy(true);
      setStatusMsg({ text: "", kind: "" });
      try {
        const res = await reqJson("/api/admin/settings/customer_chat_enabled", {
          method: "PUT",
          body: JSON.stringify({
            enabled: Boolean(target),
            note: target ? "admin enabled customer chat" : "admin disabled customer chat",
          }),
        });
        await loadSettings();
        const verb = res?.change?.changed
          ? target
            ? "Customer Chat turned ON."
            : "Customer Chat turned OFF. New generations are now refused server-side."
          : target
          ? "Customer Chat was already ON — no change."
          : "Customer Chat was already OFF — no change.";
        setStatusMsg({ text: verb, kind: "ok" });
      } catch (err) {
        setStatusMsg({ text: err.message, kind: "err" });
      } finally {
        setSettingsBusy(false);
        setConfirmSwitch(null);
      }
    },
    [loadSettings]
  );

  const loadTraining = useCallback(async () => {
    setTrainingBusy(true);
    try {
      const [sRes, p7, p2, oRes, mRes] = await Promise.all([
        reqJson("/api/training/simplified"),
        reqJson("/api/training/preflight/sft_chat_7h"),
        reqJson("/api/training/preflight/pipeline_2day"),
        reqJson("/api/training/overview").catch(() => null),
        reqJson("/api/training/metrics").catch(() => null),
      ]);
      if (oRes?.jobs?.length) {
        const running = oRes.jobs.find((j) => j.status === "running" || j.status === "stopping");
        const target = running || oRes.jobs[0];
        if (target) setAdminActiveRunId((prev) => prev || target.run_id);
      }
      setTraining({
        loaded: true,
        simplified: sRes,
        overview: oRes,
        metrics: mRes,
        preflight7h: p7,
        preflight2day: p2,
        error: "",
      });
    } catch (err) {
      setTraining((prev) => ({ ...prev, loaded: true, error: err.message || String(err) }));
    } finally {
      setTrainingBusy(false);
    }
  }, []);

  const loadAdminModels = useCallback(async () => {
    try {
      const res = await reqJson("/api/admin/models");
      setAdminModels({
        loaded: true,
        models: res.models || [],
        audit: res.audit || [],
        error: "",
      });
    } catch (err) {
      setAdminModels((prev) => ({
        ...prev,
        loaded: true,
        error: err.message || String(err),
      }));
    }
  }, []);

  const applyModelToggle = useCallback(async () => {
    if (!confirmModelToggle?.model) return;
    const { model, targetEnabled } = confirmModelToggle;
    setModelToggleBusy(true);
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson(`/api/admin/models/${encodeURIComponent(model.id)}`, {
        method: "PUT",
        body: JSON.stringify({
          enabled: Boolean(targetEnabled),
          note: modelToggleNote.trim(),
        }),
      });
      setAdminModels({
        loaded: true,
        models: res.models || [],
        audit: res.audit || [],
        error: "",
      });
      setStatusMsg({
        text: `${model.name} is now ${targetEnabled ? "ENABLED (active)" : "DISABLED"}.`,
        kind: "ok",
      });
      await loadTraining();
    } catch (err) {
      setStatusMsg({ text: err.message || String(err), kind: "err" });
    } finally {
      setModelToggleBusy(false);
      setConfirmModelToggle(null);
      setModelToggleNote("");
    }
  }, [confirmModelToggle, loadTraining, modelToggleNote]);

  useEffect(() => {
    if (!authReady || !isAdminUser(sessionUser) || tab !== "training") return undefined;
    let alive = true;
    const tick = async () => {
      try {
        const reqs = [reqJson("/api/training/metrics")];
        if (adminActiveRunId) {
          reqs.push(reqJson(`/api/training/jobs/${encodeURIComponent(adminActiveRunId)}/logs?tail=160`));
        }
        const [mRes, lRes] = await Promise.all(reqs);
        if (!alive) return;
        setTraining((prev) => ({ ...prev, metrics: mRes }));
        if (lRes) setAdminRunLog(lRes.text || "");
      } catch {
        // transient poll error
      }
    };
    tick();
    const timer = setInterval(tick, 2500);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [adminActiveRunId, authReady, sessionUser, tab]);

  const loadAdminData = useCallback(async () => {
    setLoading(true);
    try {
      const [uRes, rRes, tRes, bRes, sRes] = await Promise.all([
        reqJson("/api/admin/users"),
        reqJson("/api/admin/routes"),
        reqJson("/api/admin/tokens"),
        reqJson("/api/admin/billing/summary"),
        reqJson("/api/admin/sessions"),
      ]);
      setUsers(uRes.users || []);
      setRoutes(rRes.routes || []);
      setTokens(tRes.tokens || []);
      setBilling(bRes);
      setSessions(sRes.sessions || []);
      await Promise.all([loadMinio(), loadSettings(), loadTraining(), loadAdminModels()]);
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    } finally {
      setLoading(false);
    }
  }, [loadAdminModels, loadMinio, loadSettings, loadTraining]);

  const tryRedirectToNext = useCallback(async (loggedInUser) => {
    if (!nextPath || !loggedInUser) return false;
    const isAdmin = isAdminUser(loggedInUser);
    // Avoid bouncing a non-admin into a server 403 loop
    if (!isAdmin && isAdminOnlyPath(nextPath)) {
      return false;
    }
    try {
      const routePath = nextPath.split("?")[0].split("#")[0];
      const checkRes = await fetch(`/api/auth/check?route=${encodeURIComponent(routePath)}`, {
        credentials: "same-origin",
      });
      if (!checkRes.ok && isAdminOnlyPath(routePath)) {
        return false;
      }
    } catch {
      if (!isAdmin) return false;
    }
    navigateTo(nextPath, { spa: true, replace: true });
    return true;
  }, [nextPath]);

  const boot = useCallback(async () => {
    try {
      const me = await reqJson("/api/auth/me");
      if (me.authenticated && me.user) {
        setSessionUser(me.user);
        if (isAdminUser(me.user)) {
          if (nextPath) {
            const redirected = await tryRedirectToNext(me.user);
            if (redirected) return;
          }
          await loadAdminData();
        }
      } else {
        setSessionUser(null);
      }
    } catch {
      setSessionUser(null);
    } finally {
      setAuthReady(true);
    }
  }, [loadAdminData, nextPath, tryRedirectToNext]);

  useEffect(() => {
    boot();
  }, [boot]);

  useEffect(() => {
    if (!authReady || !sessionUser || isAdminUser(sessionUser)) return undefined;
    const timer = setInterval(() => {
      boot();
    }, 15000);
    return () => clearInterval(timer);
  }, [authReady, boot, sessionUser]);

  async function handleLogin(e) {
    e.preventDefault();
    setLoginMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || "").trim();
    const password = String(fd.get("password") || "");
    try {
      const loginRes = await reqJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      const loggedIn = loginRes.user || null;
      if (loggedIn && nextPath) {
        const redirected = await tryRedirectToNext(loggedIn);
        if (redirected) return;
      }
      await boot();
    } catch (err) {
      setLoginMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    setLoginMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || "").trim();
    const password = String(fd.get("password") || "");
    const password2 = String(fd.get("password2") || "");
    if (password !== password2) {
      setLoginMsg({ text: "Passwords do not match.", kind: "err" });
      return;
    }
    try {
      await reqJson("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      await boot();
    } catch (err) {
      setLoginMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleRefreshAccess() {
    setCheckingAccess(true);
    try {
      await boot();
    } finally {
      setCheckingAccess(false);
    }
  }

  async function handleSetupPassword(e) {
    e.preventDefault();
    setSetupMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const pw1 = String(fd.get("password") || "");
    const pw2 = String(fd.get("password2") || "");
    if (pw1 !== pw2) {
      setSetupMsg({ text: "Passwords do not match.", kind: "err" });
      return;
    }
    try {
      const res = await reqJson("/api/auth/setup-password", {
        method: "POST",
        body: JSON.stringify({ token: setupToken, new_password: pw1 }),
      });
      setSetupDone(true);
      setSetupMsg({
        text: `Password saved for ${res.email || "your account"}. Sign in below.`,
        kind: "ok",
      });
      navigateTo("/administration/", { spa: true, replace: true });
    } catch (err) {
      setSetupMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setSessionUser(null);
    setDrawerOpen(false);
  }

  async function handleCreateUser(e) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || "").trim();
    const role = String(fd.get("role") || "member");
    const password = String(fd.get("password") || "") || null;
    try {
      await reqJson("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({ email, role, password }),
      });
      setAddUserOpen(false);
      setStatusMsg({ text: `Created ${email} (${role}).`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleToggleActive(u) {
    try {
      await reqJson(`/api/admin/users/${u.id}`, {
        method: "PATCH",
        body: JSON.stringify({ active: !u.active }),
      });
      setStatusMsg({ text: `${u.email} ${u.active ? "disabled" : "enabled"}.`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleToggleRole(u) {
    const nextRole = u.role === "admin" ? "customer" : "admin";
    try {
      await reqJson(`/api/admin/users/${u.id}`, {
        method: "PATCH",
        body: JSON.stringify({ role: nextRole }),
      });
      setStatusMsg({ text: `${u.email} role updated to ${nextRole}.`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleInvite(u) {
    try {
      const res = await reqJson(`/api/admin/users/${u.id}/invite`, { method: "POST" });
      const url = `${window.location.origin}${res.invite.setup_path}`;
      setInviteOut(url);
      navigator.clipboard?.writeText(url).catch(() => {});
      setStatusMsg({ text: `Setup invite created for ${u.email} (copied).`, kind: "ok" });
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleGrantTokens(e) {
    e.preventDefault();
    if (!grantTarget) return;
    const fd = new FormData(e.currentTarget);
    const amount = Number(fd.get("tokens") || 0);
    const note = String(fd.get("note") || "Admin grant").trim();
    try {
      await reqJson("/api/admin/billing/grant", {
        method: "POST",
        body: JSON.stringify({ user_id: grantTarget.id, tokens: amount, note }),
      });
      setStatusMsg({
        text: `Granted ${amount.toLocaleString()} tokens to ${grantTarget.email}.`,
        kind: "ok",
      });
      setGrantTarget(null);
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleToggleRoutePublic(r) {
    try {
      await reqJson(`/api/admin/routes/${r.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_public: !r.is_public }),
      });
      setStatusMsg({ text: `${r.slug} is now ${r.is_public ? "protected" : "public"}.`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleRevokeSession(id) {
    try {
      await reqJson(`/api/admin/sessions/${id}`, { method: "DELETE" });
      setStatusMsg({ text: `Session #${id} revoked.`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleRevokeToken(id) {
    try {
      await reqJson(`/api/admin/tokens/${id}`, { method: "DELETE" });
      setStatusMsg({ text: `Bearer token #${id} revoked.`, kind: "ok" });
      await loadAdminData();
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    }
  }

  const filteredMinioItems = useMemo(() => {
    const q = minioQuery.trim().toLowerCase();
    return (minioData.items || []).filter((it) => {
      if (minioCategory !== "all" && it.category !== minioCategory) return false;
      if (!q) return true;
      return (
        it.key.toLowerCase().includes(q) ||
        it.track.toLowerCase().includes(q) ||
        it.filename.toLowerCase().includes(q)
      );
    });
  }, [minioCategory, minioData.items, minioQuery]);

  const groupedMinio = useMemo(() => {
    const map = new Map();
    for (const item of filteredMinioItems) {
      const list = map.get(item.track) || [];
      list.push(item);
      map.set(item.track, list);
    }
    return Array.from(map.entries());
  }, [filteredMinioItems]);

  if (!authReady) {
    return <div className="chat-viewport" />;
  }

  // One-time invite password setup flow (?setup=<token>)
  if (setupToken && !setupDone) {
    return (
      <div className="chat-viewport">
        <div className="auth-screen">
          <TopBar
            className="topbar-fluid"
            left={
              <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                <span className="brand-mark">S</span>
                <span>Account Setup</span>
              </a>
            }
            right={
              <a className="btn btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                Overview
              </a>
            }
          />
          <div className="auth-center">
            <div className="auth-sheet">
              <h1>Set Your Password</h1>
              <p className="auth-sub">Complete your one-time SyMoNeuRaL account invite.</p>
              <form onSubmit={handleSetupPassword}>
                <label className="field">
                  <span>New Password (min 8 characters)</span>
                  <input name="password" type="password" minLength={8} autoComplete="new-password" required />
                </label>
                <label className="field">
                  <span>Confirm Password</span>
                  <input name="password2" type="password" minLength={8} autoComplete="new-password" required />
                </label>
                <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
                  Save Password
                </button>
              </form>
              {setupMsg.text && <div className={`notice ${setupMsg.kind}`}>{setupMsg.text}</div>}
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Signed-in non-admin (customer/member) -> SyMoNeuRaL Access Holding Lounge
  if (sessionUser && !isAdminUser(sessionUser)) {
    const { customAccess } = getVisibleGroups(sessionUser);
    return (
      <AppShell
        title="Pending Admin Approval"
        subtitle={`${sessionUser.email} · ${sessionUser.role}`}
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        sidebarHeader={
          <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={<SiteDrawerNav user={sessionUser} activeId="" onNavigate={() => setDrawerOpen(false)} />}
        sidebarFooter={
          <>
            <div className="wallet-email">{sessionUser.email}</div>
            <button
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
        }
        topRight={
          <button type="button" className="btn btn-sm" onClick={handleLogout}>
            Sign Out
          </button>
        }
      >
        <div className="screen-pane">
          <div className="hold-lounge">
            <div className="compact-card" data-access-state="forbidden" role="alert">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
                <div className="hold-status-pill">
                  <span className="hold-pulse-dot" aria-hidden="true" />
                  <span>Holding Lounge · Awaiting Owner Approval</span>
                </div>
                <span className="badge mono">{sessionUser.email}</span>
              </div>

              <h1 style={{ fontSize: 23, margin: "4px 0 8px", letterSpacing: "-0.02em" }}>
                Your SyMoNeuRaL account is queued for admin access
              </h1>
              <p style={{ color: "var(--fg-secondary)", marginBottom: 16, lineHeight: 1.5 }}>
                You are signed in as <span className="mono">{sessionUser.email}</span> (current role:{" "}
                <strong>{sessionUser.role}</strong>). As soon as the workspace owner grants administrator privileges,
                this page automatically unlocks the Administration, Training Monitor, MinIO, and Portal controls.
              </p>

              <div className="hold-steps" style={{ marginBottom: 16 }}>
                <div className="hold-step">
                  <div>
                    <div className="hold-step-title">01 · Account Verified</div>
                    <div className="hold-step-sub">Credentials active for {sessionUser.email}</div>
                  </div>
                  <span className="badge up">Ready</span>
                </div>
                <div className="hold-step">
                  <div>
                    <div className="hold-step-title">02 · Owner Approval</div>
                    <div className="hold-step-sub">Owner promotes your role via Administration → Users → Make Admin</div>
                  </div>
                  <span className="badge">Pending</span>
                </div>
                <div className="hold-step">
                  <div>
                    <div className="hold-step-title">03 · Console Auto-Unlock</div>
                    <div className="hold-step-sub">Session status checks automatically every 15 seconds</div>
                  </div>
                  <span className="badge mono">Auto</span>
                </div>
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleRefreshAccess}
                  disabled={checkingAccess}
                >
                  {checkingAccess ? "Checking…" : "Check Approval Status"}
                </button>
                <a
                  className="btn btn-sm"
                  href="/symonchat/"
                  onClick={(e) => handleLinkClick(e, "/symonchat/", true)}
                >
                  Open SymonChat
                </a>
                <a className="btn btn-sm" href="/architecture/" onClick={(e) => handleLinkClick(e, "/architecture/", true)}>
                  Architecture
                </a>
                <a className="btn btn-sm" href="/gallery/" onClick={(e) => handleLinkClick(e, "/gallery/", true)}>
                  Gallery
                </a>
                <a className="btn btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                  Overview
                </a>
                {customAccess.map((item) => (
                  <a key={item.id} className="btn btn-sm" href={item.href}>
                    {item.label}
                  </a>
                ))}
                <button type="button" className="btn btn-sm" onClick={handleLogout}>
                  Switch Account
                </button>
              </div>
            </div>
          </div>
        </div>
      </AppShell>
    );
  }

  // Unauthenticated -> Sign In or Create Account screen (honors ?next= after approval)
  if (!sessionUser) {
    return (
      <div className="chat-viewport">
        <div className="auth-screen">
          <TopBar
            className="topbar-fluid"
            left={
              <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                <span className="brand-mark">S</span>
                <span>Administration</span>
              </a>
            }
            right={
              <a className="btn btn-sm" href="/symonchat/" onClick={(e) => handleLinkClick(e, "/symonchat/", true)}>
                ← SymonChat
              </a>
            }
          />
          <div className="auth-center">
            <div className="auth-sheet">
              <h1>{authMode === "signup" ? "Create Team Account" : "Administrator Sign In"}</h1>
              <p className="auth-sub">
                {authMode === "signup"
                  ? "Create your SyMoNeuRaL account to join the owner approval queue for administration access."
                  : nextPath
                    ? `Sign in to continue to ${nextPath}.`
                    : "Owner and admin access for users, billing, training, routes, and MinIO checkpoints."}
              </p>

              <div className="segmented" role="tablist" aria-label="Administration authentication mode" style={{ marginBottom: 14 }}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={authMode === "signin"}
                  className={`seg-btn ${authMode === "signin" ? "active" : ""}`}
                  onClick={() => {
                    setAuthMode("signin");
                    setLoginMsg({ text: "", kind: "" });
                  }}
                >
                  Sign In
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={authMode === "signup"}
                  className={`seg-btn ${authMode === "signup" ? "active" : ""}`}
                  onClick={() => {
                    setAuthMode("signup");
                    setLoginMsg({ text: "", kind: "" });
                  }}
                >
                  Create Account
                </button>
              </div>

              {setupMsg.text && <div className={`notice ${setupMsg.kind}`} style={{ marginBottom: 12 }}>{setupMsg.text}</div>}
              {authMode === "signin" ? (
                <form onSubmit={handleLogin}>
                  <label className="field">
                    <span>Email</span>
                    <input
                      name="email"
                      type="email"
                      autoComplete="username"
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      placeholder="gmcdonald@symoneural.com"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Password</span>
                    <input name="password" type="password" autoComplete="current-password" required />
                  </label>
                  <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
                    Sign In
                  </button>
                </form>
              ) : (
                <form onSubmit={handleRegister}>
                  <label className="field">
                    <span>Work Email</span>
                    <input
                      name="email"
                      type="email"
                      autoComplete="email"
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      placeholder="ben@symoneural.com"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Password (min 8 characters)</span>
                    <input name="password" type="password" minLength={8} autoComplete="new-password" required />
                  </label>
                  <label className="field">
                    <span>Confirm Password</span>
                    <input name="password2" type="password" minLength={8} autoComplete="new-password" required />
                  </label>
                  <button className="btn btn-primary" type="submit" style={{ width: "100%", minHeight: 44 }}>
                    Create Account &amp; Request Access
                  </button>
                </form>
              )}
              {loginMsg.text && <div className={`notice ${loginMsg.kind}`}>{loginMsg.text}</div>}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const user = sessionUser;

  const selectTab = (nextTab) => {
    const href = TAB_HREFS[nextTab] || "/administration/";
    setDrawerOpen(false);
    navigateTo(href, { spa: true });
  };

  const tabIconMap = {
    users: <IconUsers />,
    card: <IconCard />,
    route: <IconRoute />,
    clock: <IconClock />,
    database: <IconDatabase />,
    sliders: <IconSliders />,
    cpu: <IconCpu />,
    layers: <IconLayers />,
  };

  const bottomTabs = ADMIN_TABS.map((t) => ({
    id: t.id,
    label: t.label,
    href: t.href,
    icon: tabIconMap[t.icon],
    spa: true,
  }));

  const manageSlot = (
    <div className="drawer-section" data-nav-group="manage">
      <div className="drawer-section-label">Manage</div>
      <a
        href="/administration/settings/"
        className={`drawer-item ${tab === "settings" ? "active" : ""}`}
        aria-current={tab === "settings" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/settings/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconSliders /></span>
        <span>Settings</span>
      </a>
      <a
        href="/administration/training/"
        className={`drawer-item ${tab === "training" ? "active" : ""}`}
        aria-current={tab === "training" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/training/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconCpu /></span>
        <span>Monitoring</span>
      </a>
      <a
        href="/administration/models/"
        className={`drawer-item ${tab === "models" ? "active" : ""}`}
        aria-current={tab === "models" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/models/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconLayers /></span>
        <span>Models ({adminModels.models.length || 20})</span>
      </a>
      <a
        href="/administration/users/"
        className={`drawer-item ${tab === "users" ? "active" : ""}`}
        aria-current={tab === "users" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/users/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconUsers /></span>
        <span>Users ({users.length})</span>
      </a>
      <a
        href="/administration/billing/"
        className={`drawer-item ${tab === "billing" ? "active" : ""}`}
        aria-current={tab === "billing" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/billing/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconCard /></span>
        <span>Billing &amp; Tokens</span>
      </a>
      <a
        href="/administration/routes/"
        className={`drawer-item ${tab === "routes" ? "active" : ""}`}
        aria-current={tab === "routes" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/routes/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconRoute /></span>
        <span>Routes ({routes.length})</span>
      </a>
      <a
        href="/administration/sessions/"
        className={`drawer-item ${tab === "sessions" ? "active" : ""}`}
        aria-current={tab === "sessions" ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, "/administration/sessions/", true, () => setDrawerOpen(false))}
      >
        <span className="drawer-item-icon"><IconClock /></span>
        <span>Sessions ({sessions.length})</span>
      </a>
    </div>
  );

  const sidebarBody = (
    <SiteDrawerNav
      user={user}
      activeId={tab === "minio" ? "minio" : "administration"}
      onNavigate={() => setDrawerOpen(false)}
      topSlot={manageSlot}
    />
  );

  const adminTabBar = (
    <Toolbar className="toolbar-fluid">
      <div ref={tabStripRef} className="bar-scroll-strip" role="tablist" aria-label="Administration sections">
        {ADMIN_TABS.map((t) => {
          const active = tab === t.id;
          return (
            <a
              key={t.id}
              href={t.href}
              role="tab"
              aria-selected={active}
              data-admin-tab={t.id}
              className={`btn btn-sm ${active ? "btn-primary" : ""}`}
              style={{ minHeight: 36 }}
              onClick={(e) => handleLinkClick(e, t.href, true)}
            >
              {t.label}
            </a>
          );
        })}
      </div>
    </Toolbar>
  );

  return (
    <>
      <AppShell
        title={TAB_TITLES[tab] || "Administration"}
        subtitle={`${user.email} · ${user.role}`}
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        subBar={adminTabBar}
        sidebarHeader={
          <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={sidebarBody}
        sidebarFooter={
          <>
            <div className="wallet-email">{user.email}</div>
            <button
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
        }
        topRight={
          <>
            {tab === "users" && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setAddUserOpen(true)}>
                + User
              </button>
            )}
            <button
              type="button"
              className="bar-icon-btn"
              title="Refresh"
              aria-label="Refresh"
              disabled={loading}
              onClick={tab === "minio" ? loadMinio : loadAdminData}
            >
              <IconRefresh />
            </button>
          </>
        }
        bottomBar={<BottomTabBar tabs={bottomTabs} activeId={tab} onSelect={selectTab} />}
      >
        <div className="screen-pane screen-pane-top">
          {statusMsg.text && (
            <div className={`notice ${statusMsg.kind}`} style={{ marginTop: 0, marginBottom: 12 }}>
              {statusMsg.text}
            </div>
          )}
          {inviteOut && (
            <div className="notice ok" style={{ marginTop: 0, marginBottom: 12, wordBreak: "break-all" }}>
              Invite URL: <span className="mono">{inviteOut}</span>
            </div>
          )}

          {tab === "settings" && (
            <section id="admin-settings" aria-label="Site-wide settings">
              <div className="compact-card" style={{ marginBottom: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                  <div style={{ flex: "1 1 320px" }}>
                    <div className="kicker">Site-wide Setting · Server-enforced</div>
                    <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Customer Chat</h2>
                    <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
                      When OFF, the server rejects every new customer-facing chat generation
                      before inference, tool dispatch, or token debit — including requests
                      from stale browser tabs. An already accepted stream finishes normally.
                      Sign-in, chat history, administration, and training are unaffected.
                      Owners and admins still bypass this switch so the team can probe quality.
                    </p>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
                    <div
                      id="customer-chat-switch-status"
                      className={`badge ${settingsData.customer_chat_status?.customer_chat_enabled ? "up" : ""}`}
                      data-chat-enabled={settingsData.customer_chat_status?.customer_chat_enabled ? "1" : "0"}
                      style={{ fontSize: 13 }}
                    >
                      {settingsData.loaded
                        ? settingsData.customer_chat_status?.customer_chat_enabled
                          ? "ON · customers can chat"
                          : "OFF · new chats refused"
                        : "loading…"}
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <button
                        id="btn-customer-chat-on"
                        type="button"
                        className={`btn btn-sm ${settingsData.customer_chat_status?.customer_chat_enabled ? "btn-primary" : ""}`}
                        disabled={settingsBusy || !settingsData.loaded}
                        onClick={() => setConfirmSwitch({ target: true })}
                      >
                        Turn ON
                      </button>
                      <button
                        id="btn-customer-chat-off"
                        type="button"
                        className={`btn btn-sm ${!settingsData.customer_chat_status?.customer_chat_enabled ? "btn-primary" : ""}`}
                        disabled={settingsBusy || !settingsData.loaded}
                        onClick={() => setConfirmSwitch({ target: false })}
                      >
                        Turn OFF
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              <div className="compact-card">
                <div className="kicker">Recent setting changes</div>
                <div className="admin-list" style={{ gap: 6, marginTop: 8 }}>
                  {settingsData.loaded && settingsData.audit.length === 0 && (
                    <div className="notice" style={{ marginTop: 0 }}>
                      No setting changes recorded yet.
                    </div>
                  )}
                  {settingsData.audit.map((row) => (
                    <div className="admin-row" key={row.id} style={{ padding: "9px 11px" }}>
                      <div className="admin-row-main">
                        <div className="admin-row-title mono" style={{ fontSize: 13 }}>
                          {row.key} · {row.old_value || "(unset)"} → {row.new_value}
                        </div>
                        <div className="admin-row-meta">
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                            {row.changed_utc}
                          </span>
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                            by {row.changed_by_email || `user#${row.changed_by_user_id || "?"}`}
                          </span>
                          {row.note && <span className="badge">{row.note}</span>}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          )}

          {tab === "models" && (
            <section id="admin-models" aria-label="Model Commissioning Activation" data-admin-models="1">
              <div className="compact-card" style={{ marginBottom: 12 }}>
                <div className="ts-card-head">
                  <div>
                    <div className="kicker">Commissioning Control · Persistent Activation</div>
                    <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Model Enable / Disable Registry</h2>
                    <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
                      Activate each Symon model here once you finish setting up, training, and verifying it using{" "}
                      <span className="mono">docs/&lt;model&gt;.md</span> and <span className="mono">scripts/&lt;model&gt;/</span>.
                      Every change is saved server-side with an audit trail.
                    </p>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={loadAdminModels} disabled={modelToggleBusy}>
                    Refresh
                  </button>
                </div>
              </div>

              {adminModels.error && <div className="notice err" style={{ marginBottom: 12 }}>{adminModels.error}</div>}
              {!adminModels.loaded && <div className="compact-card">Loading models…</div>}

              {adminModels.loaded && (
                <>
                  <div className="filter-strip" style={{ marginBottom: 12 }} role="group" aria-label="Filter models by lineup">
                    {[
                      { id: "all", label: `All (${adminModels.models.length})` },
                      { id: "llm", label: `LLM (${adminModels.models.filter((x) => (x.lineup || "llm") === "llm").length})` },
                      { id: "imager", label: `Imager (${adminModels.models.filter((x) => x.lineup === "imager").length})` },
                      { id: "vision", label: `Vision (${adminModels.models.filter((x) => x.lineup === "vision").length})` },
                      { id: "enabled", label: `Enabled (${adminModels.models.filter((x) => x.enabled).length})` },
                    ].map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        className={`btn btn-sm ${modelLineupFilter === f.id ? "btn-primary" : ""}`}
                        onClick={() => setModelLineupFilter(f.id)}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                  <div className="admin-list" style={{ marginBottom: 16 }}>
                    {adminModels.models
                      .filter((m) =>
                        modelLineupFilter === "all"
                          ? true
                          : modelLineupFilter === "enabled"
                          ? Boolean(m.enabled)
                          : (m.lineup || "llm") === modelLineupFilter,
                      )
                      .map((m) => (
                    <div className="admin-row" key={m.id} data-admin-model-id={m.id} data-model-enabled={m.enabled ? "1" : "0"}>
                      <div className="admin-row-main">
                        <div className="admin-row-title">
                          {m.name}{" "}
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                            ({m.id})
                          </span>
                        </div>
                        <div className="admin-row-meta">
                          <span className={`badge ${m.enabled ? "up" : ""}`}>
                            {m.enabled ? "ENABLED · ACTIVE" : "DISABLED"}
                          </span>
                          {m.is_training && <span className="badge up">TRAINING LIVE</span>}
                          <span className="badge">engine: {m.engine}</span>
                          {m.io_signature && <span className="badge">{m.io_signature}</span>}
                          {m.build_wave && <span className="badge">{m.build_wave}</span>}
                          {m.checkpoint_count > 0 && <span className="badge">{m.checkpoint_count} ckpts</span>}
                          {m.export_count > 0 && <span className="badge up">{m.export_count} safetensors</span>}
                        </div>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", marginTop: 4 }}>
                          Guide: {m.doc_path} · Scripts: {m.scripts_dir}/ ({(m.scripts || []).length})
                        </div>
                      </div>
                      <div className="admin-row-actions">
                        <a
                          href={`/portal/models/${m.id}/`}
                          className="btn btn-sm"
                          onClick={(e) => handleLinkClick(e, `/portal/models/${m.id}/`, true)}
                        >
                          Monitor →
                        </a>
                        <button
                          type="button"
                          className={`btn btn-sm ${m.enabled ? "" : "btn-primary"}`}
                          disabled={modelToggleBusy || m.enabled}
                          onClick={() => setConfirmModelToggle({ model: m, targetEnabled: true })}
                          data-model-action="enable"
                        >
                          Enable
                        </button>
                        <button
                          type="button"
                          className={`btn btn-sm ${!m.enabled ? "" : "btn-danger"}`}
                          disabled={modelToggleBusy || !m.enabled}
                          onClick={() => setConfirmModelToggle({ model: m, targetEnabled: false })}
                          data-model-action="disable"
                        >
                          Disable
                        </button>
                      </div>
                    </div>
                      ))}
                  </div>
                </>
              )}

              <div className="compact-card">
                <div className="kicker">Model Activation Audit History</div>
                <div className="admin-list" style={{ gap: 6, marginTop: 8 }}>
                  {adminModels.audit.length === 0 ? (
                    <div className="notice" style={{ marginTop: 0 }}>No activation changes logged yet.</div>
                  ) : (
                    adminModels.audit.map((row) => (
                      <div className="admin-row" key={row.id} style={{ padding: "8px 10px" }}>
                        <div className="admin-row-main">
                          <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>
                            {row.model_id}: {row.old_enabled === null ? "(unset)" : row.old_enabled ? "enabled" : "disabled"} → {row.new_enabled ? "enabled" : "disabled"}
                          </div>
                          <div className="admin-row-meta">
                            <span className="mono" style={{ fontSize: 11, color: "var(--fg-secondary)" }}>{row.changed_utc}</span>
                            <span className="mono" style={{ fontSize: 11, color: "var(--fg-secondary)" }}>by {row.changed_by_email || "admin"}</span>
                            {row.note && <span className="badge">{row.note}</span>}
                          </div>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </section>
          )}

          {tab === "training" && (
            <section id="admin-training" aria-label="Administration Training Monitor" data-admin-training="1">
              <div className="compact-card" style={{ marginBottom: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                  <div style={{ flex: "1 1 320px" }}>
                    <div className="kicker">Read-Only Monitoring · Preflight &amp; Hardware Specs</div>
                    <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Training Monitor</h2>
                    <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
                      Training launches are CLI-only via <span className="mono">scripts/&lt;model&gt;/</span> and{" "}
                      <span className="mono">docs/&lt;model&gt;.md</span>. This view monitors preflight verification,
                      active terminal/OS runs, GPU thermals/VRAM/clocks, and per-model diagnostics.
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <a
                      href="/administration/models/"
                      className="btn btn-sm"
                      onClick={(e) => handleLinkClick(e, "/administration/models/", true)}
                    >
                      Model Activation →
                    </a>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={loadTraining}
                      disabled={trainingBusy}
                      data-training-action="refresh"
                    >
                      Refresh
                    </button>
                  </div>
                </div>
              </div>

              {training.error && (
                <div className="notice err" style={{ marginBottom: 12 }} role="alert">
                  {training.error}
                </div>
              )}

              {!training.loaded && (
                <div className="compact-card">Loading live telemetry…</div>
              )}

              {training.loaded && training.overview && (
                <TrainingStudio
                  overview={training.overview}
                  metrics={training.metrics}
                  simplified={training.simplified}
                  jobs={training.overview?.jobs || []}
                  activeRunId={adminActiveRunId}
                  onSelectRunId={setAdminActiveRunId}
                  runLog={adminRunLog}
                  showSimplified={false}
                />
              )}

              {training.loaded && training.preflight7h && (
                <div style={{ marginTop: 16 }}>
                  {(() => {
                    const pf = training.preflight7h;
                    const ready = Boolean(pf.ready);
                    return (
                      <div
                        id="admin-training-preflight"
                        className={`compact-card`}
                        data-preflight-ready={ready ? "1" : "0"}
                        data-preflight-status={pf.status || (ready ? "ready" : "blocked")}
                        style={{ marginBottom: 12 }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                          <div>
                            <div className="kicker">Launch-time Preflight</div>
                            <h3 style={{ margin: "4px 0 0", fontSize: 16 }}>
                              {ready ? "Ready to launch" : "Blocked — launch disabled"}
                            </h3>
                          </div>
                          <span
                            className={`badge ${ready ? "up" : "err"}`}
                            data-preflight-badge={ready ? "ready" : "blocked"}
                          >
                            {ready ? "READY" : "BLOCKED"}
                          </span>
                        </div>
                        {!ready && (
                          <div
                            style={{ marginTop: 10, fontSize: 13.5, lineHeight: 1.45 }}
                            data-preflight-reasons="1"
                          >
                            <p style={{ margin: "0 0 6px", color: "var(--fg-secondary)" }}>
                              <strong>{(pf.reasons || []).length} blocker{(pf.reasons || []).length === 1 ? "" : "s"}:</strong>
                            </p>
                            <ul style={{ margin: "0 0 0 18px", padding: 0 }}>
                              {(pf.reasons || []).map((r, i) => (
                                <li key={i} style={{ marginBottom: 4 }}>{r}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        <details style={{ marginTop: 10 }} data-preflight-checks="1">
                          <summary style={{ cursor: "pointer", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                            All checks ({(pf.checks || []).length})
                          </summary>
                          <div className="admin-list" style={{ gap: 4, marginTop: 8 }}>
                            {(pf.checks || []).map((c, i) => (
                              <div
                                key={i}
                                className="admin-row"
                                style={{ padding: "7px 10px" }}
                                data-check-id={c.id}
                                data-check-status={c.status}
                              >
                                <div className="admin-row-main">
                                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                                    <span className={`badge ${c.status === "pass" ? "up" : "err"}`}>
                                      {c.status === "pass" ? "PASS" : "FAIL"}
                                    </span>
                                    <span className="mono" style={{ fontSize: 12 }}>{c.id}</span>
                                  </div>
                                  <div style={{ fontSize: 12.5, color: "var(--fg-secondary)", marginTop: 2 }}>
                                    {c.detail}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </details>
                      </div>
                    );
                  })()}

                  {training.preflight7h.planned && (
                    <div className="compact-card" style={{ marginBottom: 12 }} data-training-planned="1">
                      <div className="kicker">Exact run config (CLI Reference)</div>
                      <div className="admin-list" style={{ gap: 4, marginTop: 8 }}>
                        <div className="admin-row" style={{ padding: "7px 10px" }}>
                          <div className="admin-row-main">
                            <div className="admin-row-title">Base checkpoint (SHA-256 verified)</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                              {training.preflight7h.planned.base_checkpoint || training.preflight7h.planned.init_from}
                            </div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                              sha256 = {training.preflight7h.details?.base_checkpoint_sha256 || training.preflight7h.planned.base_checkpoint_sha256 || "(unknown)"}
                            </div>
                          </div>
                        </div>
                        <div className="admin-row" style={{ padding: "7px 10px" }}>
                          <div className="admin-row-main">
                            <div className="admin-row-title">Run budget · batch</div>
                            <div style={{ fontSize: 12.5, color: "var(--fg-secondary)" }}>
                              <strong>{training.preflight7h.planned.time_budget_hours ?? training.preflight7h.planned.run_budget_hours}-hour wall-clock budget</strong>
                              {" "}(worst-case ≤ {(training.preflight7h.planned.max_steps_cap ?? training.preflight7h.planned.max_steps_hard_cap)?.toLocaleString?.() || "?"} steps)
                              {" · "}micro={training.preflight7h.planned.micro_batch ?? 4} × accum={training.preflight7h.planned.grad_accum ?? 8} = {training.preflight7h.planned.effective_batch_items_per_step} items/step
                            </div>
                            <div style={{ fontSize: 12, color: "var(--fg-tertiary)", marginTop: 4 }}>
                              {training.preflight7h.planned.stop_policy}
                            </div>
                          </div>
                        </div>
                        <div className="admin-row" style={{ padding: "7px 10px" }}>
                          <div className="admin-row-main">
                            <div className="admin-row-title">Frozen train/val split</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                              {training.preflight7h.planned.frozen_split}
                            </div>
                            {training.preflight7h.details?.frozen_split_rows && (
                              <div style={{ fontSize: 12, color: "var(--fg-tertiary)" }}>
                                {training.preflight7h.details.frozen_split_rows.train} train / {training.preflight7h.details.frozen_split_rows.val} val rows (unique dialogues: {training.preflight7h.details.unique_dialogues_available?.toLocaleString?.() || "?"})
                              </div>
                            )}
                          </div>
                        </div>
                        <div className="admin-row" style={{ padding: "7px 10px" }}>
                          <div className="admin-row-main">
                            <div className="admin-row-title">Source MANIFEST</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                              {training.preflight7h.planned.manifest_path || training.preflight7h.planned.shards_manifest}
                            </div>
                            {training.preflight7h.planned.manifest_sha256 && (
                              <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                                sha256 {String(training.preflight7h.planned.manifest_sha256).slice(0, 16)}...
                              </div>
                            )}
                          </div>
                        </div>
                        <div className="admin-row" style={{ padding: "7px 10px" }}>
                          <div className="admin-row-main">
                            <div className="admin-row-title">Log &amp; Checkpoint destinations</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                              {training.preflight7h.planned.log_destination} · {training.preflight7h.planned.checkpoint_destination}
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {training.loaded && training.preflight2day && (
                <>
                  <div className="compact-card" style={{ marginTop: 16, marginBottom: 12 }}>
                    <div className="kicker">Training · Long GPU Pipelines</div>
                    <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>2-Day Full Pipeline</h2>
                    <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
                      The pre-existing 4-stage pipeline (FineWeb cooldown → extended pretraining → Chat SFT → export).
                      The <span className="mono">POST /api/training/jobs</span> handler now re-runs
                      {" "}<span className="mono">preflight_pipeline_2day</span> at Start, so the generic Run button
                      in Portal → Advanced → Runbook is server-gated by the same checks shown here.
                    </p>
                  </div>

                  {(() => {
                    const pf = training.preflight2day;
                    const ready = Boolean(pf.ready);
                    return (
                      <div
                        id="admin-training-2day-preflight"
                        className="compact-card"
                        data-preflight-ready={ready ? "1" : "0"}
                        data-preflight-status={pf.status || (ready ? "ready" : "blocked")}
                        data-training-kind="2day"
                        style={{ marginBottom: 12 }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                          <div>
                            <div className="kicker">Launch-time Preflight (pipeline_2day_pro)</div>
                            <h3 style={{ margin: "4px 0 0", fontSize: 16 }}>
                              {ready ? "Ready to launch" : "Blocked — launch disabled"}
                            </h3>
                          </div>
                          <span className={`badge ${ready ? "up" : "err"}`} data-preflight-badge={ready ? "ready" : "blocked"}>
                            {ready ? "READY" : "BLOCKED"}
                          </span>
                        </div>
                        {!ready && (
                          <div style={{ marginTop: 10, fontSize: 13.5, lineHeight: 1.45 }} data-preflight-reasons="1">
                            <p style={{ margin: "0 0 6px", color: "var(--fg-secondary)" }}>
                              <strong>{(pf.reasons || []).length} blocker{(pf.reasons || []).length === 1 ? "" : "s"}:</strong>
                            </p>
                            <ul style={{ margin: "0 0 0 18px", padding: 0 }}>
                              {(pf.reasons || []).map((r, i) => (<li key={i} style={{ marginBottom: 4 }}>{r}</li>))}
                            </ul>
                          </div>
                        )}
                        <details style={{ marginTop: 10 }} data-preflight-checks="1">
                          <summary style={{ cursor: "pointer", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                            All checks ({(pf.checks || []).length})
                          </summary>
                          <div className="admin-list" style={{ gap: 4, marginTop: 8 }}>
                            {(pf.checks || []).map((c, i) => (
                              <div key={i} className="admin-row" style={{ padding: "7px 10px" }}
                                data-check-id={c.id} data-check-status={c.status}>
                                <div className="admin-row-main">
                                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                                    <span className={`badge ${c.status === "pass" ? "up" : "err"}`}>
                                      {c.status === "pass" ? "PASS" : "FAIL"}
                                    </span>
                                    <span className="mono" style={{ fontSize: 12 }}>{c.id}</span>
                                  </div>
                                  <div style={{ fontSize: 12.5, color: "var(--fg-secondary)", marginTop: 2 }}>{c.detail}</div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </details>
                      </div>
                    );
                  })()}

                  {training.preflight2day.planned && (
                    <div className="compact-card" style={{ marginBottom: 12 }} data-training-planned-2day="1">
                      <div className="kicker">Stages in pipeline_2day_pro (CLI Reference)</div>
                      <div className="admin-list" style={{ gap: 4, marginTop: 8 }}>
                        {(training.preflight2day.planned.stages || []).map((s) => (
                          <div key={s.id} className="admin-row" style={{ padding: "7px 10px" }}
                            data-stage-id={s.id} data-stage-warning={s.warning ? "1" : "0"}>
                            <div className="admin-row-main">
                              <div className="admin-row-title">Stage {s.id}: {s.name}</div>
                              <div className="admin-row-meta">
                                <span className="badge">{s.duration}</span>
                                {s.exports && <span className="badge err">EXPORTS SERVING CANDIDATE</span>}
                                {s.warning && <span className="badge err">{s.warning}</span>}
                              </div>
                              <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", marginTop: 2 }}>
                                {s.runs} → {s.writes_to}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                      {training.preflight2day.planned.download_or_promotion_disclosure && (
                        <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                          <strong>Promotion disclosure:</strong> {training.preflight2day.planned.download_or_promotion_disclosure}
                        </p>
                      )}
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          {tab === "users" && (
            <div className="admin-list">
              {users.map((u) => (
                <div className="admin-row" key={u.id}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">{u.email}</div>
                    <div className="admin-row-meta">
                      <span className={`badge ${u.role === "owner" || u.role === "admin" ? "up" : ""}`}>{u.role}</span>
                      <span className="badge">{u.active ? "active" : "disabled"}</span>
                      <span className="badge">{u.has_password ? "pw set" : "no pw"}</span>
                    </div>
                  </div>
                  <div className="admin-row-actions">
                    <button type="button" className="btn btn-sm" onClick={() => setGrantTarget(u)}>
                      + Tokens
                    </button>
                    <button type="button" className="btn btn-sm" onClick={() => handleInvite(u)}>
                      Invite
                    </button>
                    {u.role !== "owner" && u.id !== sessionUser?.id && (
                      <button type="button" className="btn btn-sm" onClick={() => handleToggleRole(u)}>
                        {u.role === "admin" ? "Make Customer" : "Make Admin"}
                      </button>
                    )}
                    {u.role !== "owner" && u.id !== sessionUser?.id && (
                      <button type="button" className="btn btn-sm" onClick={() => handleToggleActive(u)}>
                        {u.active ? "Disable" : "Enable"}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === "billing" && (
            <div className="admin-list">
              <div className="admin-row">
                <div className="admin-row-main">
                  <div className="admin-row-title">Stripe Billing</div>
                  <div className="admin-row-meta">
                    <span className={`badge ${billing?.stripe?.mode === "live" ? "up" : ""}`}>
                      {billing?.stripe?.mode || "unconfigured"}
                    </span>
                    <span className="mono" style={{ fontSize: 12, color: "var(--fg-secondary)" }}>
                      {(billing?.wallets || []).length} wallets · {tokens.length} API tokens
                    </span>
                  </div>
                </div>
              </div>

              {(billing?.wallets || []).slice(0, 12).map((w) => (
                <div className="admin-row" key={w.user_id}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">{w.email}</div>
                    <div className="admin-row-meta">
                      <span className="badge up">{Number(w.balance_tokens || 0).toLocaleString()} tok</span>
                      <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                        spent {Number(w.lifetime_spent || 0).toLocaleString()}
                      </span>
                    </div>
                  </div>
                </div>
              ))}

              {tokens.map((t) => (
                <div className="admin-row" key={`tok-${t.id}`}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">{t.label}</div>
                    <div className="admin-row-meta">
                      <span className="badge">{t.scope}</span>
                      <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                        {t.prefix}…
                      </span>
                    </div>
                  </div>
                  <div className="admin-row-actions">
                    <button type="button" className="btn btn-sm btn-danger" onClick={() => handleRevokeToken(t.id)}>
                      Revoke
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === "routes" && (
            <div className="admin-list">
              {routes.map((r) => (
                <div className="admin-row" key={r.id}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">
                      <span className="mono">{r.slug}</span> · {r.name}
                    </div>
                    <div className="admin-row-meta">
                      <span className={`badge ${r.is_public ? "up" : ""}`}>
                        {r.is_public ? "public" : "protected"}
                      </span>
                      {r.admin_only && <span className="badge">admin only</span>}
                    </div>
                  </div>
                  {!r.admin_only && r.slug !== "/administration" && (
                    <div className="admin-row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => handleToggleRoutePublic(r)}>
                        {r.is_public ? "Protect" : "Make Public"}
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {tab === "sessions" && (
            <div className="admin-list">
              {sessions.length === 0 ? (
                <div className="notice">No active sessions.</div>
              ) : (
                sessions.map((s) => (
                  <div className="admin-row" key={s.id}>
                    <div className="admin-row-main">
                      <div className="admin-row-title">{s.email}</div>
                      <div className="admin-row-meta">
                        <span className="badge">{s.role}</span>
                        <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                          {s.ip_addr || "—"}
                        </span>
                      </div>
                    </div>
                    <div className="admin-row-actions">
                      <button type="button" className="btn btn-sm btn-danger" onClick={() => handleRevokeSession(s.id)}>
                        Revoke
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "minio" && (
            <section id="minio-browser" aria-label="MinIO Read-Only Checkpoint Browser">
              <div className="compact-card" style={{ marginBottom: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                  <div>
                    <div className="kicker" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <IconDatabase width={14} height={14} />
                      <span>Read-Only Checkpoint Browser · Same-Origin</span>
                    </div>
                    <h2 style={{ margin: "4px 0 4px", fontSize: 18 }}>
                      Bucket <span className="mono">{minioData.bucket}</span>
                    </h2>
                    <div className="admin-row-meta">
                      <span className={`badge ${minioData.ok ? "up" : ""}`}>
                        {!minioData.loaded ? "loading" : minioData.ok ? "online" : "unavailable"}
                      </span>
                      <span className="badge">read-only</span>
                      <span className="mono" style={{ fontSize: 12, color: "var(--fg-secondary)" }}>
                        {minioData.count} objects · {minioData.total_gib} GiB · {minioData.tracks.length} tracks
                      </span>
                    </div>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={loadMinio} disabled={loading}>
                    Refresh
                  </button>
                </div>

                <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ position: "relative" }}>
                    <input
                      id="minio-search"
                      type="search"
                      className="select-field"
                      value={minioQuery}
                      onChange={(e) => setMinioQuery(e.target.value)}
                      placeholder="Filter checkpoints by track, run, or filename..."
                      aria-label="Filter MinIO checkpoints"
                    />
                  </div>
                  <div className="filter-strip" role="group" aria-label="Filter by artifact type">
                    {Object.entries(CATEGORY_LABELS).map(([catKey, catLabel]) => (
                      <button
                        key={catKey}
                        type="button"
                        className={`btn btn-sm ${minioCategory === catKey ? "btn-primary" : ""}`}
                        onClick={() => setMinioCategory(catKey)}
                      >
                        {catLabel}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {minioData.error && (
                <div className="notice err" style={{ marginTop: 0, marginBottom: 12 }} role="alert">
                  {minioData.error}
                </div>
              )}

              {minioData.loaded && !minioData.error && groupedMinio.length === 0 && (
                <div className="notice" style={{ marginTop: 0 }}>
                  No checkpoints match the current filter.
                </div>
              )}

              <div className="admin-list">
                {groupedMinio.map(([trackName, trackItems]) => {
                  const trackBytes = trackItems.reduce((acc, it) => acc + Number(it.size_bytes || 0), 0);
                  return (
                    <div key={trackName} className="compact-card" style={{ padding: "12px 14px" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                        <strong style={{ fontSize: 13.5 }}>{trackName}</strong>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                          {trackItems.length} item{trackItems.length === 1 ? "" : "s"} · {formatHumanBytes(trackBytes)}
                        </span>
                      </div>
                      <div className="admin-list" style={{ gap: 6 }}>
                        {trackItems.map((it) => (
                          <div className="admin-row" key={it.key} style={{ padding: "9px 11px" }}>
                            <div className="admin-row-main">
                              <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>
                                {it.filename}
                              </div>
                              <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                                {it.key}
                              </div>
                              <div className="admin-row-meta">
                                <span className="badge">{CATEGORY_LABELS[it.category] || it.category}</span>
                                <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                                  {formatHumanBytes(it.size_bytes)}
                                </span>
                                {it.last_modified && (
                                  <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                                    {formatDateShort(it.last_modified)}
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      </AppShell>

      {/* Model Commissioning Activation Confirmation Modal */}
      {confirmModelToggle && (
        <div
          className="modal-backdrop open"
          onClick={(e) => {
            if (e.target === e.currentTarget && !modelToggleBusy) setConfirmModelToggle(null);
          }}
        >
          <div className="modal-card" style={{ maxWidth: 460 }} role="dialog" aria-label="Confirm model activation change">
            <div className="modal-head">
              <div>
                <h2>{confirmModelToggle.targetEnabled ? `Enable ${confirmModelToggle.model.name}?` : `Disable ${confirmModelToggle.model.name}?`}</h2>
                <span className="modal-sub mono">{confirmModelToggle.model.id}</span>
              </div>
              <button type="button" className="btn btn-sm" disabled={modelToggleBusy} onClick={() => setConfirmModelToggle(null)}>
                Cancel
              </button>
            </div>
            <p style={{ fontSize: 13, color: "var(--fg-secondary)", margin: "0 0 10px" }}>
              {confirmModelToggle.targetEnabled
                ? "Activating marks this model as commissioned and enabled in the site-wide registry."
                : "Disabling marks this model inactive in the site-wide registry without deleting weights or logs on disk."}
            </p>
            <label className="field" style={{ marginBottom: 14 }}>
              <span>Commissioning note (optional, recorded in audit log)</span>
              <input
                type="text"
                value={modelToggleNote}
                onChange={(e) => setModelToggleNote(e.target.value)}
                placeholder="e.g. Verified holdout + Q4_K_M export"
              />
            </label>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn btn-sm" disabled={modelToggleBusy} onClick={() => setConfirmModelToggle(null)}>
                Cancel
              </button>
              <button
                type="button"
                id="btn-confirm-model-toggle"
                className={`btn btn-sm ${confirmModelToggle.targetEnabled ? "btn-primary" : "btn-danger"}`}
                disabled={modelToggleBusy}
                onClick={applyModelToggle}
              >
                {modelToggleBusy ? "Saving…" : confirmModelToggle.targetEnabled ? "Confirm: Enable" : "Confirm: Disable"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Customer Chat switch confirmation */}
      <div
        className={`modal-backdrop ${confirmSwitch ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget && !settingsBusy) setConfirmSwitch(null);
        }}
      >
        <div
          className="modal-card"
          style={{ maxWidth: 440 }}
          role="dialog"
          aria-labelledby="customer-chat-confirm-title"
          aria-describedby="customer-chat-confirm-body"
        >
          <div className="modal-head">
            <h2 id="customer-chat-confirm-title">
              {confirmSwitch?.target ? "Turn Customer Chat ON?" : "Turn Customer Chat OFF?"}
            </h2>
            <button
              type="button"
              className="btn btn-sm"
              disabled={settingsBusy}
              onClick={() => setConfirmSwitch(null)}
            >
              Cancel
            </button>
          </div>
          <div id="customer-chat-confirm-body" style={{ padding: "0 4px", fontSize: 13.5, lineHeight: 1.45 }}>
            {confirmSwitch?.target ? (
              <>
                <p>
                  Turning Customer Chat <strong>ON</strong> re-opens new chat generations for signed-in customers.
                  Metering and streaming behavior return to normal.
                </p>
                <p>
                  Already-paused tabs will refresh their state on focus and re-enable the composer.
                </p>
              </>
            ) : (
              <>
                <p>
                  Turning Customer Chat <strong>OFF</strong> will refuse every new customer-facing chat generation server-side.
                  Requests spend no tokens and start no model or tool work.
                </p>
                <p>
                  Already-streaming responses finish normally. Sign-in, chat history, administration, and training stay online.
                  Owners and admins continue to bypass the switch for quality probes.
                </p>
              </>
            )}
          </div>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 14 }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={settingsBusy}
              onClick={() => setConfirmSwitch(null)}
            >
              Cancel
            </button>
            <button
              id="btn-customer-chat-confirm"
              type="button"
              className={`btn btn-primary ${settingsBusy ? "" : ""}`}
              disabled={settingsBusy}
              onClick={() => confirmSwitch && applyCustomerChatSwitch(confirmSwitch.target)}
            >
              {settingsBusy ? "Applying…" : confirmSwitch?.target ? "Confirm: Turn ON" : "Confirm: Turn OFF"}
            </button>
          </div>
        </div>
      </div>

      {/* Add User Modal */}
      <div
        className={`modal-backdrop ${addUserOpen ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setAddUserOpen(false);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-label="Add User">
          <div className="modal-head">
            <h2>Add User</h2>
            <button type="button" className="btn btn-sm" onClick={() => setAddUserOpen(false)}>
              Close
            </button>
          </div>
          <form onSubmit={handleCreateUser}>
            <label className="field">
              <span>Email</span>
              <input name="email" type="email" autoCapitalize="none" autoCorrect="off" required />
            </label>
            <label className="field">
              <span>Role</span>
              <select name="role" className="select-field" defaultValue="customer">
                <option value="customer">customer</option>
                <option value="member">member</option>
                <option value="admin">admin</option>
              </select>
            </label>
            <label className="field">
              <span>Initial Password (optional)</span>
              <input name="password" type="password" minLength={8} placeholder="Leave blank for invite link" />
            </label>
            <button type="submit" className="btn btn-primary" style={{ width: "100%", minHeight: 42 }}>
              Create User
            </button>
          </form>
        </div>
      </div>

      {/* Grant Tokens Modal */}
      <div
        className={`modal-backdrop ${grantTarget ? "open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setGrantTarget(null);
        }}
      >
        <div className="modal-card" style={{ maxWidth: 380 }} role="dialog" aria-label="Grant Tokens">
          <div className="modal-head">
            <div>
              <h2>Grant Tokens</h2>
              <span className="modal-sub">{grantTarget?.email}</span>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setGrantTarget(null)}>
              Close
            </button>
          </div>
          <form onSubmit={handleGrantTokens}>
            <label className="field">
              <span>Tokens</span>
              <input name="tokens" type="number" min={1} max={50000000} defaultValue={100000} required />
            </label>
            <label className="field">
              <span>Note</span>
              <input name="note" type="text" defaultValue="Admin complimentary grant" />
            </label>
            <button type="submit" className="btn btn-primary" style={{ width: "100%", minHeight: 42 }}>
              Grant Tokens
            </button>
          </form>
        </div>
      </div>
    </>
  );
}

import React, { useCallback, useEffect, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import { TopBar } from "../components/TopBar.jsx";
import {
  IconCard,
  IconChat,
  IconClock,
  IconHome,
  IconLogOut,
  IconRefresh,
  IconRoute,
  IconShield,
  IconSwatch,
  IconUsers,
} from "../components/Icons.jsx";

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
    throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  }
  return data;
}

const TAB_TITLES = {
  users: "Users",
  billing: "Billing & Tokens",
  routes: "Routes",
  sessions: "Sessions",
};

export default function AdministrationPage() {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState(null);
  const [loginMsg, setLoginMsg] = useState({ text: "", kind: "" });
  const [tab, setTab] = useState("users");
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [users, setUsers] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [tokens, setTokens] = useState([]);
  const [billing, setBilling] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [statusMsg, setStatusMsg] = useState({ text: "", kind: "" });
  const [loading, setLoading] = useState(false);

  // Modals for quick actions
  const [addUserOpen, setAddUserOpen] = useState(false);
  const [grantTarget, setGrantTarget] = useState(null);
  const [inviteOut, setInviteOut] = useState("");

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
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    } finally {
      setLoading(false);
    }
  }, []);

  const boot = useCallback(async () => {
    try {
      const me = await reqJson("/api/auth/me");
      if (me.authenticated && me.user && (me.user.role === "owner" || me.user.role === "admin")) {
        setUser(me.user);
        await loadAdminData();
      } else {
        setUser(null);
      }
    } catch {
      setUser(null);
    } finally {
      setAuthReady(true);
    }
  }, [loadAdminData]);

  useEffect(() => {
    boot();
  }, [boot]);

  async function handleLogin(e) {
    e.preventDefault();
    setLoginMsg({ text: "", kind: "" });
    const fd = new FormData(e.currentTarget);
    const email = String(fd.get("email") || "").trim();
    const password = String(fd.get("password") || "");
    try {
      await reqJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      await boot();
    } catch (err) {
      setLoginMsg({ text: err.message, kind: "err" });
    }
  }

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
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

  if (!authReady) {
    return <div className="chat-viewport" />;
  }

  if (!user) {
    return (
      <div className="chat-viewport">
        <div className="auth-screen">
          <TopBar
            className="topbar-fluid"
            left={
              <a className="brand" href="/">
                <span className="brand-mark">S</span>
                <span>Administration</span>
              </a>
            }
            right={
              <a className="btn btn-sm" href="/symonchat/">
                ← SymonChat
              </a>
            }
          />
          <div className="auth-center">
            <div className="auth-sheet">
              <h1>Administrator Sign In</h1>
              <p className="auth-sub">Owner and admin access for users, billing, routes, and sessions.</p>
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
              {loginMsg.text && <div className={`notice ${loginMsg.kind}`}>{loginMsg.text}</div>}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const bottomTabs = [
    { id: "users", label: "Users", icon: <IconUsers /> },
    { id: "billing", label: "Billing", icon: <IconCard /> },
    { id: "routes", label: "Routes", icon: <IconRoute /> },
    { id: "sessions", label: "Sessions", icon: <IconClock /> },
  ];

  const selectTab = (next) => {
    setTab(next);
    setDrawerOpen(false);
  };

  const sidebarBody = (
    <>
      <div className="drawer-section">
        <div className="drawer-section-label">Manage</div>
        <button type="button" className={`drawer-item ${tab === "users" ? "active" : ""}`} onClick={() => selectTab("users")}>
          <span className="drawer-item-icon"><IconUsers /></span>
          <span>Users ({users.length})</span>
        </button>
        <button type="button" className={`drawer-item ${tab === "billing" ? "active" : ""}`} onClick={() => selectTab("billing")}>
          <span className="drawer-item-icon"><IconCard /></span>
          <span>Billing & Tokens</span>
        </button>
        <button type="button" className={`drawer-item ${tab === "routes" ? "active" : ""}`} onClick={() => selectTab("routes")}>
          <span className="drawer-item-icon"><IconRoute /></span>
          <span>Routes ({routes.length})</span>
        </button>
        <button type="button" className={`drawer-item ${tab === "sessions" ? "active" : ""}`} onClick={() => selectTab("sessions")}>
          <span className="drawer-item-icon"><IconClock /></span>
          <span>Sessions ({sessions.length})</span>
        </button>
      </div>

      <div className="drawer-section">
        <div className="drawer-section-label">Apps</div>
        <a className="drawer-item" href="/symonchat/">
          <span className="drawer-item-icon"><IconChat /></span>
          <span>SymonChat</span>
        </a>
        <a className="drawer-item" href="/symontraining/">
          <span className="drawer-item-icon"><IconShield /></span>
          <span>SymonTraining</span>
        </a>
        <a className="drawer-item" href="/portal/">
          <span className="drawer-item-icon"><IconHome /></span>
          <span>Portal</span>
        </a>
        <a className="drawer-item" href="/design-preview/">
          <span className="drawer-item-icon"><IconSwatch /></span>
          <span>Design Preview</span>
        </a>
      </div>
    </>
  );

  return (
    <>
      <AppShell
        title={TAB_TITLES[tab] || "Administration"}
        subtitle={`${user.email} · ${user.role}`}
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        sidebarHeader={
          <a className="brand" href="/administration/">
            <span className="brand-mark">S</span>
            <span>Admin</span>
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
              onClick={loadAdminData}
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
                    {u.role !== "owner" && (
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
                    </div>
                  </div>
                  {r.slug !== "/administration" && (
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
        </div>
      </AppShell>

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

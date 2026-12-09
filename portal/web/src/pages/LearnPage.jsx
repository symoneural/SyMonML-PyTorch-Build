import React, { useCallback, useEffect, useState } from "react";
import AppShell from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconBook, IconLogOut, IconRefresh, IconSearch } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser, navigateTo } from "../nav/destinations.js";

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
    throw err;
  }
  return data;
}

/**
 * LearnPage (/learn/) — Owner/Admin Live Teaching Studio.
 * Distinct from batch GPU Training (/symontraining/).
 * Backed by existing GET /api/memory and POST /api/teach endpoints.
 */
export default function LearnPage() {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [prompt, setPrompt] = useState("");
  const [modelReply, setModelReply] = useState("");
  const [desired, setDesired] = useState("");
  const [tags, setTags] = useState("");
  const [applyUpdate, setApplyUpdate] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState({ text: "", kind: "" });

  const [query, setQuery] = useState("");
  const [memory, setMemory] = useState({ total: 0, items: [] });
  const [loadingMem, setLoadingMem] = useState(false);

  const loadMemory = useCallback(async (searchText = "") => {
    setLoadingMem(true);
    try {
      const q = encodeURIComponent(searchText.trim());
      const res = await reqJson(`/api/memory?q=${q}&limit=50`);
      setMemory({ total: Number(res.total || 0), items: res.items || [] });
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    } finally {
      setLoadingMem(false);
    }
  }, []);

  const boot = useCallback(async () => {
    try {
      const me = await reqJson("/api/auth/me");
      if (me.authenticated && me.user) {
        setUser(me.user);
        if (isAdminUser(me.user)) {
          await loadMemory("");
        }
      } else {
        setUser(null);
      }
    } catch {
      setUser(null);
    } finally {
      setAuthReady(true);
    }
  }, [loadMemory]);

  useEffect(() => {
    boot();
  }, [boot]);

  async function handleSave(e) {
    e.preventDefault();
    if (!prompt.trim() || !desired.trim() || saving) return;
    setSaving(true);
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/teach", {
        method: "POST",
        body: JSON.stringify({
          prompt: prompt.trim(),
          model_reply: modelReply.trim(),
          desired_response: desired.trim(),
          source: "learn_page",
          tags: tags.trim(),
          apply_update: applyUpdate,
        }),
      });
      const recId = res.record?.id ?? "?";
      const updNote = res.update?.applied
        ? ` · live update loss ${res.update.loss_before} -> ${res.update.loss_after}`
        : "";
      setStatusMsg({ text: `Saved taught memory #${recId}${updNote}.`, kind: "ok" });
      setPrompt("");
      setModelReply("");
      setDesired("");
      setTags("");
      setApplyUpdate(false);
      await loadMemory(query);
    } catch (err) {
      setStatusMsg({ text: err.message, kind: "err" });
    } finally {
      setSaving(false);
    }
  }

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
    setDrawerOpen(false);
    navigateTo("/", { spa: true });
  }

  const sidebarHeader = (
    <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
      <span className="brand-mark">S</span>
      <span>SyMoNeuRaL</span>
    </a>
  );

  const sidebarBody = (
    <SiteDrawerNav user={user} activeId="learn" onNavigate={() => setDrawerOpen(false)} />
  );

  if (!authReady) {
    return <div className="chat-viewport" />;
  }

  const isAdmin = isAdminUser(user);

  if (!isAdmin) {
    return (
      <AppShell
        title="Learn"
        subtitle="Live Teaching Studio"
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        sidebarHeader={sidebarHeader}
        sidebarBody={sidebarBody}
        topRight={
          user ? (
            <button type="button" className="btn btn-sm" onClick={handleLogout}>
              Sign Out
            </button>
          ) : (
            <a
              className="btn btn-primary btn-sm"
              href="/administration/?next=/learn/"
              onClick={(e) => handleLinkClick(e, "/administration/?next=/learn/", true)}
            >
              Sign in
            </a>
          )
        }
      >
        <div className="screen-pane">
          <div className="compact-card" data-access-state={user ? "forbidden" : "login-required"}>
            <div className="kicker">{user ? "403 · Access Restricted" : "Sign In Required"}</div>
            <h1 style={{ fontSize: 22, margin: "4px 0 8px" }}>
              {user ? "Owner or Admin access required" : "Sign in to open Learn"}
            </h1>
            <p style={{ color: "var(--fg-secondary)", marginBottom: 16 }}>
              {user
                ? `Signed in as ${user.email} (${user.role}). Live Teaching Studio is restricted to owner and admin accounts.`
                : "Sign in with an owner or admin account to inspect taught memory and record corrections."}
            </p>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {!user && (
                <a
                  className="btn btn-primary btn-sm"
                  href="/administration/?next=/learn/"
                  onClick={(e) => handleLinkClick(e, "/administration/?next=/learn/", true)}
                >
                  Administrator Sign In
                </a>
              )}
              <a className="btn btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                Overview
              </a>
              <a className="btn btn-sm" href="/symonchat/" onClick={(e) => handleLinkClick(e, "/symonchat/", true)}>
                SymonChat
              </a>
            </div>
          </div>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Learn"
      subtitle={`Live Teaching · ${memory.total} saved`}
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarHeader={sidebarHeader}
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
        <button
          type="button"
          className="bar-icon-btn"
          title="Refresh taught memory"
          aria-label="Refresh taught memory"
          disabled={loadingMem}
          onClick={() => loadMemory(query)}
        >
          <IconRefresh />
        </button>
      }
    >
      <div className="screen-pane screen-pane-top">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div className="kicker" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <IconBook width={14} height={14} />
            <span>Interactive Teaching · Distinct from Batch GPU Training</span>
          </div>
          <h2>Live Teaching Studio</h2>
          <p style={{ marginBottom: 0 }}>
            Record verified prompt-and-answer pairs to taught memory (SQLite + JSONL), or switch to{" "}
            <a href="/symontraining/" onClick={(e) => handleLinkClick(e, "/symontraining/", true)} style={{ textDecoration: "underline" }}>
              Training
            </a>{" "}
            for Commercial Readiness &amp; batch GPU runs.
          </p>
        </div>

        {statusMsg.text && (
          <div className={`notice ${statusMsg.kind}`} style={{ marginTop: 0, marginBottom: 12 }} role="status">
            {statusMsg.text}
          </div>
        )}

        <form className="compact-card" onSubmit={handleSave} style={{ marginBottom: 16 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>Record Correction</h3>
          <label className="field">
            <span>User Prompt</span>
            <textarea
              id="learn-prompt"
              className="select-field"
              rows={2}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="What the user asked..."
              required
            />
          </label>
          <label className="field">
            <span>Model Reply (optional)</span>
            <textarea
              id="learn-model-reply"
              className="select-field"
              rows={2}
              value={modelReply}
              onChange={(e) => setModelReply(e.target.value)}
              placeholder="What the model answered..."
            />
          </label>
          <label className="field">
            <span>Desired Response (Ground Truth)</span>
            <textarea
              id="learn-desired"
              className="select-field"
              rows={3}
              value={desired}
              onChange={(e) => setDesired(e.target.value)}
              placeholder="The exact response Symon should learn..."
              required
            />
          </label>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 12 }}>
            <input
              id="learn-tags"
              className="select-field"
              style={{ flex: "1 1 180px", minHeight: 40 }}
              type="text"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="Tags (e.g. facts, tone, code)"
            />
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, color: "var(--fg-secondary)", minHeight: 40 }}>
              <input
                type="checkbox"
                checked={applyUpdate}
                onChange={(e) => setApplyUpdate(e.target.checked)}
              />
              <span>Apply live GPU micro-update</span>
            </label>
          </div>
          <button type="submit" className="btn btn-primary" disabled={saving} style={{ minHeight: 44 }}>
            {saving ? "Saving…" : "Save Correction"}
          </button>
        </form>

        <section className="compact-card" aria-label="Taught memory">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Taught Memory ({memory.total})</h3>
            <form
              style={{ display: "flex", gap: 6, flex: "1 1 200px", maxWidth: 340 }}
              onSubmit={(e) => {
                e.preventDefault();
                loadMemory(query);
              }}
            >
              <input
                type="search"
                className="select-field"
                style={{ minHeight: 38, flex: 1 }}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search memory..."
                aria-label="Search taught memory"
              />
              <button type="submit" className="btn btn-sm" aria-label="Search">
                <IconSearch width={15} height={15} />
              </button>
            </form>
          </div>

          {memory.items.length === 0 ? (
            <div className="notice" style={{ marginTop: 0 }}>
              No taught memories match{query.trim() ? ` "${query.trim()}"` : " yet"}.
            </div>
          ) : (
            <div className="admin-list">
              {memory.items.map((item) => (
                <div className="admin-row" key={item.id}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">{item.prompt}</div>
                    <div style={{ fontSize: 13, color: "var(--fg-secondary)", overflowWrap: "anywhere" }}>
                      {item.desired_response}
                    </div>
                    <div className="admin-row-meta">
                      <span className="badge">#{item.id}</span>
                      {item.tags && <span className="badge">{item.tags}</span>}
                      {item.applied_update ? <span className="badge up">live updated</span> : null}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </AppShell>
  );
}

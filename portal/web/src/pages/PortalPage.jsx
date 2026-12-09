import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import SiteDrawerNav, { NavIcon } from "../components/SiteDrawerNav.jsx";
import { Toolbar } from "../components/TopBar.jsx";
import { IconLogOut, IconRefresh } from "../components/Icons.jsx";
import {
  PORTAL_TABS,
  handleLinkClick,
  isAdminUser,
  navigateTo,
} from "../nav/destinations.js";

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

const TAB_TITLES = {
  readiness: "Commercial Readiness",
  system: "System & Models",
  advanced: "Advanced Training",
  mcp: "MCP Bridge",
};

const GATE_TONES = {
  pass: { cls: "up", label: "PASS" },
  blocked: { cls: "err", label: "BLOCKING" },
  review_required: { cls: "warn", label: "REVIEW REQUIRED" },
  pending: { cls: "warn", label: "PENDING" },
};

const JOB_GROUP_LABELS = {
  verify: "Verification & Preflight",
  export: "Exports & Docs",
  storage: "MinIO Sync",
  train_short: "Short Smoke Runs",
  train_long: "Long GPU Pipelines (Explicit Confirmation)",
};

export default function PortalPage({ activeTab = "readiness", isTrainingEntry = false }) {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState({ text: "", kind: "" });

  const [readiness, setReadiness] = useState(null);
  const [overview, setOverview] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [models, setModels] = useState([]);
  const [mcpHealth, setMcpHealth] = useState(null);
  const [selectedTaskId, setSelectedTaskId] = useState("greeting_hello");
  // Simplified 3-item training dashboard (FineWeb 36k Base · Train Symon Chat · Larger Symon Base).
  // Tiny Shakespeare / TinyStories / long-context / sparse MoE are moved to a
  // collapsed "Runbook — all jobs" expand below this list, not deleted.
  const [simplified, setSimplified] = useState(null);

  // Advanced job runner state (admin-only)
  const [activeRunId, setActiveRunId] = useState("");
  const [runLog, setRunLog] = useState("");
  const [confirmJob, setConfirmJob] = useState(null);
  const [busyJobId, setBusyJobId] = useState("");
  const [busyModelPath, setBusyModelPath] = useState("");
  const logRef = useRef(null);

  const tab = TAB_TITLES[activeTab] ? activeTab : "readiness";

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [rRes, oRes, mRes, modRes, sRes] = await Promise.all([
        reqJson("/api/admin/readiness"),
        reqJson("/api/training/overview").catch(() => null),
        reqJson("/api/training/metrics").catch(() => null),
        reqJson("/v1/models").catch(() => ({ data: [] })),
        reqJson("/api/training/simplified").catch(() => null),
      ]);
      setReadiness(rRes);
      if (oRes) {
        setOverview(oRes);
        const running = (oRes.jobs || []).find((j) => j.status === "running");
        if (running) setActiveRunId(running.run_id);
      }
      if (mRes) setMetrics(mRes);
      setModels(modRes?.data || []);
      if (sRes) setSimplified(sRes);
      const mcp = await reqJson("/mcp/health").catch((err) => ({ ok: false, error: err.message }));
      setMcpHealth(mcp);
    } catch (err) {
      setNotice({ text: err.message || "Failed to load Portal state.", kind: "err" });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const me = await reqJson("/api/auth/me");
        if (!mounted) return;
        if (!me.authenticated || !me.user) {
          const next = encodeURIComponent(window.location.pathname + window.location.search);
          navigateTo(`/administration/?next=${next}`, { spa: true, replace: true });
          return;
        }
        setUser(me.user);
        setAuthReady(true);
        if (isAdminUser(me.user)) {
          await loadAll();
        }
      } catch {
        if (!mounted) return;
        setAuthReady(true);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [loadAll]);

  // Poll live metrics & logs only when an Advanced run is active
  useEffect(() => {
    if (!activeRunId || !isAdminUser(user)) return undefined;
    let alive = true;
    const tick = async () => {
      try {
        const [mRes, lRes] = await Promise.all([
          reqJson("/api/training/metrics"),
          reqJson(`/api/training/jobs/${encodeURIComponent(activeRunId)}/logs?tail=160`),
        ]);
        if (!alive) return;
        setMetrics(mRes);
        setRunLog(lRes.log || "");
        if (logRef.current) {
          logRef.current.scrollTop = logRef.current.scrollHeight;
        }
      } catch {
        // transient poll error
      }
    };
    tick();
    const timer = setInterval(tick, 3000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [activeRunId, user]);

  async function handleLogout() {
    await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
    navigateTo("/", { spa: true, replace: true });
  }

  async function handleLoadModel(path) {
    setBusyModelPath(path);
    setNotice({ text: "", kind: "" });
    try {
      await reqJson("/api/models/load", { method: "POST", body: JSON.stringify({ checkpoint: path }) });
      setNotice({ text: `Loaded checkpoint: ${path.split("/").slice(-2).join("/")}`, kind: "ok" });
      await loadAll();
    } catch (err) {
      setNotice({ text: err.message, kind: "err" });
    } finally {
      setBusyModelPath("");
    }
  }

  async function handleUnloadModel() {
    setBusyModelPath("__unload__");
    setNotice({ text: "", kind: "" });
    try {
      await reqJson("/api/models/unload", { method: "POST" });
      setNotice({ text: "PyTorch model unloaded from VRAM.", kind: "ok" });
      await loadAll();
    } catch (err) {
      setNotice({ text: err.message, kind: "err" });
    } finally {
      setBusyModelPath("");
    }
  }

  async function handleStartJob(job, confirmed = false) {
    if (job.long_run && !confirmed) {
      setConfirmJob(job);
      return;
    }
    setConfirmJob(null);
    setBusyJobId(job.id);
    setNotice({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/training/jobs", {
        method: "POST",
        body: JSON.stringify({
          job_id: job.id,
          unload_serving_model: Boolean(job.uses_gpu),
          confirm_long_run: Boolean(confirmed),
        }),
      });
      setActiveRunId(res.job.run_id);
      setNotice({ text: `Started job ${job.name} (${res.job.run_id}).`, kind: "ok" });
      await loadAll();
    } catch (err) {
      setNotice({ text: err.message, kind: "err" });
    } finally {
      setBusyJobId("");
    }
  }

  async function handleStopJob(runId) {
    setNotice({ text: "", kind: "" });
    try {
      await reqJson(`/api/training/jobs/${encodeURIComponent(runId)}/stop`, { method: "POST" });
      setNotice({ text: `Sent graceful SIGINT to ${runId}.`, kind: "ok" });
      await loadAll();
    } catch (err) {
      setNotice({ text: err.message, kind: "err" });
    }
  }

  const candidates = readiness?.evaluation?.candidates || [];
  const tasks = useMemo(() => {
    const first = candidates[0]?.results || [];
    return first.map((r) => ({ id: r.task_id, label: r.label, prompt: r.prompt_summary, category: r.category }));
  }, [candidates]);

  const groupedCatalog = useMemo(() => {
    const groups = {};
    for (const item of overview?.catalog || []) {
      const cat = item.category || "verify";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(item);
    }
    return groups;
  }, [overview]);

  const activeNavId = isTrainingEntry ? "training" : "portal";

  const bottomTabs = PORTAL_TABS.map((t) => ({
    id: t.id,
    label: t.label,
    href: t.href,
    icon: <NavIcon name={t.icon} />,
    spa: true,
  }));

  if (!authReady) {
    return (
      <AppShell title="Portal" subtitle="Checking access…">
        <div className="screen-pane">
          <div className="compact-card"><p className="mono" style={{ margin: 0 }}>Checking session…</p></div>
        </div>
      </AppShell>
    );
  }

  if (user && !isAdminUser(user)) {
    return (
      <AppShell
        title="Access Restricted"
        subtitle={`${user.email} · ${user.role}`}
        drawerOpen={drawerOpen}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
        onCloseDrawer={() => setDrawerOpen(false)}
        sidebarBody={<SiteDrawerNav user={user} activeId="" onNavigate={() => setDrawerOpen(false)} />}
      >
        <div className="screen-pane" data-access-state="forbidden">
          <div className="modal-card" style={{ maxWidth: 440, margin: "0 auto" }}>
            <h2 style={{ margin: "0 0 8px" }}>Administrator access required</h2>
            <p style={{ color: "var(--fg-secondary)", margin: "0 0 16px" }}>
              Portal, Commercial Readiness, and Training controls are restricted to owner/admin accounts.
            </p>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <a className="btn btn-primary" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                Overview
              </a>
              <a className="btn" href="/symonchat/" onClick={(e) => handleLinkClick(e, "/symonchat/", true)}>
                SymonChat
              </a>
            </div>
          </div>
        </div>
      </AppShell>
    );
  }

  const portalTabBar = (
    <Toolbar className="toolbar-fluid">
      <div className="bar-scroll-strip" role="tablist" aria-label="Portal sections">
        {PORTAL_TABS.map((t) => {
          const active = tab === t.id;
          return (
            <a
              key={t.id}
              href={t.href}
              role="tab"
              aria-selected={active}
              data-portal-tab={t.id}
              className={`btn btn-sm ${active ? "btn-primary" : ""}`}
              style={{ minHeight: 36 }}
              onClick={(e) => handleLinkClick(e, t.href, true)}
            >
              {t.label}
            </a>
          );
        })}
        <a
          href="/learn/"
          className="btn btn-sm btn-ghost hide-xs"
          style={{ minHeight: 36 }}
          onClick={(e) => handleLinkClick(e, "/learn/", true)}
        >
          Learn (Live Teach) →
        </a>
        <a
          href="/administration/minio/"
          className="btn btn-sm btn-ghost hide-xs"
          style={{ minHeight: 36 }}
          onClick={(e) => handleLinkClick(e, "/administration/minio/", true)}
        >
          MinIO →
        </a>
      </div>
    </Toolbar>
  );

  const liveM = metrics?.live_metrics || overview?.live_metrics || {};
  const gpu = metrics?.gpu || overview?.gpu || {};
  const host = metrics?.host || overview?.host || {};
  const cpp = metrics?.cpp || {};
  const modelStatus = metrics?.model || overview?.model || {};

  return (
    <AppShell
      title={isTrainingEntry && tab === "readiness" ? "Training · Commercial Readiness" : TAB_TITLES[tab]}
      subtitle={user ? `${user.email} · ${readiness?.release_status === "hold" ? "Release Gate: HOLD" : "Portal"}` : ""}
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={
        <SiteDrawerNav user={user} activeId={activeNavId} onNavigate={() => setDrawerOpen(false)} />
      }
      sidebarFooter={
        <>
          <div className="wallet-email">{user?.email}</div>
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
          title="Refresh"
          aria-label="Refresh Portal"
          onClick={loadAll}
          disabled={loading}
        >
          <IconRefresh />
        </button>
      }
      subBar={portalTabBar}
      bottomBar={<BottomTabBar tabs={bottomTabs} activeId={tab} onSelect={() => setDrawerOpen(false)} />}
    >
      <div className="screen-pane screen-pane-top" data-portal-view={tab}>
        {notice.text && (
          <div className={`notice ${notice.kind}`} style={{ marginTop: 0, marginBottom: 14 }} role="status">
            {notice.text}
          </div>
        )}

        {/* ==================== TAB 1: COMMERCIAL READINESS (DEFAULT) ==================== */}
        {tab === "readiness" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            <div className="section-head section-head-stack">
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="status-pill" style={{ marginBottom: 0 }}>
                  <span className="status-dot warn" />
                  <span>Commercial Chat Release: HOLD</span>
                </span>
                <span className="badge">Shortest Evidence-Based Path</span>
              </div>
              <h2>Commercial Readiness</h2>
              <p style={{ marginBottom: 0 }}>
                Evaluate existing candidates first, surface blocking release gates openly, and review
                one bounded next action before scheduling any new GPU run.
              </p>
            </div>

            {/* Step 1: Evaluated Existing Candidates */}
            <section className="compact-card" aria-label="Evaluated candidates">
              <div className="kicker">Step 1 · Existing Candidates (Read-Only Evaluation)</div>
              <h3>Served 17k Base vs. 36k Base vs. 100-Step SFT Baseline A</h3>
              <p style={{ marginBottom: 10 }}>
                Pinned settings: <span className="mono">User:/Assistant:</span> matching each candidate&apos;s format,{" "}
                <span className="mono">temp={readiness?.evaluation?.settings?.temperature ?? 0.0}</span>,{" "}
                <span className="mono">repeat_penalty={readiness?.evaluation?.settings?.repeat_penalty ?? 1.15}</span>,{" "}
                <span className="mono">max_tokens={readiness?.evaluation?.settings?.max_tokens ?? 80}</span>, stop sequences active.{" "}
                {readiness?.evaluation?.repeatability_evidence?.note || ""}
              </p>

              {readiness?.evaluation?.legacy_chatml_bug_repro && (
                <div className="notice ok" style={{ marginTop: 0, marginBottom: 12 }}>
                  <strong>Control-tag root cause verified &amp; fixed:</strong> Legacy{" "}
                  <span className="mono">/v1/chat/completions</span> emitted{" "}
                  <span className="mono">{readiness.evaluation.legacy_chatml_bug_repro.im_end_count}× &lt;|im_end|&gt;</span>{" "}
                  on &ldquo;Hello&rdquo;. Native <span className="mono">/v1/completions</span> +{" "}
                  <span className="mono">StreamingStopGuard</span> produces <strong>0 raw tags</strong> across all 3 candidates.
                </div>
              )}

              {readiness?.evaluation?.verdict?.summary && (
                <div className="notice" style={{ marginTop: 0, marginBottom: 12 }}>
                  <strong>Candidate Verdict ({readiness.evaluation.verdict.any_candidate_passes_commercial_chat ? "READY" : "HOLD"}):</strong>{" "}
                  {readiness.evaluation.verdict.summary}
                </div>
              )}

              {tasks.length > 0 && (
                <div className="filter-strip" style={{ marginBottom: 12 }} role="tablist" aria-label="Held-out tasks">
                  {tasks.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      role="tab"
                      aria-selected={selectedTaskId === t.id}
                      className={`btn btn-sm ${selectedTaskId === t.id ? "btn-primary" : ""}`}
                      onClick={() => setSelectedTaskId(t.id)}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              )}

              <div className="admin-list">
                {candidates.map((cand) => {
                  const res = (cand.results || []).find((r) => r.task_id === selectedTaskId) || cand.results?.[0];
                  return (
                    <div key={cand.id} className="admin-row" style={{ alignItems: "flex-start" }}>
                      <div className="admin-row-main">
                        <div className="admin-row-title">{cand.name}</div>
                        <div className="admin-row-meta">
                          <span className="badge">{cand.runtime}</span>
                          {res && (
                            <>
                              <span className={`badge ${res.finish_reason === "stop" ? "up" : ""}`}>
                                finish={res.finish_reason}
                              </span>
                              <span className="badge">{res.completion_tokens} tok</span>
                              <span className={`badge ${res.has_control_tags ? "" : "up"}`}>
                                {res.has_control_tags ? "tags=LEAK" : "tags=0"}
                              </span>
                            </>
                          )}
                        </div>
                        {res && (
                          <pre className="eval-reply-pre">{res.reply || "(empty)"}</pre>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

              {(readiness?.evaluation?.settings?.runtime_limitations || []).length > 0 && (
                <p className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", marginTop: 10, marginBottom: 0 }}>
                  Runtime note: {readiness.evaluation.settings.runtime_limitations.join(" ")}
                </p>
              )}
            </section>

            {/* Step 2: One Recommended Next Action */}
            {readiness?.recommended_next_action && (
              <section className="compact-card" aria-label="Recommended next action">
                <div className="kicker">Step 2 · Single Recommended Next Action (Not Auto-Run)</div>
                <h3>{readiness.recommended_next_action.title}</h3>
                <p style={{ marginBottom: 10 }}>{readiness.recommended_next_action.why}</p>
                <div className="admin-list" style={{ marginBottom: 10 }}>
                  <div className="admin-row">
                    <div className="admin-row-main">
                      <div className="admin-row-title">Pinned Inputs &amp; Output Path</div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)", overflowWrap: "anywhere" }}>
                        Base: {readiness.recommended_next_action.spec.base_checkpoint} ({readiness.recommended_next_action.spec.base_sha256.slice(0, 12)}…)<br />
                        Manifest: {readiness.recommended_next_action.spec.dataset_manifest}<br />
                        Budget: {readiness.recommended_next_action.spec.proposed_rows.toLocaleString()} rows · {readiness.recommended_next_action.spec.proposed_steps.toLocaleString()} steps · {readiness.recommended_next_action.spec.batching}<br />
                        Output: {readiness.recommended_next_action.spec.output_dir}
                      </div>
                    </div>
                  </div>
                </div>
                <div className="kicker" style={{ marginBottom: 6 }}>Acceptance Criteria</div>
                <ul className="readiness-list">
                  {readiness.recommended_next_action.acceptance_criteria.map((c, idx) => (
                    <li key={idx}>{c}</li>
                  ))}
                </ul>
                <div className="notice" style={{ marginTop: 10 }}>
                  {readiness.recommended_next_action.prereq_note}
                </div>
              </section>
            )}

            {/* Step 3: Visible Release Gates */}
            <section className="compact-card" aria-label="Commercial release gates">
              <div className="kicker">Step 3 · Visible Commercial Release Gates (Manual Sign-Off)</div>
              <h3>Release Gate Checklist</h3>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {(readiness?.gates || []).map((g) => {
                  const tone = GATE_TONES[g.status] || { cls: "", label: g.status.toUpperCase() };
                  return (
                    <div key={g.id} className="admin-row" data-gate-id={g.id} data-gate-status={g.status}>
                      <div className="admin-row-main">
                        <div className="admin-row-meta">
                          <span className={`badge ${tone.cls}`}>{tone.label}</span>
                          {g.blocking && <span className="badge">Blocks Launch</span>}
                        </div>
                        <div className="admin-row-title">{g.title}</div>
                        <p style={{ margin: 0, fontSize: 12.5, color: "var(--fg-secondary)" }}>{g.summary}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          </div>
        )}

        {/* ==================== TAB 2: SYSTEM & MODELS ==================== */}
        {tab === "system" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className="section-head section-head-stack">
              <h2>System &amp; Local Models</h2>
              <p style={{ marginBottom: 0 }}>
                Live SYMON compute telemetry, C++ serving health, and PyTorch checkpoint control.
                For interactive human teaching, open{" "}
                <a href="/learn/" onClick={(e) => handleLinkClick(e, "/learn/", true)} style={{ textDecoration: "underline" }}>
                  Learn (Live Teaching Studio)
                </a>
                .
              </p>
            </div>

            <div className="compact-grid-4">
              <div className="compact-card">
                <div className="kicker">GPU</div>
                <h3>{gpu.name || "Checking…"}</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  VRAM: {gpu.memory_used_mb ?? "—"} / {gpu.memory_total_mb ?? "—"} MiB · Util: {gpu.utilization_pct ?? "—"}%
                </p>
              </div>
              <div className="compact-card">
                <div className="kicker">Host</div>
                <h3>CPU &amp; Memory</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  CPU: {host.cpu_pct ?? "—"}% · RAM: {host.ram_used_gb ?? "—"} / {host.ram_total_gb ?? "—"} GB
                </p>
              </div>
              <div className="compact-card">
                <div className="kicker">C++ Serving</div>
                <h3>{cpp.up ? "Online" : "Offline"}</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  Active: {readiness?.active_chat?.active_model_label || "—"}
                </p>
              </div>
              <div className="compact-card">
                <div className="kicker">PyTorch Runtime</div>
                <h3>{modelStatus.loaded ? modelStatus.model_id : "Unloaded"}</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  VRAM: {modelStatus.vram_allocated_mb ?? 0} MiB
                </p>
              </div>
            </div>

            <div className="compact-card">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
                <div>
                  <div className="kicker">Local Checkpoints</div>
                  <h3 style={{ margin: 0 }}>PyTorch Hot-Swap ({models.length})</h3>
                </div>
                {modelStatus.loaded && (
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    disabled={busyModelPath === "__unload__"}
                    onClick={handleUnloadModel}
                  >
                    Unload VRAM
                  </button>
                )}
              </div>
              <div className="admin-list">
                {models.length === 0 ? (
                  <div className="notice">No local checkpoints discovered.</div>
                ) : (
                  models.map((m) => (
                    <div key={m.rel_path || m.id} className="admin-row">
                      <div className="admin-row-main">
                        <div className="admin-row-title">{m.id}</div>
                        <div className="admin-row-meta">
                          <span className="badge">{m.size_mb} MB</span>
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>{m.rel_path}</span>
                          {m.active && <span className="badge up">ACTIVE</span>}
                        </div>
                      </div>
                      <div className="admin-row-actions">
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={m.active || busyModelPath === m.path}
                          onClick={() => handleLoadModel(m.path)}
                        >
                          {m.active ? "Loaded" : busyModelPath === m.path ? "Loading…" : "Load"}
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {/* ==================== TAB 3: ADVANCED (ADMIN-ONLY TRAINING DASHBOARD) ==================== */}
        {tab === "advanced" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className="section-head section-head-stack">
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="badge">Training Dashboard</span>
                <span className="badge">Single-GPU Guard Active</span>
              </div>
              <h2>Training</h2>
              <p style={{ marginBottom: 0 }}>
                A short, focused view of the current training path: the completed base,
                the one recommended next run, and the next step after that. Tiny Shakespeare
                and TinyStories remain as completed foundations; long-context and sparse-MoE
                research tracks stay in the runbook below, not in this main list.
              </p>
            </div>

            {/* Simplified 3-item Training Dashboard */}
            <div id="simplified-training-list" className="compact-card" data-training-dashboard="1">
              <div className="kicker">Training · Current Path</div>
              {!simplified && (
                <p style={{ fontSize: 13, color: "var(--fg-secondary)", margin: "8px 0 0" }}>
                  Loading training state…
                </p>
              )}
              {simplified && (
                <div className="admin-list" style={{ marginTop: 10 }}>
                  {simplified.items.map((it) => {
                    const stateLabel = {
                      complete: "COMPLETE",
                      not_started: "NOT STARTED",
                      running: "RUNNING",
                      blocked: "BLOCKED",
                      future: "FUTURE STEP",
                      missing: "MISSING ON DISK",
                    }[it.state] || it.state.toUpperCase();
                    const stateCls =
                      it.state === "complete"
                        ? "up"
                        : it.state === "running"
                        ? "up"
                        : it.state === "blocked" || it.state === "missing"
                        ? "err"
                        : "";
                    return (
                      <div
                        key={it.id}
                        className="admin-row"
                        data-training-item={it.id}
                        data-training-state={it.state}
                      >
                        <div className="admin-row-main">
                          <div className="admin-row-title">{it.name}</div>
                          <div className="admin-row-meta">
                            <span className={`badge ${stateCls}`}>{stateLabel}</span>
                            {it.subtitle && <span className="badge">{it.subtitle}</span>}
                            {it.id === "train_symon_chat" && it.target_steps && (
                              <span className="badge">{it.target_steps.toLocaleString()} steps</span>
                            )}
                          </div>
                          <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                            {it.summary}
                          </p>
                          {it.id === "fineweb_36k_base" && it.artifacts && (
                            <div className="admin-row-meta" style={{ marginTop: 6 }}>
                              {it.artifacts.checkpoint && (
                                <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                                  checkpoint: {it.artifacts.checkpoint.split("/").slice(-4).join("/")}
                                </span>
                              )}
                              {it.artifacts.receipt && (
                                <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                                  · receipt: {it.artifacts.receipt.split("/").pop()}
                                </span>
                              )}
                            </div>
                          )}
                          {it.id === "train_symon_chat" && it.blocked_reason && (
                            <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--fg-tertiary)" }}>
                              {it.blocked_reason}
                            </p>
                          )}
                          {it.id === "train_symon_chat" && it.latest_run && it.state === "complete" && (
                            <div className="admin-row-meta" style={{ marginTop: 6 }}>
                              <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                                last full run: {String(it.latest_run.run_dir).split("/").slice(-2).join("/")}
                              </span>
                            </div>
                          )}
                        </div>
                        <div className="admin-row-actions">
                          {it.runnable && it.job && it.state !== "running" && it.state !== "blocked" && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={busyJobId === it.job.id}
                              onClick={() => handleStartJob(it.job, false)}
                              data-training-action="start"
                            >
                              {busyJobId === it.job.id ? "Starting…" : it.state === "complete" ? "Run again" : "Start 4,000-step run"}
                            </button>
                          )}
                          {it.state === "running" && (
                            <span className="badge up">In progress</span>
                          )}
                          {!it.runnable && (
                            <span className="badge">not runnable from here</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
              {simplified && (
                <p style={{ margin: "10px 0 0", fontSize: 12, color: "var(--fg-tertiary)" }}>
                  {simplified.runbook_note}
                </p>
              )}
            </div>

            {/* Live Active Run Monitor (when a job is running or selected) */}
            {(activeRunId || liveM.step) && (
              <div className="compact-card">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                  <div>
                    <div className="kicker">Active / Latest Run Telemetry</div>
                    <h3 style={{ margin: 0 }}>
                      {liveM.step ? `Step ${liveM.step}/${liveM.max_steps} (${liveM.progress_pct}%)` : activeRunId}
                    </h3>
                  </div>
                  {activeRunId && (
                    <button type="button" className="btn btn-sm btn-danger" onClick={() => handleStopJob(activeRunId)}>
                      Stop (SIGINT)
                    </button>
                  )}
                </div>
                {liveM.loss !== null && liveM.loss !== undefined && (
                  <div className="admin-row-meta" style={{ marginBottom: 8 }}>
                    <span className="badge">loss {liveM.loss}</span>
                    <span className="badge">lr {liveM.lr}</span>
                    <span className="badge">{liveM.tok_per_sec} tok/s</span>
                    <span className="badge">VRAM {liveM.vram_peak_gb}/{liveM.vram_reserved_gb} GB</span>
                    {liveM.eta && <span className="badge">ETA {liveM.eta}</span>}
                  </div>
                )}
                {runLog && <pre ref={logRef} className="eval-reply-pre" style={{ maxHeight: 240 }}>{runLog}</pre>}
              </div>
            )}

            {/* Runbook — every job in the catalog. Collapsed by default so the
                 main list stays focused on the current training path; these are
                 the same scripts on disk, kept here for lookup and ad-hoc runs. */}
            <details className="compact-card" data-runbook-catalog="1">
              <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 14 }}>
                Runbook — every job in the catalog
              </summary>
              <p style={{ margin: "8px 0 4px", fontSize: 12, color: "var(--fg-tertiary)" }}>
                Tiny Shakespeare, TinyStories, smoke runs, long-context and sparse-MoE research
                tracks live here. Launchers, code, checkpoints and receipts remain on disk unchanged.
              </p>

            {/* Runnable Curated Jobs Grouped Cleanly */}
            {Object.entries(JOB_GROUP_LABELS).map(([catKey, label]) => {
              const items = groupedCatalog[catKey] || [];
              if (!items.length) return null;
              return (
                <details key={catKey} className="compact-card" open={catKey === "verify"}>
                  <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 14 }}>
                    {label} ({items.length})
                  </summary>
                  <div className="admin-list" style={{ marginTop: 12 }}>
                    {items.map((job) => (
                      <div key={job.id} className="admin-row">
                        <div className="admin-row-main">
                          <div className="admin-row-title">{job.name}</div>
                          <div className="admin-row-meta">
                            <span className="badge">{job.est_time}</span>
                            {job.uses_gpu && <span className="badge">GPU</span>}
                            {job.long_run && <span className="badge">Requires Confirm</span>}
                          </div>
                          <p style={{ margin: 0, fontSize: 12.5, color: "var(--fg-secondary)" }}>{job.description}</p>
                        </div>
                        <div className="admin-row-actions">
                          <button
                            type="button"
                            className={`btn btn-sm ${job.long_run ? "" : "btn-primary"}`}
                            disabled={busyJobId === job.id}
                            onClick={() => handleStartJob(job, false)}
                          >
                            {busyJobId === job.id ? "Starting…" : "Run"}
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </details>
              );
            })}

              {/* Planned / Unfinished Tracks — Explicitly NOT Runnable */}
              <details className="compact-card">
                <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 14 }}>
                  Planned Roadmap Tracks — Not Runnable ({(readiness?.planned_tracks || []).length})
                </summary>
                <div className="admin-list" style={{ marginTop: 12 }}>
                  {(readiness?.planned_tracks || []).map((tr) => (
                    <div key={tr.id} className="admin-row" data-planned-track={tr.id}>
                      <div className="admin-row-main">
                        <div className="admin-row-title">{tr.name}</div>
                        <div className="admin-row-meta">
                          <span className="badge">PLANNED · NOT RUNNABLE</span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </details>
            </details>
          </div>
        )}

        {/* ==================== TAB 4: MCP BRIDGE ==================== */}
        {tab === "mcp" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className="section-head section-head-stack">
              <h2>MCP Bridge</h2>
              <p style={{ marginBottom: 0 }}>
                Admin-gated Model Context Protocol server status behind same-origin <span className="mono">/mcp</span>.
              </p>
            </div>
            <div className="compact-card">
              <div className="kicker">Bridge Health</div>
              <h3>{mcpHealth && mcpHealth.status === "ok" ? "Online" : "Status"}</h3>
              <pre className="eval-reply-pre">
                {JSON.stringify(mcpHealth || { status: "checking" }, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </div>

      {/* Long-run explicit confirmation modal */}
      {confirmJob && (
        <div
          className="modal-backdrop open"
          onClick={(e) => {
            if (e.target === e.currentTarget) setConfirmJob(null);
          }}
        >
          <div className="modal-card" style={{ maxWidth: 420 }} role="dialog" aria-label="Confirm long training job">
            <div className="modal-head">
              <div>
                <h2>Confirm Long GPU Run</h2>
                <span className="modal-sub">{confirmJob.name} ({confirmJob.est_time})</span>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setConfirmJob(null)}>
                Cancel
              </button>
            </div>
            <p style={{ fontSize: 13, color: "var(--fg-secondary)", margin: "0 0 14px" }}>
              {confirmJob.description} Launching will unload any loaded PyTorch checkpoint from GPU VRAM first.
            </p>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="btn btn-sm" onClick={() => setConfirmJob(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => handleStartJob(confirmJob, true)}
              >
                Confirm &amp; Start
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

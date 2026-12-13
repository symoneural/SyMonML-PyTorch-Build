import React, { useCallback, useEffect, useMemo, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import TrainingStudio from "../components/TrainingStudio.jsx";
import ModelMonitorView from "../components/ModelMonitorView.jsx";
import { Toolbar } from "../components/TopBar.jsx";
import { IconRefresh } from "../components/Icons.jsx";
import {
  PORTAL_TABS,
  handleLinkClick,
  isAdminUser,
  navigateTo,
} from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";
import OpenMcpAdminSection from "../components/OpenMcpAdminSection.jsx";
import MiningControlSection from "../components/MiningControlSection.jsx";

const TAB_TITLES = {
  readiness: "Commercial Readiness",
  system: "System & Models",
  advanced: "Training Monitor",
  model: "Model Monitor",
  mcp: "MCP Architecture",
  engineering: "Engineering Platform",
};

const GATE_TONES = {
  pass: { cls: "up", label: "PASS" },
  blocked: { cls: "err", label: "BLOCKING" },
  review_required: { cls: "warn", label: "REVIEW REQUIRED" },
  pending: { cls: "warn", label: "PENDING" },
};

export default function PortalPage({ activeTab = "readiness", modelId = "", isTrainingEntry = false }) {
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
  const [mcpArch, setMcpArch] = useState(null);
  const [engOverview, setEngOverview] = useState(null);
  const [miningOverview, setMiningOverview] = useState(null);
  const [apiArch, setApiArch] = useState(null);
  const [apiProbes, setApiProbes] = useState({});
  const [probingClient, setProbingClient] = useState("");
  const [selectedTaskId, setSelectedTaskId] = useState("greeting_hello");
  const [simplified, setSimplified] = useState(null);

  // Read-only active run selector state
  const [activeRunId, setActiveRunId] = useState("");
  const [runLog, setRunLog] = useState("");
  const [busyModelPath, setBusyModelPath] = useState("");

  const tab = TAB_TITLES[activeTab] ? activeTab : "readiness";

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [rRes, oRes, mRes, modRes, sRes, archRes, apiRes, engRes, miningRes] = await Promise.all([
        reqJson("/api/admin/readiness"),
        reqJson("/api/training/overview").catch(() => null),
        reqJson("/api/training/metrics").catch(() => null),
        reqJson("/v1/models").catch(() => ({ data: [] })),
        reqJson("/api/training/simplified").catch(() => null),
        reqJson("/api/mcp/architecture").catch(() => null),
        reqJson("/api/apis/architecture").catch(() => null),
        reqJson("/api/admin/engineering/overview").catch(() => null),
        reqJson("/api/admin/mining/overview").catch(() => null),
      ]);
      setReadiness(rRes);
      if (oRes) {
        setOverview(oRes);
        const jobs = oRes.jobs || [];
        const running = jobs.find((j) => j.status === "running" || j.status === "stopping");
        const target = running || jobs[0];
        if (target) setActiveRunId((prev) => prev || target.run_id);
      }
      if (mRes) setMetrics(mRes);
      setModels(modRes?.data || []);
      if (sRes) setSimplified(sRes);
      if (archRes) setMcpArch(archRes);
      if (apiRes) setApiArch(apiRes);
      if (engRes) setEngOverview(engRes);
      if (typeof miningRes !== "undefined" && miningRes) setMiningOverview(miningRes);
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

  // Poll live metrics & logs on Advanced/System tabs
  useEffect(() => {
    if (!isAdminUser(user) || (tab !== "advanced" && tab !== "system")) return undefined;
    let alive = true;
    const tick = async () => {
      try {
        const reqs = [reqJson("/api/training/metrics")];
        if (activeRunId) {
          reqs.push(reqJson(`/api/training/jobs/${encodeURIComponent(activeRunId)}/logs?tail=160`));
        }
        const [mRes, lRes] = await Promise.all(reqs);
        if (!alive) return;
        setMetrics(mRes);
        if (lRes) setRunLog(lRes.text || "");
      } catch {
        // transient poll error
      }
    };
    tick();
    const timer = setInterval(tick, activeRunId ? 2500 : 5000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [activeRunId, tab, user]);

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

  async function handleProbeApiInput(clientId) {
    setProbingClient(clientId);
    try {
      const res = await reqJson(`/api/inputs/${encodeURIComponent(clientId)}/probe`, { method: "POST" });
      setApiProbes((prev) => ({ ...prev, [clientId]: res }));
    } catch (err) {
      setApiProbes((prev) => ({ ...prev, [clientId]: { ok: false, error: err.message } }));
    } finally {
      setProbingClient("");
    }
  }

  const candidates = readiness?.evaluation?.candidates || [];
  const tasks = useMemo(() => {
    const first = candidates[0]?.results || [];
    return first.map((r) => ({ id: r.task_id, label: r.label, prompt: r.prompt_summary, category: r.category }));
  }, [candidates]);

  const activeNavId = isTrainingEntry ? "training" : "portal";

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
      subtitle={
        user
          ? `${user.email} · ${
              readiness?.release_status === "hold"
                ? "Release Gate: HOLD"
                : readiness?.release_status === "commissioned"
                ? "Commissioned: Symon 27B"
                : "Portal"
            }`
          : ""
      }
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={
        <SiteDrawerNav user={user} showAdminNav activeId={activeNavId} onNavigate={() => setDrawerOpen(false)} />
      }
      sidebarFooter={<DrawerSessionFooter user={user} onLogout={handleLogout} />}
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
                  <span className={`status-dot ${readiness?.release_status === "commissioned" ? "ok" : "warn"}`} />
                  <span>
                    {readiness?.release_status === "commissioned"
                      ? "Release Gate: COMMISSIONED"
                      : "Release Gate: HOLD"}
                  </span>
                </span>
              </div>
              <h2>Commercial Readiness</h2>
            </div>

            {/* Step 1: Evaluated Candidates */}
            <section className="compact-card" aria-label="Evaluated candidates">
              <div className="kicker">Step 1 · Model Evaluation</div>
              <h3>Symon 27B Held-Out Suite</h3>
              {readiness?.evaluation?.verdict?.summary && (
                <div className="notice" style={{ marginTop: 8, marginBottom: 12 }}>
                  <strong>Verdict ({readiness.evaluation.verdict.any_candidate_passes_commercial_chat ? "READY" : "HOLD"}):</strong>{" "}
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
                      <div className="admin-row-title">Symon 27B Target</div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)", overflowWrap: "anywhere" }}>
                        Params: 27B · IQ4_XS · Live Context:{" "}
                        {readiness?.active_chat?.context_window
                          ? `${Number(readiness.active_chat.context_window).toLocaleString()} tok`
                          : "8,192 tok"}<br />
                        Target: {readiness.recommended_next_action.spec?.target_artifact || `${readiness.recommended_next_action.spec?.gen_tok_per_s || "51.55"} tok/s · ${readiness.recommended_next_action.spec?.serving_vram_mib || 14084} MiB VRAM`}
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
                <h3>{gpu.gpu_name || "Checking…"}</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  VRAM: {gpu.vram_used_mb ?? "—"} / {gpu.vram_total_mb ?? "—"} MiB · Util: {gpu.gpu_util_pct ?? "—"}% · {gpu.temp_c ?? "—"}°C
                </p>
              </div>
              <div className="compact-card">
                <div className="kicker">Host</div>
                <h3>CPU &amp; Memory</h3>
                <p className="mono" style={{ marginBottom: 0, fontSize: 12 }}>
                  CPU: {host.cpu_load_pct ?? "—"}% · RAM: {host.ram_used_gb ?? "—"} / {host.ram_total_gb ?? "—"} GB · Disk Free: {host.disk_free_gb ?? "—"} GB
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

        {/* ==================== TAB 3: ADVANCED (MONITORING-ONLY TRAINING STUDIO) ==================== */}
        {tab === "advanced" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className="section-head section-head-stack">
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="badge">Monitoring Only</span>
                <span className="badge up">
                  {(overview?.models?.length || 20)} Models · {(overview?.engines?.length || 6)} Engines
                </span>
              </div>
              <h2>Training Monitor</h2>
              <p style={{ marginBottom: 0 }}>
                Read-only monitoring organized around <span className="mono">training/registry.json</span> and <span className="mono">training/symon-*/</span>.
                Click any model to open its dedicated live hardware &amp; training monitor; start jobs from terminal using <span className="mono">scripts/&lt;model&gt;/</span>.
              </p>
            </div>

            <TrainingStudio
              overview={overview}
              metrics={metrics}
              simplified={simplified}
              plannedTracks={readiness?.planned_tracks || []}
              jobs={overview?.jobs || []}
              activeRunId={activeRunId}
              onSelectRunId={setActiveRunId}
              runLog={runLog}
              showSimplified
            />
          </div>
        )}

        {/* ==================== DEDICATED PER-MODEL MONITOR PAGE ==================== */}
        {tab === "model" && (
          <ModelMonitorView
            modelId={
              modelId ||
              overview?.active_training_model_id ||
              liveM?.active_training_model_id ||
              (overview?.models || []).find((m) => m.is_training)?.id ||
              "symon-27b"
            }
            allModels={overview?.models || []}
            activeTrainingModelId={
              overview?.active_training_model_id ||
              liveM?.active_training_model_id ||
              ""
            }
          />
        )}

        {/* ==================== TAB 4: MCP ARCHITECTURE (INPUTS VS OUTPUTS) ==================== */}
        {tab === "mcp" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <OpenMcpAdminSection
              initialRegistry={mcpArch?.open_mcp || null}
              onRegistryChange={(reg) => setMcpArch((prev) => ({ ...(prev || {}), open_mcp: reg }))}
            />
            <div className="section-head section-head-stack">
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="badge">MCP Inputs (Client)</span>
                <span className="badge up">MCP Outputs (Server)</span>
              </div>
              <h2>MCP Architecture (Inputs vs. Outputs)</h2>
              <p style={{ marginBottom: 0 }}>
                Inbound upstream MCP connectors consumed by Symon (<span className="mono">bridges/mcp-inputs/</span>) are kept strictly separated from Symon&apos;s own exported MCP server (<span className="mono">bridges/mcp-outputs/</span> on port <span className="mono">9300</span>).
              </p>
            </div>

            <div className="compact-card" data-mcp-inputs="1">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">MCP Inputs · {mcpArch?.inputs?.directory || "bridges/mcp-inputs/"}</div>
                  <h3 style={{ margin: 0 }}>Symon as MCP Client (Upstream Tools Consumed)</h3>
                </div>
                <span className="badge">Read-Only Grounded</span>
              </div>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {(mcpArch?.inputs?.connectors || []).map((c) => (
                  <div key={c.id} className="admin-row">
                    <div className="admin-row-main">
                      <div className="admin-row-title">{c.label || c.id}</div>
                      <div className="admin-row-meta">
                        <span className={`badge ${c.state === "connected" ? "up" : ""}`}>{c.state}</span>
                        {c.reference_endpoint && (
                          <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>{c.reference_endpoint}</span>
                        )}
                      </div>
                      <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>{c.detail}</p>
                    </div>
                  </div>
                ))}
                {(mcpArch?.inputs?.catalog || []).map((cl) => (
                  <div key={`cat-${cl.id}`} className="admin-row" style={{ padding: "8px 10px" }}>
                    <div className="admin-row-main">
                      <div className="admin-row-title">{cl.name} <span className="mono" style={{ fontSize: 11.5 }}>({cl.id})</span></div>
                      <div className="admin-row-meta">
                        <span className="badge">{cl.transport}</span>
                        <span className="badge">reserved port {cl.reserved_bridge_port}</span>
                        {cl.read_only && <span className="badge">read-only</span>}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="compact-card" data-mcp-outputs="1">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">MCP Outputs · {mcpArch?.outputs?.directory || "bridges/mcp-outputs/"}</div>
                  <h3 style={{ margin: 0 }}>Symon as MCP Server (Exported Tools on :{mcpArch?.outputs?.port || 9300})</h3>
                </div>
                <span className={`badge ${mcpHealth?.status === "ok" ? "up" : "err"}`}>
                  {(mcpHealth?.status || "unknown").toUpperCase()}
                </span>
              </div>
              {(mcpArch?.outputs?.tools || []).length > 0 && (
                <div className="admin-list" style={{ marginTop: 10 }}>
                  {mcpArch.outputs.tools.map((t) => (
                    <div key={t.name} className="admin-row" style={{ padding: "8px 10px" }}>
                      <div className="admin-row-main">
                        <div className="admin-row-title mono" style={{ fontSize: 13 }}>{t.name}</div>
                        <p style={{ margin: "2px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>{t.description}</p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <details style={{ marginTop: 10 }}>
                <summary style={{ cursor: "pointer", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                  Raw Bridge Health (/mcp/health)
                </summary>
                <pre className="eval-reply-pre" style={{ marginTop: 8 }}>
                  {JSON.stringify(mcpHealth || { status: "checking" }, null, 2)}
                </pre>
              </details>
            </div>

            <div className="section-head section-head-stack" style={{ marginTop: 8 }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="badge">API Inputs (Client)</span>
                <span className="badge up">API Outputs (Server)</span>
              </div>
              <h2>HTTP API Architecture (Inputs vs. Outputs)</h2>
              <p style={{ marginBottom: 0 }}>
                External HTTP APIs Symon consumes as a client (<span className="mono">engine/api/inputs/</span>) vs. Symon&apos;s own served REST endpoints (<span className="mono">engine/api/outputs/</span> on port <span className="mono">9100</span>).
              </p>
            </div>

            <div className="compact-card" data-api-inputs="1">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">API Inputs · {apiArch?.inputs?.directory || "engine/api/inputs/"}</div>
                  <h3 style={{ margin: 0 }}>Symon as HTTP API Client (Upstream APIs)</h3>
                </div>
                <span className="badge">Env Keys Never Exposed</span>
              </div>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {(apiArch?.inputs?.clients || []).map((cl) => {
                  const pr = apiProbes[cl.id];
                  return (
                    <div key={cl.id} className="admin-row">
                      <div className="admin-row-main">
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <div className="admin-row-title">{cl.name} <span className="mono" style={{ fontSize: 11.5 }}>({cl.id})</span></div>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={probingClient === cl.id}
                            onClick={() => handleProbeApiInput(cl.id)}
                          >
                            {probingClient === cl.id ? "Testing..." : "Test Live Route"}
                          </button>
                        </div>
                        <div className="admin-row-meta">
                          <span className={`badge ${cl.state === "configured" || cl.state === "ready_public" ? "up" : ""}`}>{cl.state}</span>
                          {cl.env_var && <span className="badge mono">{cl.env_var}</span>}
                          {cl.read_only && <span className="badge">read-only</span>}
                          <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>{cl.base_url}</span>
                        </div>
                        <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>{cl.description}</p>
                        {pr && (
                          <div style={{ marginTop: 6 }}>
                            <span className={`badge ${pr.ok ? "up" : "err"}`}>
                              {pr.ok ? `LIVE OK (${pr.latency_ms}ms)` : `PROBE FAILED (${pr.error || "error"})`}
                            </span>
                            {pr.preview && (
                              <pre className="eval-reply-pre" style={{ marginTop: 6, maxHeight: 110 }}>
                                {JSON.stringify(pr.preview, null, 2)}
                              </pre>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="compact-card" data-api-outputs="1">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">API Outputs · {apiArch?.outputs?.directory || "engine/api/outputs/"}</div>
                  <h3 style={{ margin: 0 }}>Symon as HTTP API Server (Port {apiArch?.outputs?.port || 9100})</h3>
                </div>
                <span className="badge up">ONLINE</span>
              </div>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {(apiArch?.outputs?.groups || []).map((grp) => (
                  <div key={grp.id} className="admin-row" style={{ padding: "8px 10px" }}>
                    <div className="admin-row-main">
                      <div className="admin-row-title">{grp.name}</div>
                      <div className="admin-row-meta">
                        <span className="badge">{grp.auth}</span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                          {(grp.endpoints || []).join(" · ")}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* ==================== TAB 5: ENGINEERING PLATFORM CONTROL PLANE ==================== */}
        {tab === "engineering" && (
          <div data-portal-view="engineering" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className="section-head section-head-stack">
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                <span className="badge up">{engOverview?.capabilities?.total || 0} Capabilities</span>
                <span className="badge">{engOverview?.agents?.count || 0} Agents</span>
                <span className="badge">{engOverview?.skills?.count || 0} Skills</span>
                <span className="badge">{engOverview?.app_factory?.archetypes || 0} Factory Archetypes</span>
              </div>
              <h2>SymonStack Engineering Platform</h2>
              <p style={{ marginBottom: 0 }}>
                Read-only internal engineering inventory (<span className="mono">docs/CAPABILITY-REGISTRY.json</span>, App Factory pilots, signed mobile artifacts, and SymonCloud storage). Strictly separated from customer Open MCP &amp; live billing.
              </p>
            </div>

            <div className="compact-card">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">Authorization Matrix (Classes A–E)</div>
                  <h3 style={{ margin: 0 }}>Capabilities &amp; Separation Guard</h3>
                </div>
                <span className="badge up">AUTO-PUBLISH OFF</span>
              </div>
              <div className="admin-row-meta" style={{ marginTop: 10 }}>
                {Object.entries(engOverview?.capabilities?.counts_by_class || {}).map(([cls, cnt]) => (
                  <span key={cls} className="badge">Class {cls}: {cnt}</span>
                ))}
                <span className="badge">/home Free: {engOverview?.storage?.home_free_gb ?? "?"} GiB</span>
                <span className="badge">
                  Live MinIO: {engOverview?.storage?.storage_overview?.minio_bucket?.object_count ?? "?"} objs ({engOverview?.storage?.storage_overview?.minio_bucket?.total_gib ?? "?"} GiB)
                </span>
                {engOverview?.storage?.storage_overview?.minio_bucket?.stranded_precutover_store?.exists && (
                  <span className="badge">
                    Pre-Cutover Backup: {engOverview.storage.storage_overview.minio_bucket.stranded_precutover_store.xl_meta_objects} objs ({engOverview.storage.storage_overview.minio_bucket.stranded_precutover_store.total_gib} GiB)
                  </span>
                )}
                <span className="badge">
                  Unsynced Weights: {engOverview?.storage?.storage_overview?.unsynchronized_artifacts?.training_weights?.not_in_live_minio_count ?? "?"}
                </span>
                <span className="badge">
                  WAL Backups: {engOverview?.storage?.storage_overview?.backups?.snapshot_count ?? 0}
                </span>
                <span className="badge">SymonCloud 30 TB Catalog: {engOverview?.storage?.symoncloud_catalog_count ?? 0}</span>
              </div>
            </div>

            <div className="compact-card">
              <div className="ts-card-head">
                <div>
                  <div className="kicker">Mobile &amp; App Factory Artifacts</div>
                  <h3 style={{ margin: 0 }}>Staged Signed IPAs &amp; Model Registry ({engOverview?.models?.registry_tracks || 0} Tracks)</h3>
                </div>
                <span className="badge">Baseline: {engOverview?.models?.production_baseline || "symon-27b"}</span>
              </div>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {(engOverview?.storage?.signed_ipas || []).map((ipa) => (
                  <div key={ipa.name} className="admin-row" style={{ padding: "8px 10px" }}>
                    <div className="admin-row-main">
                      <div className="admin-row-title mono">{ipa.name}</div>
                      <div className="admin-row-meta">
                        <span className="badge">{`${(Number(ipa.bytes || 0) / (1024 ** 2)).toFixed(2)} MiB`}</span>
                        <span className="badge up">Signed Offline IPA</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {engOverview?.apple_app_factory && (
              <div className="compact-card" data-app-factory="1">
                <div className="ts-card-head">
                  <div>
                    <div className="kicker">Continuous Apple App Factory (30-Min Loop)</div>
                    <h3 style={{ margin: 0 }}>
                      Completed: {engOverview.apple_app_factory?.counts?.completed ?? 0} · Queued: {engOverview.apple_app_factory?.counts?.queued ?? 0}
                    </h3>
                  </div>
                  <span className={`badge ${engOverview.apple_app_factory?.timer?.timer_active === "active" ? "up" : ""}`}>
                    Timer: {engOverview.apple_app_factory?.timer?.timer_active || "unknown"}
                  </span>
                </div>
                <div className="admin-list" style={{ marginTop: 10 }}>
                  {(engOverview.apple_app_factory?.apps || []).map((app) => (
                    <div key={app.id} className="admin-row" style={{ padding: "8px 10px" }}>
                      <div className="admin-row-main">
                        <div className="admin-row-title">
                          {app.name} <span className="mono" style={{ fontSize: 11.5 }}>({app.bundle_id})</span>
                        </div>
                        <div className="admin-row-meta">
                          <span className={`badge ${app.status === "completed" ? "up" : ""}`}>{app.status}</span>
                          {app.signing_status && <span className="badge">{app.signing_status}</span>}
                          {app.test_summary && <span className="badge">{app.test_summary}</span>}
                        </div>
                        <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                          {app.monetization} — {app.remaining_work}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <MiningControlSection
              miningOverview={miningOverview}
              onNotice={setNotice}
              onRefresh={async (tariffVal) => {
                const m = await reqJson(`/api/admin/mining/overview?electricity_kwh=${encodeURIComponent(tariffVal)}`).catch(() => null);
                if (m) setMiningOverview(m);
              }}
            />
          </div>
        )}
      </div>
    </AppShell>
  );
}

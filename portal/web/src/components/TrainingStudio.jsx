import React, { useMemo, useState } from "react";
import { handleLinkClick } from "../nav/destinations.js";

export const STAGE_META = [
  { id: "all", label: "All Stages" },
  { id: "verify", label: "Preflight & Verify" },
  { id: "pretrain", label: "Pretrain (Base)" },
  { id: "sft", label: "Chat SFT & Pipelines" },
  { id: "export", label: "Deploy & Export" },
  { id: "storage", label: "MinIO Sync" },
  { id: "labs", label: "Labs & Foundations" },
];

const JOB_GROUP_LABELS = {
  verify: "Verification & Preflight",
  export: "Exports & Docs",
  storage: "MinIO Sync",
  train_short: "Short Smoke Runs",
  train_long: "Long GPU Pipelines",
};

function fmtNum(val, digits = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function LossSparkline({ history = [], evals = [] }) {
  if (!history.length && !evals.length) return null;
  const pts = history.slice(-60);
  if (pts.length < 2) return null;
  const vals = pts.map((p) => Number(p.loss)).filter((n) => !Number.isNaN(n));
  const evalVals = evals.map((e) => Number(e.val_loss)).filter((n) => !Number.isNaN(n));
  const allVals = [...vals, ...evalVals];
  if (!allVals.length) return null;
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const span = Math.max(maxV - minV, 0.05);
  const w = 320;
  const h = 64;
  const toX = (i) => (pts.length <= 1 ? 0 : (i / (pts.length - 1)) * w);
  const toY = (v) => h - 6 - ((v - minV) / span) * (h - 12);
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.loss).toFixed(1)}`).join(" ");

  return (
    <div className="ts-sparkline-wrap" aria-label="Training loss curve">
      <div className="ts-sparkline-head">
        <span>Loss Trend ({pts.length} logged points)</span>
        <span className="mono">
          min {minV.toFixed(3)} · max {maxV.toFixed(3)}
        </span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} className="ts-sparkline" preserveAspectRatio="none">
        <path d={d} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </div>
  );
}

/**
 * Monitoring-Only Model-First Training Workspace shared by:
 *  - /portal/advanced/
 *  - /administration/training/
 *
 * Launch/execution stays CLI/systemd-driven (`scripts/<model>/` + `docs/<model>.md`).
 * This UI displays live telemetry, hardware specs, model status, and per-model monitor links.
 */
export default function TrainingStudio({
  overview,
  metrics,
  simplified,
  plannedTracks = [],
  jobs = [],
  activeRunId = "",
  onSelectRunId,
  runLog = "",
  showSimplified = true,
  defaultRunbookOpen = false,
  showAdminActivationLink = true,
}) {
  const catalog = overview?.catalog || [];
  const models = overview?.models || [];
  const engines = overview?.engines || [];
  const datasets = overview?.datasets || [];
  const tracks = overview?.tracks || [];
  const liveOsTrainers = overview?.live_os_trainers || [];
  const gpuMode = overview?.gpu_compute_mode || {};

  const gpu = metrics?.gpu || overview?.gpu || {};
  const host = metrics?.host || overview?.host || {};
  const cpp = metrics?.cpp || overview?.cpp || {};
  const modelStatus = metrics?.model || overview?.model || {};

  const activeWrapper = metrics?.live_metrics || overview?.live_metrics || null;
  const liveJob = activeWrapper?.job || null;
  const liveStats = activeWrapper?.metrics || (activeWrapper && activeWrapper.step !== undefined ? activeWrapper : {});

  const [selectedModelId, setSelectedModelId] = useState("");
  const [userPickedModel, setUserPickedModel] = useState(false);
  const [selectedStage, setSelectedStage] = useState("all");
  const [lineupFilter, setLineupFilter] = useState("all");

  const activeTrainingId =
    activeWrapper?.active_training_model_id ||
    overview?.active_training_model_id ||
    liveJob?.model_id ||
    liveJob?.job_id ||
    models.find((m) => m.is_training)?.id ||
    "symon-322m-instruct";
  const effectiveSelectedModelId = userPickedModel && selectedModelId ? selectedModelId : activeTrainingId;

  const lineupCounts = useMemo(() => {
    const c = { all: models.length, llm: 0, imager: 0, vision: 0 };
    for (const m of models) {
      const lu = m.lineup || "llm";
      c[lu] = (c[lu] || 0) + 1;
    }
    return c;
  }, [models]);

  const filteredModels = useMemo(() => {
    if (lineupFilter === "all") return models;
    return models.filter((m) => (m.lineup || "llm") === lineupFilter);
  }, [models, lineupFilter]);

  const selectedModel = useMemo(
    () =>
      filteredModels.find((m) => m.id === effectiveSelectedModelId) ||
      models.find((m) => m.id === effectiveSelectedModelId) ||
      filteredModels[0] ||
      models.find((m) => m.is_training) ||
      models.find((m) => m.status === "active_local") ||
      models[0] ||
      null,
    [filteredModels, models, effectiveSelectedModelId],
  );

  const stageCounts = useMemo(() => {
    const counts = { all: 0 };
    for (const item of catalog) {
      if (selectedModel && item.model_id && item.model_id !== selectedModel.id) continue;
      const st = item.stage || "verify";
      counts[st] = (counts[st] || 0) + 1;
      counts.all += 1;
    }
    return counts;
  }, [catalog, selectedModel]);

  const filteredCatalog = useMemo(() => {
    return catalog.filter((item) => {
      if (selectedModel && item.model_id && item.model_id !== selectedModel.id) return false;
      if (selectedStage !== "all" && (item.stage || "verify") !== selectedStage) return false;
      return true;
    });
  }, [catalog, selectedModel, selectedStage]);

  const groupedRunbook = useMemo(() => {
    const groups = {};
    for (const item of catalog) {
      const cat = item.category || "verify";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(item);
    }
    return groups;
  }, [catalog]);

  const vramUsedPct = gpu.vram_used_pct ?? (gpu.vram_total_mb ? Math.round((gpu.vram_used_mb / gpu.vram_total_mb) * 100) : 0);
  const currentJob = jobs.find((j) => j.run_id === activeRunId) || liveJob || jobs[0] || null;
  const samples = liveStats?.samples || [];
  const effectiveRunLog = runLog || activeWrapper?.log_tail || "";
  const watchdog = activeWrapper?.watchdog || null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* ==================== 1. LIVE COMPUTE & HARDWARE BAR ==================== */}
      <div className="compact-card" data-compute-telemetry="1">
        <div className="ts-card-head">
          <div>
            <div className="kicker">Host &amp; GPU Telemetry (Read-Only Live Feed)</div>
            <h3 style={{ margin: 0 }}>{gpu.gpu_name || "No CUDA GPU detected"}</h3>
          </div>
          <div className="admin-row-meta">
            <span className={`badge ${liveOsTrainers.length > 0 || watchdog?.status === "running" ? "up" : ""}`}>
              {liveOsTrainers.length > 0
                ? `${liveOsTrainers.length} OS Trainer(s) Active`
                : watchdog?.status === "running"
                  ? `Watchdog: ${watchdog.current_stage || "running"}`
                  : "Trainers: Idle"}
            </span>
            {gpuMode.available && (
              <span className={`badge ${gpuMode.summary?.includes("COMPUTE") ? "up" : ""}`}>
                Mode: {gpuMode.summary?.includes("COMPUTE") ? "AMD Headless Compute" : gpuMode.summary?.includes("NORMAL") ? "Dual-Monitor Normal" : (gpuMode.summary || "unknown")}
              </span>
            )}
            <span className={`badge ${cpp.up ? "up" : ""}`}>
              llama-server: {cpp.up ? "ONLINE" : "OFFLINE"}
            </span>
            <span className={`badge ${modelStatus.loaded ? "up" : ""}`}>
              PyTorch: {modelStatus.loaded ? modelStatus.model_id : "Unloaded"}
            </span>
          </div>
        </div>

        <div className="ts-telemetry-grid">
          <div className="ts-stat-tile">
            <div className="ts-stat-label">NVIDIA VRAM</div>
            <div className="ts-stat-value mono">
              {gpu.vram_used_mb !== undefined ? `${Math.round(gpu.vram_used_mb)} / ${Math.round(gpu.vram_total_mb)} MiB` : "—"}
            </div>
            <div className="ts-progress-track" aria-hidden="true">
              <div className="ts-progress-fill" style={{ width: `${Math.min(100, Math.max(0, vramUsedPct || 0))}%` }} />
            </div>
            <div className="ts-stat-sub mono">
              {vramUsedPct ? `${vramUsedPct}% used` : "Idle"} · GPU {fmtNum(gpu.gpu_util_pct, 0)}% · MemIO {fmtNum(gpu.mem_util_pct, 0)}%
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">GPU Thermals &amp; Power</div>
            <div className="ts-stat-value mono">
              {gpu.temp_c !== undefined ? `${fmtNum(gpu.temp_c, 0)}°C` : "—"} · {gpu.power_w !== undefined ? `${fmtNum(gpu.power_w, 0)}/${fmtNum(gpu.power_limit_w, 0)} W` : "—"}
            </div>
            <div className="ts-stat-sub mono">
              SM {gpu.sm_clock_mhz ?? "—"} MHz · Mem {gpu.mem_clock_mhz ?? "—"} MHz · Fan {gpu.fan_pct ?? "—"}%
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">Host CPU &amp; RAM</div>
            <div className="ts-stat-value mono">
              CPU {fmtNum(host.cpu_load_pct, 1)}% · RAM {fmtNum(host.ram_used_gb, 1)} / {fmtNum(host.ram_total_gb, 1)} GB
            </div>
            <div className="ts-stat-sub mono">
              {host.cpu_cores ?? "—"} threads · load1m {host.load_1m ?? "—"} · up {host.uptime_hr ?? "—"}h
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">Driver, CUDA &amp; Disk</div>
            <div className="ts-stat-value mono">
              Free {fmtNum(host.disk_free_gb, 1)} / {fmtNum(host.disk_total_gb, 1)} GB
            </div>
            <div className="ts-stat-sub mono">
              Driver {gpu.driver_version ?? "—"} · CUDA {gpu.cuda_version ?? "—"} · PCIe {gpu.pcie_gen ? `G${gpu.pcie_gen}×${gpu.pcie_width}` : "—"}
            </div>
          </div>
        </div>

        {gpu.nvidia_smi_raw && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 4 }}>Live Hardware Readout · watch -n 2.5 nvidia-smi</div>
            <pre
              className="eval-reply-pre"
              data-nvidia-smi="1"
              style={{ maxHeight: 230, overflowX: "auto", whiteSpace: "pre", fontSize: 11.2, lineHeight: 1.35 }}
            >
              {gpu.nvidia_smi_raw}
            </pre>
          </div>
        )}
      </div>

      {/* ==================== 2. LIVE TRAINING FEED, PIPELINE BLOCKS, SAMPLES & LOGS ==================== */}
      {(jobs.length > 0 || liveOsTrainers.length > 0 || activeRunId || liveStats?.step !== undefined || watchdog) && (
        <div className="compact-card" data-live-monitor="1">
          <div className="ts-card-head">
            <div>
              <div className="kicker">Live Training Feed (Monitoring Only)</div>
              <h3 style={{ margin: 0 }}>
                {liveStats?.step
                  ? `${currentJob?.model_name || currentJob?.job_id || activeTrainingId} · Step ${liveStats.step}/${liveStats.max_steps} (${liveStats.progress_pct}%)`
                  : currentJob
                  ? `${currentJob.name || currentJob.job_id} (${currentJob.status})`
                  : "Active OS Training"}
              </h3>
              {currentJob?.model_id && (
                <div className="mono" style={{ fontSize: 12, color: "var(--fg-tertiary)", marginTop: 2 }}>
                  Active Model: {currentJob.model_name || currentJob.model_id} ({currentJob.model_id})
                  {watchdog?.current_stage ? ` · ${watchdog.current_stage}` : ""}
                </div>
              )}
            </div>
            <div className="admin-row-meta">
              {watchdog?.pipeline && (
                <span className={`badge ${watchdog.status === "running" ? "up" : ""}`}>
                  {watchdog.pipeline} · {watchdog.status}
                </span>
              )}
              {watchdog?.disk_free_gb !== undefined && (
                <span className="badge mono">{watchdog.disk_free_gb} GB free</span>
              )}
              {activeTrainingId && (
                <a
                  href={`/portal/models/${activeTrainingId}/`}
                  className="btn btn-sm btn-primary"
                  onClick={(e) => handleLinkClick(e, `/portal/models/${activeTrainingId}/`, true)}
                >
                  Open {models.find((x) => x.id === activeTrainingId)?.name || activeTrainingId} Monitor →
                </a>
              )}
            </div>
          </div>

          {Array.isArray(watchdog?.stages) && watchdog.stages.length > 0 && (
            <div style={{ marginTop: 10, marginBottom: 12 }}>
              <div className="kicker" style={{ marginBottom: 6 }}>Overnight Pipeline Blocks ({watchdog.stages.length} Stages)</div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
                  gap: 8,
                }}
              >
                {watchdog.stages.map((st, idx) => {
                  const tone = st.status === "completed" || st.status === "running" ? "up" : st.status === "failed" ? "err" : "";
                  return (
                    <div
                      key={st.name || idx}
                      className="ts-stat-tile"
                      style={{
                        padding: "8px 10px",
                        borderColor: st.status === "running" ? "var(--accent)" : undefined,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <span className="mono" style={{ fontSize: 11.5, fontWeight: 600 }}>
                          {idx + 1}. {st.name}
                        </span>
                        <span className={`badge ${tone}`}>{st.status}</span>
                      </div>
                      <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginTop: 4 }}>
                        {st.latest_step ? `step ${st.latest_step}/${st.target_step || "?"}` : st.kind}
                        {st.restarts > 0 ? ` · restarts=${st.restarts}` : ""}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {jobs.length > 0 && onSelectRunId && (
            <div className="filter-strip" style={{ marginTop: 8, marginBottom: 10 }}>
              {jobs.slice(0, 8).map((j) => {
                const selected = (activeRunId || currentJob?.run_id) === j.run_id;
                const badgeCls = j.status === "running" || j.status === "succeeded" ? "up" : j.status === "failed" ? "err" : "";
                return (
                  <button
                    key={j.run_id}
                    type="button"
                    className={`btn btn-sm ${selected ? "btn-primary" : ""}`}
                    onClick={() => onSelectRunId(j.run_id)}
                  >
                    <span>{j.job_id}</span>
                    <span className={`badge ${badgeCls}`}>{j.status}</span>
                  </button>
                );
              })}
            </div>
          )}

          {liveStats?.step !== null && liveStats?.step !== undefined && (
            <div style={{ marginBottom: 10 }}>
              <div className="ts-progress-track" style={{ height: 8, marginBottom: 8 }}>
                <div
                  className="ts-progress-fill"
                  style={{ width: `${Math.min(100, Math.max(0, liveStats.progress_pct || 0))}%` }}
                />
              </div>
              <div className="admin-row-meta">
                {liveStats.stage && <span className="badge">{liveStats.stage}</span>}
                {liveStats.loss !== null && liveStats.loss !== undefined && <span className="badge">loss {liveStats.loss}</span>}
                {liveStats.reward !== null && liveStats.reward !== undefined && (
                  <span className="badge">reward {Number(liveStats.reward).toFixed(2)}</span>
                )}
                {liveStats.val_loss !== null && liveStats.val_loss !== undefined && (
                  <span className="badge up">val_loss {liveStats.val_loss} (ppl {liveStats.ppl})</span>
                )}
                {liveStats.lr && <span className="badge">lr {liveStats.lr}</span>}
                {liveStats.gnorm !== null && liveStats.gnorm !== undefined && <span className="badge">gnorm {liveStats.gnorm}</span>}
                {liveStats.tok_per_sec && <span className="badge">{liveStats.tok_per_sec.toLocaleString()} tok/s</span>}
                {liveStats.sec_per_step && <span className="badge">{liveStats.sec_per_step}s/step</span>}
                {liveStats.vram_peak_gb && (
                  <span className="badge">
                    VRAM {liveStats.vram_peak_gb}
                    {liveStats.vram_reserved_gb ? `/${liveStats.vram_reserved_gb}` : ""} GB
                  </span>
                )}
                {liveStats.eta && <span className="badge">ETA {liveStats.eta}</span>}
              </div>
            </div>
          )}

          <LossSparkline history={liveStats?.loss_history || []} evals={liveStats?.eval_history || []} />

          {samples.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div className="kicker" style={{ marginBottom: 6 }}>Live Sample Model Responses ({samples.length})</div>
              <div className="admin-list" style={{ gap: 6 }}>
                {samples.slice(-3).reverse().map((s, idx) => (
                  <div key={idx} className="ts-sample-card">
                    <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginBottom: 4 }}>
                      step {s.step}
                    </div>
                    <div style={{ fontSize: 12.5, color: "var(--fg-secondary)", whiteSpace: "pre-wrap" }}>
                      {s.text}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {effectiveRunLog && (
            <div style={{ marginTop: 10 }}>
              <div className="kicker" style={{ marginBottom: 4 }}>Live Training Console Tail</div>
              <pre className="eval-reply-pre" style={{ maxHeight: 260, overflowX: "auto" }}>
                {effectiveRunLog}
              </pre>
            </div>
          )}
        </div>
      )}

      {/* ==================== 3. SYMON MODEL CATALOG (LLM + IMAGER + VISION TIERS) ==================== */}
      {models.length > 0 && (
        <div className="compact-card" data-model-catalog="1">
          <div className="ts-card-head">
            <div>
              <div className="kicker">Model-First Workspace · Monitoring-Only</div>
              <h3 style={{ margin: 0 }}>Symon Model Tiers ({models.length} Models · {engines.length || 6} Engines)</h3>
            </div>
            {showAdminActivationLink && (
              <a
                href="/administration/models/"
                className="btn btn-sm"
                onClick={(e) => handleLinkClick(e, "/administration/models/", true)}
              >
                Commissioning Activation →
              </a>
            )}
          </div>

          <div className="filter-strip" style={{ marginTop: 10 }} role="group" aria-label="Filter Symon models by lineup">
            {[
              { id: "all", label: `All (${lineupCounts.all})` },
              { id: "llm", label: `LLM (${lineupCounts.llm})` },
              { id: "imager", label: `Imager (${lineupCounts.imager})` },
              { id: "vision", label: `Vision (${lineupCounts.vision})` },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                className={`btn btn-sm ${lineupFilter === f.id ? "btn-primary" : ""}`}
                onClick={() => setLineupFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="ts-model-strip" role="tablist" aria-label="Symon training models">
            {filteredModels.map((m) => {
              const isSel = selectedModel?.id === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  role="tab"
                  aria-selected={isSel}
                  data-model-id={m.id}
                  className={`ts-model-pill ${isSel ? "active" : ""} ${m.enabled ? "local" : ""}`}
                  onClick={() => {
                    setUserPickedModel(true);
                    setSelectedModelId(m.id);
                    setSelectedStage("all");
                  }}
                >
                  <div className="ts-model-pill-top">
                    <span className="ts-model-pill-name">{m.name}</span>
                    <span className={`badge ${m.is_training ? "up" : m.enabled ? "up" : ""}`}>
                      {m.is_training ? "TRAINING" : m.enabled ? "SERVE ON" : (m.build_wave || "OFF")}
                    </span>
                  </div>
                  <div className="ts-model-pill-meta mono">
                    {m.engine}{m.io_signature ? ` · ${m.io_signature}` : ""}{m.checkpoint_count > 0 ? ` · ${m.checkpoint_count} ckpts` : ""}
                  </div>
                </button>
              );
            })}
          </div>

          {selectedModel && (
            <div className="ts-model-detail" data-selected-model={selectedModel.id}>
              <div className="ts-card-head">
                <div>
                  <div className="admin-row-title" style={{ fontSize: 15 }}>
                    {selectedModel.name}{" "}
                    <span className="mono" style={{ fontSize: 12, color: "var(--fg-tertiary)" }}>
                      ({selectedModel.rel_dir}/)
                    </span>
                  </div>
                  <div className="admin-row-meta" style={{ marginTop: 4 }}>
                    <span className={`badge ${selectedModel.enabled ? "up" : ""}`}>
                      {selectedModel.enabled ? "COMMISSIONED · ENABLED" : "DISABLED IN ADMIN"}
                    </span>
                    <span className={`badge ${selectedModel.is_training ? "up" : ""}`}>
                      {selectedModel.is_training ? "ACTIVE PROCESS DETECTED" : "IDLE"}
                    </span>
                    <span className="badge">engine: {selectedModel.engine}</span>
                    {selectedModel.io_signature && <span className="badge">{selectedModel.io_signature}</span>}
                    {selectedModel.build_wave && <span className="badge">{selectedModel.build_wave}</span>}
                    <span className="badge">{selectedModel.core_type}</span>
                  </div>
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <a
                    href={`/portal/models/${selectedModel.id}/`}
                    className="btn btn-primary btn-sm"
                    onClick={(e) => handleLinkClick(e, `/portal/models/${selectedModel.id}/`, true)}
                  >
                    Open Dedicated Monitor →
                  </a>
                  {selectedModel.closest_reference && (
                    <span className="badge">{selectedModel.closest_reference}</span>
                  )}
                </div>
              </div>

              <div className="ts-spec-grid">
                <div><span className="ts-spec-k">Training Sources:</span> <span>{selectedModel.training_sources}</span></div>
                <div><span className="ts-spec-k">5070 Ti Fit:</span> <span>{selectedModel.serve_fit_5070ti} · {selectedModel.trainability_5070ti}</span></div>
                {selectedModel.held_out_test && (
                  <div><span className="ts-spec-k">Held-Out Gate:</span> <span>{selectedModel.held_out_test}</span></div>
                )}
                {selectedModel.shared_core && (
                  <div><span className="ts-spec-k">Shared Core:</span> <span className="mono">{selectedModel.shared_core}</span></div>
                )}
                <div><span className="ts-spec-k">Setup Guide:</span> <span className="mono">{selectedModel.doc_path || `docs/${selectedModel.id}.md`}</span></div>
                <div><span className="ts-spec-k">Scripts:</span> <span className="mono">{selectedModel.scripts_dir || `scripts/${selectedModel.id}`}/</span></div>
              </div>

              {selectedModel.latest_sft && (
                <div className="notice" style={{ marginTop: 10 }}>
                  <strong>Latest Commercial SFT Candidate ({selectedModel.latest_sft.run_name}):</strong>{" "}
                  status=<span className="mono">{selectedModel.latest_sft.status}</span> ·
                  last_step=<span className="mono">{selectedModel.latest_sft.last_step}</span> ·
                  best_val_loss=<span className="mono">{selectedModel.latest_sft.best_val_loss}</span> (step {selectedModel.latest_sft.best_eval_step})
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ==================== 4. CURRENT RECOMMENDED PATH (READ-ONLY STATUS) ==================== */}
      {showSimplified && (
        <div id="simplified-training-list" className="compact-card" data-training-dashboard="1">
          <div className="kicker">Recommended Path · Symon-322M-Instruct (Read-Only Status)</div>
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
                  it.state === "complete" || it.state === "running"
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
                        {it.id === "train_symon_chat" && it.run_budget_hours && (
                          <span className="badge">{it.run_budget_hours}-hour budget</span>
                        )}
                      </div>
                      <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>
                        {it.summary}
                      </p>
                    </div>
                    <div className="admin-row-actions">
                      <a
                        href="/portal/models/symon-322m-instruct/"
                        className="btn btn-sm"
                        onClick={(e) => handleLinkClick(e, "/portal/models/symon-322m-instruct/", true)}
                      >
                        Monitor →
                      </a>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ==================== 5. STAGE REFERENCE (CLI-DRIVEN, MONITORING ONLY) ==================== */}
      {selectedModel?.runnable && (
        <div className="compact-card" data-stage-launcher="1">
          <div className="ts-card-head">
            <div>
              <div className="kicker">{selectedModel.name} · Stage Catalog (CLI Launch Only)</div>
              <h3 style={{ margin: 0 }}>Organized Stages &amp; Presets ({filteredCatalog.length})</h3>
            </div>
          </div>

          <div className="filter-strip" style={{ marginTop: 10, marginBottom: 12 }} role="tablist" aria-label="Training stages">
            {STAGE_META.filter((st) => st.id === "all" || (stageCounts[st.id] || 0) > 0).map((st) => (
              <button
                key={st.id}
                type="button"
                role="tab"
                aria-selected={selectedStage === st.id}
                className={`btn btn-sm ${selectedStage === st.id ? "btn-primary" : ""}`}
                onClick={() => setSelectedStage(st.id)}
              >
                {st.label} ({stageCounts[st.id] || 0})
              </button>
            ))}
          </div>

          <div className="admin-list">
            {filteredCatalog.map((job) => (
              <div key={job.id} className="admin-row" data-stage-job={job.id}>
                <div className="admin-row-main">
                  <div className="admin-row-title">{job.name}</div>
                  <div className="admin-row-meta">
                    <span className="badge">{job.stage_label || job.stage || job.category}</span>
                    <span className="badge">{job.est_time}</span>
                    {job.uses_gpu && <span className="badge">GPU</span>}
                    <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>{job.id}</span>
                  </div>
                  <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>{job.description}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ==================== 6. DATASETS, CHECKPOINTS & ROADMAP TRACKS ==================== */}
      <details className="compact-card" data-runbook-catalog="1" open={defaultRunbookOpen}>
        <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 14 }}>
          Runbook, Datasets ({datasets.length}) &amp; Checkpoint Scopes ({tracks.length})
        </summary>
        <p style={{ margin: "8px 0 10px", fontSize: 12, color: "var(--fg-tertiary)" }}>
          Read-only catalog of tokenized `.bin` datasets, `checkpoints/`, and planned research tracks. Launch jobs from the terminal using <span className="mono">scripts/&lt;model&gt;/</span>.
        </p>

        {datasets.length > 0 && (
          <div className="compact-card" style={{ marginBottom: 10 }}>
            <div className="kicker">Tokenized Binary Datasets (meta.json)</div>
            <div className="admin-list" style={{ marginTop: 8 }}>
              {datasets.map((ds) => (
                <div key={ds.path} className="admin-row" style={{ padding: "8px 10px" }}>
                  <div className="admin-row-main">
                    <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>{ds.name}</div>
                    <div className="admin-row-meta">
                      <span className="badge">{ds.train_tokens ? `${(ds.train_tokens / 1e6).toFixed(1)}M train tok` : "meta"}</span>
                      <span className="badge">{ds.train_mb} MB train / {ds.val_mb} MB val</span>
                      <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>{ds.path}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {tracks.length > 0 && (
          <div className="compact-card" style={{ marginBottom: 10 }}>
            <div className="kicker">On-Disk Checkpoint Scopes ({tracks.length})</div>
            <div className="admin-list" style={{ marginTop: 8 }}>
              {tracks.map((tr) => (
                <div key={tr.rel_dir} className="admin-row" style={{ padding: "8px 10px" }}>
                  <div className="admin-row-main">
                    <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>{tr.track}</div>
                    <div className="admin-row-meta">
                      <span className="badge">{tr.checkpoints?.length || 0} .pt files</span>
                      {tr.summary?.final_step !== undefined && tr.summary?.final_step !== null && (
                        <span className="badge up">step {tr.summary.final_step}</span>
                      )}
                      {tr.summary?.best_val_loss !== undefined && tr.summary?.best_val_loss !== null && (
                        <span className="badge">val_loss {Number(tr.summary.best_val_loss).toFixed(4)}</span>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {Object.entries(JOB_GROUP_LABELS).map(([catKey, label]) => {
          const items = groupedRunbook[catKey] || [];
          if (!items.length) return null;
          return (
            <details key={catKey} className="compact-card" style={{ marginBottom: 8 }}>
              <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13.5 }}>
                {label} ({items.length})
              </summary>
              <div className="admin-list" style={{ marginTop: 10 }}>
                {items.map((job) => (
                  <div key={job.id} className="admin-row">
                    <div className="admin-row-main">
                      <div className="admin-row-title">{job.name}</div>
                      <div className="admin-row-meta">
                        <span className="badge">{job.est_time}</span>
                        {job.uses_gpu && <span className="badge">GPU</span>}
                        <span className="badge">CLI ONLY</span>
                      </div>
                      <p style={{ margin: 0, fontSize: 12.5, color: "var(--fg-secondary)" }}>{job.description}</p>
                    </div>
                  </div>
                ))}
              </div>
            </details>
          );
        })}

        {plannedTracks.length > 0 && (
          <details className="compact-card">
            <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13.5 }}>
              Planned Roadmap Tracks — Not Runnable ({plannedTracks.length})
            </summary>
            <div className="admin-list" style={{ marginTop: 10 }}>
              {plannedTracks.map((tr) => (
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
        )}
      </details>
    </div>
  );
}

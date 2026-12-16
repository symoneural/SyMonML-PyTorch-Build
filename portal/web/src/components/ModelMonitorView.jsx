import React, { useCallback, useEffect, useState } from "react";
import { handleLinkClick } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

function fmtNum(val, digits = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function fmtDur(sec) {
  const s = Number(sec || 0);
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${h}h ${m}m`;
}

function LossSparkline({ history = [], evals = [] }) {
  const pts = history.slice(-60);
  if (pts.length < 2) return null;
  const vals = pts.map((p) => Number(p.loss)).filter((n) => !Number.isNaN(n));
  const evalVals = evals.map((e) => Number(e.val_loss)).filter((n) => !Number.isNaN(n));
  const allVals = [...vals, ...evalVals];
  if (!allVals.length) return null;
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const span = Math.max(maxV - minV, 0.05);
  const w = 360;
  const h = 72;
  const toX = (i) => (pts.length <= 1 ? 0 : (i / (pts.length - 1)) * w);
  const toY = (v) => h - 8 - ((v - minV) / span) * (h - 16);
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
 * Dedicated Per-Model Read-Only Monitoring Page (/portal/models/<model_id>/).
 * Shows live training process detection, loss/samples/logs, and complete NVIDIA GPU + host specs.
 */
export default function ModelMonitorView({ modelId = "symon-27b", allModels = [], activeTrainingModelId = "" }) {
  const [data, setData] = useState(null);
  const [errMsg, setErrMsg] = useState("");
  const [loading, setLoading] = useState(true);

  const fetchMonitor = useCallback(async () => {
    try {
      const res = await reqJson(`/api/training/models/${encodeURIComponent(modelId)}/monitor?tail=200`);
      setData(res);
      setErrMsg("");
    } catch (err) {
      setErrMsg(err.message || "Failed to load model monitor.");
    } finally {
      setLoading(false);
    }
  }, [modelId]);

  useEffect(() => {
    setLoading(true);
    fetchMonitor();
    const timer = setInterval(fetchMonitor, 2500);
    return () => clearInterval(timer);
  }, [fetchMonitor]);

  const model = data?.model || allModels.find((m) => m.id === modelId) || { id: modelId, name: modelId };
  const gpu = data?.gpu || {};
  const host = data?.host || {};
  const cpp = data?.cpp || {};
  const pyRt = data?.pytorch_runtime || {};
  const gpuMode = data?.gpu_compute_mode || {};
  const metrics = data?.metrics || {};
  const liveProcs = data?.live_processes || [];
  const computeProcs = gpu.compute_processes || [];
  const vramPct = gpu.vram_used_pct ?? (gpu.vram_total_mb ? Math.round((gpu.vram_used_mb / gpu.vram_total_mb) * 100) : 0);
  const wd = data?.watchdog || null;
  const activeTrainingSet = new Set(
    data?.active_training_models || allModels.filter((x) => x.is_training).map((x) => x.id),
  );
  const liveTrainerId =
    data?.active_training_model_id || activeTrainingModelId || [...activeTrainingSet][0] || "";
  const liveTrainerModel = allModels.find((m) => m.id === liveTrainerId);
  const isCurrentTraining = Boolean(data?.is_training || activeTrainingSet.has(modelId));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }} data-model-monitor={modelId}>
      {/* Model Switcher Bar */}
      <div className="compact-card">
        <div className="ts-card-head">
          <div>
            <div className="kicker">Per-Model Hardware &amp; Training Monitor (Read-Only)</div>
            <h2 style={{ margin: "4px 0 4px", fontSize: 20 }}>
              {model.name || modelId}{" "}
              <span className="mono" style={{ fontSize: 12.5, color: "var(--fg-tertiary)" }}>
                ({model.id})
              </span>
            </h2>
            <div className="admin-row-meta">
              <span className={`badge ${isCurrentTraining ? "up" : ""}`}>
                {isCurrentTraining ? "TRAINING ON GPU" : "TRAINING IDLE"}
              </span>
              <span className={`badge ${model.enabled ? "up" : ""}`}>
                {model.enabled ? "SERVE · ENABLED" : "SERVE · OFF"}
              </span>
              {model.engine && <span className="badge">engine: {model.engine}</span>}
              {model.core_type && <span className="badge">{model.core_type}</span>}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <a
              href="/administration/models/"
              className="btn btn-sm"
              onClick={(e) => handleLinkClick(e, "/administration/models/", true)}
            >
              Admin Activation →
            </a>
            <a
              href="/portal/advanced/"
              className="btn btn-sm"
              onClick={(e) => handleLinkClick(e, "/portal/advanced/", true)}
            >
              All Models Overview
            </a>
          </div>
        </div>

        {liveTrainerId && liveTrainerId !== modelId && (
          <div
            className="notice ok"
            style={{
              marginTop: 10,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 10,
              flexWrap: "wrap",
            }}
          >
            <div>
              <strong>Active GPU Training:</strong>{" "}
              <span>{liveTrainerModel?.name || liveTrainerId}</span>
              {wd?.current_stage ? (
                <>
                  {" "}
                  · <span className="mono">{wd.pipeline} · {wd.current_stage}</span>
                </>
              ) : null}
              <span style={{ color: "var(--fg-secondary)" }}>
                {" "}
                (The pill below shows serving status, not active GPU training.)
              </span>
            </div>
            <a
              href={`/portal/models/${liveTrainerId}/`}
              className="btn btn-primary btn-sm"
              onClick={(e) => handleLinkClick(e, `/portal/models/${liveTrainerId}/`, true)}
            >
              Switch to {liveTrainerModel?.name || liveTrainerId} →
            </a>
          </div>
        )}

        {allModels.length > 0 && (
          <div className="filter-strip" style={{ marginTop: 12 }} role="navigation" aria-label="Switch model monitor">
            {allModels.map((m) => {
              const pillTraining = Boolean(m.is_training || activeTrainingSet.has(m.id));
              return (
                <a
                  key={m.id}
                  href={`/portal/models/${m.id}/`}
                  className={`btn btn-sm ${m.id === modelId ? "btn-primary" : ""}`}
                  onClick={(e) => handleLinkClick(e, `/portal/models/${m.id}/`, true)}
                >
                  <span>{m.name}</span>
                  {pillTraining && <span className="badge up">TRAINING</span>}
                  {m.enabled && <span className="badge">SERVE</span>}
                </a>
              );
            })}
          </div>
        )}
      </div>

      {errMsg && <div className="notice err">{errMsg}</div>}
      {loading && !data && <div className="compact-card">Loading telemetry for {modelId}…</div>}

      {/* 1. Live Training Status, Progress, Samples & Logs */}
      <div className="compact-card" data-monitor-training="1">
        <div className="ts-card-head">
          <div>
            <div className="kicker">Live Training Stream (Terminal / Background / Server)</div>
            <h3 style={{ margin: 0 }}>
              {metrics.step
                ? `Step ${metrics.step}/${metrics.max_steps} (${metrics.progress_pct}%)`
                : data?.is_training
                ? "Active training process detected — awaiting first logged step"
                : data?.run_info?.result?.status
                ? `Latest Run (${data.run_info.result.status}) · Step ${data.run_info.result.last_step ?? "—"}`
                : "No training log recorded yet for this model"}
            </h3>
          </div>
          {data?.log_file && (
            <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
              {data.log_file.split("/").slice(-3).join("/")}
            </span>
          )}
        </div>

        {liveProcs.length > 0 && (
          <div className="admin-list" style={{ marginTop: 10 }}>
            {liveProcs.map((p) => (
              <div key={p.pid} className="admin-row" style={{ padding: "8px 10px" }}>
                <div className="admin-row-main">
                  <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>
                    PID {p.pid} · stat={p.stat} · elapsed={fmtDur(p.elapsed_sec)} · CPU {p.cpu_pct}% · MEM {p.mem_pct}%
                  </div>
                  <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                    {p.cmd}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {metrics.step !== null && metrics.step !== undefined && (
          <div style={{ marginTop: 12 }}>
            <div className="ts-progress-track" style={{ height: 8, marginBottom: 8 }}>
              <div
                className="ts-progress-fill"
                style={{ width: `${Math.min(100, Math.max(0, metrics.progress_pct || 0))}%` }}
              />
            </div>
            <div className="admin-row-meta">
              {metrics.stage && <span className="badge">{metrics.stage}</span>}
              {metrics.loss !== null && metrics.loss !== undefined && <span className="badge">loss {metrics.loss}</span>}
              {metrics.reward !== null && metrics.reward !== undefined && (
                <span className="badge">reward {Number(metrics.reward).toFixed(2)}</span>
              )}
              {metrics.val_loss !== null && metrics.val_loss !== undefined && (
                <span className="badge up">val_loss {metrics.val_loss} (ppl {metrics.ppl})</span>
              )}
              {metrics.lr && <span className="badge">lr {metrics.lr}</span>}
              {metrics.gnorm !== null && metrics.gnorm !== undefined && <span className="badge">gnorm {metrics.gnorm}</span>}
              {metrics.tok_per_sec && <span className="badge">{metrics.tok_per_sec.toLocaleString()} tok/s</span>}
              {metrics.sec_per_step && <span className="badge">{metrics.sec_per_step}s/step</span>}
              {metrics.vram_peak_gb && (
                <span className="badge">
                  Train VRAM {metrics.vram_peak_gb}
                  {metrics.vram_reserved_gb ? `/${metrics.vram_reserved_gb}` : ""} GB
                </span>
              )}
              {metrics.eta && <span className="badge">ETA {metrics.eta}</span>}
            </div>
          </div>
        )}

        {Array.isArray(wd?.stages) && wd.stages.length > 0 && isCurrentTraining && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 6 }}>
              Pipeline Progression · {wd.pipeline} ({wd.stages.length} Stages)
            </div>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
                gap: 8,
              }}
            >
              {wd.stages.map((st, idx) => {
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

        <LossSparkline history={metrics.loss_history || []} evals={metrics.eval_history || []} />

        {(metrics.samples || []).length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div className="kicker" style={{ marginBottom: 6 }}>
              Live [SAMPLE] Model Outputs ({metrics.samples.length})
            </div>
            <div className="admin-list" style={{ gap: 6 }}>
              {metrics.samples.slice(-4).reverse().map((s, idx) => (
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

        {data?.log_text && (
          <pre className="eval-reply-pre" style={{ maxHeight: 280, marginTop: 10 }}>
            {data.log_text}
          </pre>
        )}
      </div>

      {/* 2. Complete NVIDIA GPU Feedback & Host Hardware Specs */}
      <div className="compact-card" data-monitor-hardware="1">
        <div className="ts-card-head">
          <div>
            <div className="kicker">GPU Feedback &amp; System Hardware Specs</div>
            <h3 style={{ margin: 0 }}>{gpu.gpu_name || "CUDA / GPU Status"}</h3>
          </div>
          <div className="admin-row-meta">
            {gpuMode.available && (
              <span className={`badge ${gpuMode.summary?.includes("COMPUTE") ? "up" : ""}`}>
                {gpuMode.summary?.includes("COMPUTE") ? "AMD Headless Compute" : gpuMode.summary?.includes("NORMAL") ? "Dual-Monitor Normal" : (gpuMode.summary || "unknown")}
              </span>
            )}
            <span className={`badge ${cpp.up ? "up" : ""}`}>llama-server: {cpp.up ? "ONLINE" : "OFFLINE"}</span>
            <span className={`badge ${pyRt.loaded ? "up" : ""}`}>
              PyTorch: {pyRt.loaded ? pyRt.model_id : "Unloaded"}
            </span>
          </div>
        </div>

        <div className="ts-telemetry-grid">
          <div className="ts-stat-tile">
            <div className="ts-stat-label">VRAM Allocation</div>
            <div className="ts-stat-value mono">
              {gpu.vram_used_mb !== undefined ? `${Math.round(gpu.vram_used_mb)} / ${Math.round(gpu.vram_total_mb)} MiB` : "—"}
            </div>
            <div className="ts-progress-track">
              <div className="ts-progress-fill" style={{ width: `${Math.min(100, Math.max(0, vramPct || 0))}%` }} />
            </div>
            <div className="ts-stat-sub mono">
              Free {gpu.vram_free_mb !== undefined ? `${Math.round(gpu.vram_free_mb)} MiB` : "—"} · GPU {fmtNum(gpu.gpu_util_pct, 0)}% · MemIO {fmtNum(gpu.mem_util_pct, 0)}%
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">Thermals, Power &amp; Fan</div>
            <div className="ts-stat-value mono">
              {gpu.temp_c !== undefined ? `${fmtNum(gpu.temp_c, 0)}°C` : "—"} · {gpu.power_w !== undefined ? `${fmtNum(gpu.power_w, 1)} / ${fmtNum(gpu.power_limit_w, 0)} W` : "—"}
            </div>
            <div className="ts-stat-sub mono">
              Fan {gpu.fan_pct ?? "—"}% · SM {gpu.sm_clock_mhz ?? "—"} MHz · Mem {gpu.mem_clock_mhz ?? "—"} MHz
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">GPU Silicon &amp; Link Specs</div>
            <div className="ts-stat-value mono">
              SMs {gpu.sm_count ?? "—"} · CC {gpu.compute_capability ?? "—"} · PCIe {gpu.pcie_gen ? `Gen${gpu.pcie_gen} ×${gpu.pcie_width}` : "—"}
            </div>
            <div className="ts-stat-sub mono">
              Driver {gpu.driver_version ?? "—"} · CUDA {gpu.cuda_version ?? "—"} · Torch {gpu.torch_version ?? "—"}
            </div>
          </div>

          <div className="ts-stat-tile">
            <div className="ts-stat-label">Host Hardware &amp; OS</div>
            <div className="ts-stat-value mono">
              {host.hostname || "localhost"} · {host.cpu_cores ?? "—"} threads ({fmtNum(host.cpu_load_pct, 1)}%)
            </div>
            <div className="ts-stat-sub mono">
              RAM {fmtNum(host.ram_used_gb, 1)}/{fmtNum(host.ram_total_gb, 1)} GB · Disk Free {fmtNum(host.disk_free_gb, 1)} GB · {host.kernel ?? "—"}
            </div>
          </div>
        </div>

        {host.cpu_model && (
          <div className="mono" style={{ marginTop: 8, fontSize: 11.5, color: "var(--fg-tertiary)" }}>
            CPU: {host.cpu_model} · PCI: {gpu.pci_bus_id || "—"} · PyTorch VRAM alloc: {pyRt.vram_allocated_mb ?? 0} MiB
          </div>
        )}

        {computeProcs.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div className="kicker" style={{ marginBottom: 4 }}>Active GPU Compute Processes ({computeProcs.length})</div>
            <div className="admin-list" style={{ gap: 4 }}>
              {computeProcs.map((cp) => (
                <div key={cp.pid} className="admin-row" style={{ padding: "6px 10px" }}>
                  <div className="admin-row-main mono" style={{ fontSize: 12 }}>
                    PID {cp.pid} · {cp.process_name} · {Math.round(cp.used_memory_mb)} MiB VRAM
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        {gpu.nvidia_smi_raw && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 4 }}>watch -n 2.5 nvidia-smi (Live Hardware Readout)</div>
            <pre className="eval-reply-pre" data-nvidia-smi="1" style={{ margin: 0, maxHeight: 280, overflowX: "auto" }}>
              {gpu.nvidia_smi_raw}
            </pre>
          </div>
        )}
      </div>

      {/* 3. Commissioning Reference: Scripts, Docs, Checkpoints & Held-Out Evals */}
      <div className="compact-card">
        <div className="kicker">Model Setup, Commissioning Scripts &amp; Local Artifacts</div>
        <h3 style={{ margin: "4px 0 8px" }}>{model.name} Workspace ({model.rel_dir || `training/${modelId}`})</h3>
        <div className="ts-spec-grid">
          <div><span className="ts-spec-k">Architecture Spec:</span> <span>{model.closest_reference || "—"}</span></div>
          <div><span className="ts-spec-k">5070 Ti Serve / Train Fit:</span> <span>{model.serve_fit_5070ti || "—"} · {model.trainability_5070ti || "—"}</span></div>
          <div><span className="ts-spec-k">Training Sources:</span> <span>{model.training_sources || "—"}</span></div>
          <div><span className="ts-spec-k">Context &amp; Post-Train RL:</span> <span>{model.context_stage || "—"} · {model.post_train_rl || "—"}</span></div>
          {model.held_out_test && (
            <div><span className="ts-spec-k">Held-Out Test Gate:</span> <span>{model.held_out_test}</span></div>
          )}
          {model.shared_core && (
            <div><span className="ts-spec-k">Shared Core Weights:</span> <span className="mono">{model.shared_core}</span></div>
          )}
          <div><span className="ts-spec-k">Guide Doc:</span> <span className="mono">{model.doc_path || "—"}</span></div>
          <div><span className="ts-spec-k">Scripts Dir:</span> <span className="mono">{model.scripts_dir || `scripts/${modelId}`}/</span></div>
        </div>

        {(data?.held_out_eval || data?.export_manifest) && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 6 }}>Held-Out Verification &amp; SafeTensors Export</div>
            <pre className="eval-reply-pre" style={{ margin: 0 }}>
              {JSON.stringify({ held_out_eval: data?.held_out_eval || null, export_manifest: data?.export_manifest || null }, null, 2)}
            </pre>
          </div>
        )}

        {(model.scripts || []).length > 0 && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 6 }}>
              {model.doc_path ? `Run From Terminal Following ${model.doc_path}` : "Run From Terminal"}
            </div>
            <pre className="eval-reply-pre" style={{ margin: 0 }}>
              {model.scripts.map((s) => `bash ${model.scripts_dir}/${s}`).join("\n")}
            </pre>
          </div>
        )}

        {(data?.checkpoints || []).length > 0 && (
          <div style={{ marginTop: 12 }}>
            <div className="kicker" style={{ marginBottom: 6 }}>On-Disk Checkpoints ({data.checkpoints.length} scopes)</div>
            <div className="admin-list" style={{ gap: 6 }}>
              {data.checkpoints.map((tr) => (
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
      </div>
    </div>
  );
}

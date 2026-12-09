/**
 * portal/js/app.js — Zero-bloat SyMoNeuRaL Portal controller.
 * Talks strictly via js/hooks/api_hook.js and js/hooks/mcp_hook.js.
 */

import {
  detectMountPrefix,
  getAdminTelemetry,
  getAdminToken,
  getApiBase,
  getAuthStatus,
  getHealth,
  getModels,
  getTrainingJobLogs,
  getTrainingLiveMetrics,
  getTrainingOverview,
  loadModel,
  searchMemory,
  setAdminToken,
  setApiBase,
  startTrainingJob,
  stopTrainingJob,
  streamChat,
  streamTrainingJobLogs,
  syncArtifacts,
  teachPair,
  unloadModel,
} from "./hooks/api_hook.js";
import {
  callMcpTool,
  getMcpBase,
  getMcpHealth,
  listMcpTools,
  setMcpBase,
} from "./hooks/mcp_hook.js";

const $ = (id) => document.getElementById(id);
const chatHistory = [];
let discoveredTools = [];
let activeStreamRunId = null;
let activeStreamAbort = null;

function setDot(id, up) {
  const el = $(id);
  if (!el) return;
  el.className = `dot ${up ? "up" : "down"}`;
}

function switchView(viewName) {
  document.querySelectorAll("button.nav-btn[data-view]").forEach((b) =>
    b.classList.toggle("active", b.dataset.view === viewName)
  );
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.toggle("active", v.id === `view-${viewName}`)
  );
  if (viewName === "home") {
    refreshStatus();
    refreshAdmin();
  }
  if (viewName === "training") refreshTraining();
  if (viewName === "teach") refreshMemory();
  if (viewName === "mcp") refreshMcpTools();
  if (viewName === "admin") refreshAdmin();
}

// --- Navigation & Endpoint Config ---
document.querySelectorAll("button.nav-btn[data-view]").forEach((btn) =>
  btn.addEventListener("click", () => switchView(btn.dataset.view))
);
document.querySelectorAll("[data-jump]").forEach((el) =>
  el.addEventListener("click", () => switchView(el.dataset.jump))
);
const refreshHomeBtn = $("btn-refresh-home");
if (refreshHomeBtn) {
  refreshHomeBtn.addEventListener("click", () => {
    refreshStatus();
    refreshAdmin();
  });
}

$("cfg-api-url").value = getApiBase();
$("cfg-mcp-url").value = getMcpBase();
$("btn-save-endpoints").addEventListener("click", () => {
  setApiBase($("cfg-api-url").value);
  setMcpBase($("cfg-mcp-url").value);
  refreshStatus();
  refreshModels();
  refreshAdmin();
});

// --- Health & Model List ---
async function refreshStatus() {
  try {
    const h = await getHealth();
    setDot("dot-api", true);
    setDot("dot-cpp", Boolean(h.cpp?.up));
    const modelLabel = h.model?.model_id || "unloaded";
    $("active-model-pill").textContent = `model: ${modelLabel}`;
    $("stat-mem").textContent = String(h.memory_count ?? 0);
    if ($("home-model")) $("home-model").textContent = modelLabel;
    if ($("home-params")) {
      const p = h.model?.params ? `${(h.model.params / 1e6).toFixed(1)}M params · ${h.model.vram_allocated_mb} MB VRAM` : "no checkpoint loaded";
      $("home-params").textContent = p;
    }
    if ($("home-mem")) $("home-mem").textContent = String(h.memory_count ?? 0);
    if ($("home-cpp")) $("home-cpp").textContent = h.cpp?.up ? "C++ :9200 online" : "C++ :9200 standby";
  } catch {
    setDot("dot-api", false);
    setDot("dot-cpp", false);
    $("active-model-pill").textContent = "model: offline";
    if ($("home-model")) $("home-model").textContent = "API offline";
  }

  try {
    const mh = await getMcpHealth();
    setDot("dot-mcp", mh.status === "ok");
    setDot("dot-minio", Boolean(mh.upstreams?.minio_ok));
  } catch {
    setDot("dot-mcp", false);
  }
}

async function refreshModels() {
  const sel = $("model-select");
  try {
    const res = await getModels();
    sel.innerHTML = "";
    for (const m of res.data || []) {
      const opt = document.createElement("option");
      opt.value = m.path;
      opt.textContent = `${m.id} (${m.size_mb} MB)`;
      if (m.active) opt.selected = true;
      sel.appendChild(opt);
    }
  } catch {
    sel.innerHTML = `<option value="">API offline</option>`;
  }
}

$("btn-load-model").addEventListener("click", async () => {
  const ckpt = $("model-select").value;
  if (!ckpt) return;
  const btn = $("btn-load-model");
  btn.disabled = true;
  btn.textContent = "Loading...";
  try {
    await loadModel(ckpt);
    await refreshStatus();
    await refreshModels();
  } catch (err) {
    alert(`Hot-swap failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Hot-Swap GPU";
  }
});

// --- Chat & SSE Streaming ---
function appendMessage(role, content = "", promptRef = "") {
  const log = $("chat-log");
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const body = document.createElement("div");
  body.textContent = content;
  wrap.appendChild(body);

  let meta = null;
  if (role === "assistant") {
    meta = document.createElement("div");
    meta.className = "msg-meta";
    const stats = document.createElement("span");
    stats.textContent = "streaming...";
    const teachBtn = document.createElement("button");
    teachBtn.className = "btn btn-sm";
    teachBtn.textContent = "Teach / Correct →";
    teachBtn.addEventListener("click", () => {
      $("teach-prompt").value = promptRef;
      $("teach-model-reply").value = body.textContent;
      $("teach-desired").value = "";
      switchView("teach");
    });
    meta.append(stats, teachBtn);
    wrap.appendChild(meta);
  }

  log.appendChild(wrap);
  log.scrollTop = log.scrollHeight;
  return { body, meta };
}

async function sendChat() {
  const input = $("chat-input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";

  chatHistory.push({ role: "user", content: text });
  appendMessage("user", text);
  const { body, meta } = appendMessage("assistant", "", text);
  const sendBtn = $("btn-send-chat");
  sendBtn.disabled = true;

  let fullReply = "";
  try {
    await streamChat(
      {
        messages: chatHistory.slice(-10),
        max_tokens: Number($("chat-max-tokens").value || 160),
        temperature: Number($("chat-temp").value || 0.7),
        backend: $("chat-backend").value,
      },
      (delta) => {
        fullReply += delta;
        body.textContent = fullReply;
        $("chat-log").scrollTop = $("chat-log").scrollHeight;
      },
      (usage) => {
        if (meta && usage) {
          meta.firstChild.textContent =
            `${usage.completion_tokens} tok · ${usage.tok_per_sec} tok/s`;
        }
      }
    );
    chatHistory.push({ role: "assistant", content: fullReply });
  } catch (err) {
    body.textContent = `[Error: ${err.message}]`;
    if (meta) meta.firstChild.textContent = "failed";
  } finally {
    sendBtn.disabled = false;
  }
}

$("btn-send-chat").addEventListener("click", sendChat);
$("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) sendChat();
});
$("btn-clear-chat").addEventListener("click", () => {
  chatHistory.length = 0;
  $("chat-log").innerHTML = "";
});

// --- Live Teaching Studio ---
async function refreshMemory() {
  const tbody = $("mem-tbody");
  try {
    const res = await searchMemory($("mem-search").value.trim(), 50);
    tbody.innerHTML = "";
    for (const item of res.items || []) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${item.id}</td>
        <td>${escapeHtml(item.prompt.slice(0, 90))}</td>
        <td>${escapeHtml(item.desired_response.slice(0, 110))}</td>
        <td>${item.applied_update ? `<span class="badge up">GPU</span>` : `<span class="badge">LOG</span>`}</td>
      `;
      tbody.appendChild(tr);
    }
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="4">Error: ${escapeHtml(err.message)}</td></tr>`;
  }
}

$("btn-mem-search").addEventListener("click", refreshMemory);
$("btn-save-teach").addEventListener("click", async () => {
  const prompt = $("teach-prompt").value.trim();
  const desired = $("teach-desired").value.trim();
  if (!prompt || !desired) {
    $("teach-status").textContent = "Prompt and Desired Response are required.";
    return;
  }
  const btn = $("btn-save-teach");
  btn.disabled = true;
  $("teach-status").textContent = "Saving...";
  try {
    const res = await teachPair({
      prompt,
      model_reply: $("teach-model-reply").value.trim(),
      desired_response: desired,
      tags: $("teach-tags").value.trim(),
      apply_update: $("teach-apply-update").checked,
    });
    const upd = res.update
      ? ` · GPU loss ${res.update.loss_before} → ${res.update.loss_after}`
      : "";
    $("teach-status").textContent = `Saved #${res.record.id}${upd}`;
    await refreshMemory();
    await refreshStatus();
  } catch (err) {
    $("teach-status").textContent = `Error: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
});

// --- MCP Bridge Runner ---
const SAMPLE_ARGS = {
  generate: { prompt: "Explain RoPE in two sentences.", max_tokens: 80, temperature: 0.7 },
  chat: { messages: [{ role: "user", content: "Hello Symon!" }], max_tokens: 80 },
  teach_correction: { prompt: "What is our storage?", desired_response: "Self-hosted MinIO S3 on port 9000.", apply_update: false },
  search_memory: { query: "", limit: 10 },
  list_minio_artifacts: {},
  sync_minio_artifact: { action: "verify" },
  gpu_telemetry: {},
};

async function refreshMcpTools() {
  const sel = $("mcp-tool-select");
  try {
    const res = await listMcpTools();
    discoveredTools = res.result?.tools || [];
    sel.innerHTML = "";
    for (const t of discoveredTools) {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = t.name;
      sel.appendChild(opt);
    }
    onToolSelect();
  } catch (err) {
    $("mcp-output").textContent = `MCP discovery failed: ${err.message}`;
  }
}

function onToolSelect() {
  const name = $("mcp-tool-select").value;
  const tool = discoveredTools.find((t) => t.name === name);
  $("mcp-tool-desc").textContent = tool?.description || "";
  $("mcp-tool-args").value = JSON.stringify(SAMPLE_ARGS[name] || {}, null, 2);
}

$("mcp-tool-select").addEventListener("change", onToolSelect);
$("btn-refresh-mcp").addEventListener("click", refreshMcpTools);
$("btn-run-mcp").addEventListener("click", async () => {
  const name = $("mcp-tool-select").value;
  if (!name) return;
  let args = {};
  try {
    args = JSON.parse($("mcp-tool-args").value || "{}");
  } catch (err) {
    $("mcp-output").textContent = `Invalid JSON arguments: ${err.message}`;
    return;
  }
  $("mcp-output").textContent = `Calling MCP tool '${name}'...`;
  try {
    const res = await callMcpTool(name, args);
    $("mcp-output").textContent = JSON.stringify(res, null, 2);
  } catch (err) {
    $("mcp-output").textContent = `Error: ${err.message}`;
  }
});

// --- Private Sysadmin & Port Map ---
async function refreshAdmin() {
  try {
    const data = await getAdminTelemetry();
    const g = data.gpu || {};
    $("stat-gpu").textContent = g.gpu_name || "CPU";
    $("stat-temp").textContent =
      g.temp_c !== undefined ? `${g.temp_c}°C · ${g.gpu_util_pct}% util · ${g.power_w}W` : `PyTorch ${g.torch_version || ""}`;
    if ($("home-gpu")) $("home-gpu").textContent = (g.gpu_name || "CPU").replace("NVIDIA GeForce ", "");

    if (g.vram_used_mb !== undefined) {
      const vramTxt = `${(g.vram_used_mb / 1024).toFixed(2)} / ${(g.vram_total_mb / 1024).toFixed(1)} GB`;
      $("stat-vram").textContent = vramTxt;
      if ($("home-vram")) $("home-vram").textContent = `${vramTxt} (${g.temp_c ?? "—"}°C)`;
      const pct = Math.min(100, g.vram_used_pct || 0);
      const fill = $("vram-meter");
      fill.style.width = `${pct}%`;
      fill.className = `meter-fill ${pct > 88 ? "crit" : pct > 70 ? "warn" : ""}`;
    }

    const m = data.minio || {};
    setDot("dot-minio", Boolean(m.ok));
    const minioTxt = m.ok ? `${m.count} files (${m.total_gib} GiB)` : "OFFLINE";
    $("stat-minio").textContent = minioTxt;
    if ($("home-minio")) $("home-minio").textContent = minioTxt;
    $("stat-updates").textContent = `live updates: ${data.model?.total_live_updates ?? 0}`;

    // Modalities
    const modWrap = $("modality-pills");
    modWrap.innerHTML = "";
    for (const [k, v] of Object.entries(data.modalities || {})) {
      const span = document.createElement("span");
      span.className = `badge ${v ? "up" : ""}`;
      span.textContent = `${k}: ${v ? "ready" : "off"}`;
      modWrap.appendChild(span);
    }

    // Ports table (render to both Sysadmin and Overview landing table)
    for (const tbodyId of ["ports-tbody", "home-ports-tbody"]) {
      const pt = $(tbodyId);
      if (!pt) continue;
      pt.innerHTML = "";
      for (const p of data.ports || []) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${escapeHtml(p.app)}</td>
          <td><span class="badge">${escapeHtml(p.role)}</span></td>
          <td class="mono">${p.port}</td>
          <td><span class="badge ${p.up ? "up" : "down"}">${p.up ? "UP" : "DOWN"}</span></td>
          <td class="mono"><a href="${escapeHtml(p.url)}" target="_blank" rel="noopener" style="color:var(--accent);">${escapeHtml(p.url)}</a></td>
        `;
        pt.appendChild(tr);
      }
    }

    // Advisories
    $("advisories-out").textContent =
      data.advisories && data.advisories.length
        ? JSON.stringify(data.advisories, null, 2)
        : "No capacity advisories triggered — hardware headroom healthy.";

    // MinIO artifacts
    const at = $("artifacts-tbody");
    at.innerHTML = "";
    for (const item of m.items || []) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td class="mono">${escapeHtml(item.key)}</td><td class="mono">${item.size_mb} MB</td>`;
      at.appendChild(tr);
    }
  } catch (err) {
    $("advisories-out").textContent = `Telemetry error: ${err.message}`;
  }
}

$("btn-refresh-admin").addEventListener("click", refreshAdmin);
document.querySelectorAll("[data-sync]").forEach((btn) =>
  btn.addEventListener("click", async () => {
    const action = btn.dataset.sync;
    $("sync-status").textContent = `Running sync_artifacts.sh ${action}...`;
    btn.disabled = true;
    try {
      const res = await syncArtifacts(action);
      $("sync-status").textContent = res.ok
        ? `[OK] ${action}: ${(res.stdout || "").split("\n").slice(-1)[0]}`
        : `[FAIL] ${res.error || res.stderr}`;
      await refreshAdmin();
    } catch (err) {
      $("sync-status").textContent = `[ERROR] ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  })
);

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// --- SymonTraining Remote Web Control (/symontraining) ---
function setConsoleBadge(status) {
  const b = $("tr-console-badge");
  if (!b) return;
  const s = (status || "idle").toLowerCase();
  b.textContent = s.toUpperCase();
  if (s === "running" || s === "succeeded") b.className = "badge up";
  else if (s === "stopping") b.className = "badge warn";
  else if (s === "failed" || s === "stopped") b.className = "badge down";
  else b.className = "badge";
}

function renderTrainingMetrics(metrics) {
  if (!metrics) return;
  if ($("tr-stage-label")) {
    $("tr-stage-label").textContent = metrics.stage
      ? metrics.stage
      : metrics.step
      ? `Running step ${metrics.step.toLocaleString()} / ${(metrics.max_steps || 0).toLocaleString()} (${metrics.progress_pct}%)`
      : "Idle — launch a short smoke test or 2-day pipeline below";
  }
  if ($("tr-progress-bar")) {
    $("tr-progress-bar").style.width = `${Math.min(100, Number(metrics.progress_pct || 0))}%`;
  }
  if ($("tr-eta-pill")) {
    $("tr-eta-pill").textContent = `ETA: ${metrics.eta || "—"}`;
  }
  if ($("kpi-step")) {
    $("kpi-step").textContent = metrics.step ? `${metrics.step.toLocaleString()} / ${(metrics.max_steps || 0).toLocaleString()}` : "—";
  }
  if ($("kpi-loss")) {
    $("kpi-loss").textContent = metrics.loss != null ? Number(metrics.loss).toFixed(3) : "—";
  }
  if ($("kpi-val")) {
    $("kpi-val").textContent = metrics.val_loss != null ? `${Number(metrics.val_loss).toFixed(4)} (${metrics.ppl ?? "?"})` : "—";
  }
  if ($("kpi-tps")) {
    $("kpi-tps").textContent = metrics.tok_per_sec != null ? `${Number(metrics.tok_per_sec).toLocaleString()} tok/s` : "—";
  }
  if ($("kpi-lr")) {
    $("kpi-lr").textContent = metrics.lr ? `${metrics.lr} / ${metrics.gnorm ?? "—"}` : "—";
  }
  if ($("kpi-tok")) {
    $("kpi-tok").textContent = metrics.tokens_seen_m != null ? `${metrics.tokens_seen_m}M tok` : "—";
  }

  // Render inline SVG loss sparkline
  const chart = $("tr-loss-chart");
  const hist = metrics.loss_history || [];
  if (chart && hist.length >= 2) {
    const w = 420;
    const h = 110;
    const pad = 12;
    const vals = hist.map((p) => p.loss);
    const minL = Math.min(...vals);
    const maxL = Math.max(...vals);
    const span = Math.max(maxL - minL, 0.001);
    const pts = hist
      .map((p, i) => {
        const x = pad + (i / (hist.length - 1)) * (w - pad * 2);
        const y = h - pad - ((p.loss - minL) / span) * (h - pad * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    chart.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" style="display:block;">
        <polyline fill="none" stroke="#2ee08a" stroke-width="2" points="${pts}" />
        <text x="6" y="12" fill="#a8b3ac" font-size="10">max ${maxL.toFixed(3)}</text>
        <text x="6" y="${h - 3}" fill="#2ee08a" font-size="10">min ${minL.toFixed(3)} · latest ${vals[vals.length - 1].toFixed(3)}</text>
      </svg>
    `;
  }

  // Render live model sample responses
  const feed = $("tr-samples-feed");
  const samples = metrics.samples || [];
  if (feed && samples.length) {
    feed.innerHTML = "";
    for (const s of [...samples].reverse()) {
      const div = document.createElement("div");
      div.className = "sample-item";
      div.innerHTML = `<span style="color:var(--accent);">[step ${s.step}]</span> ${escapeHtml(s.text)}`;
      feed.appendChild(div);
    }
  }
}

function renderComputeTelemetry(gpu, host, model) {
  const g = gpu || {};
  const validVram = Number.isFinite(g.vram_used_mb) && g.vram_used_mb >= 0
    && Number.isFinite(g.vram_total_mb) && g.vram_total_mb > 0;
  if ($("tr-gpu-vram")) {
    $("tr-gpu-vram").textContent = validVram
      ? `${(g.vram_used_mb / 1024).toFixed(2)} / ${(g.vram_total_mb / 1024).toFixed(1)} GiB`
      : "Unavailable";
    const pct = validVram ? Math.min(100, g.vram_used_mb / g.vram_total_mb * 100) : 0;
    const bar = $("tr-vram-bar");
    if (bar) {
      bar.style.width = `${pct}%`;
      bar.className = `meter-fill ${pct > 88 ? "crit" : pct > 70 ? "warn" : ""}`;
    }
  }
  if ($("tr-gpu-util")) {
    const readings = [
      [g.gpu_util_pct, "%"], [g.power_w, " W"], [g.temp_c, " °C"],
    ].filter(([value]) => Number.isFinite(value)).map(([value, unit]) => `${value}${unit}`);
    $("tr-gpu-util").textContent = readings.join(" · ") || "Unavailable";
  }
  if ($("tr-gpu-clocks")) {
    const sm = g.sm_clock_mhz !== undefined ? `${g.sm_clock_mhz} MHz` : "—";
    const fan = g.fan_pct !== undefined ? `${g.fan_pct}%` : "—";
    $("tr-gpu-clocks").textContent = `SM ${sm} · Fan ${fan} · Cap ${g.power_limit_w ?? "—"}W`;
  }

  const h = host || {};
  if ($("tr-host-ram") && h.ram_used_gb !== undefined) {
    $("tr-host-ram").textContent = `${h.ram_used_gb} / ${h.ram_total_gb} GB RAM`;
    const rbar = $("tr-ram-bar");
    if (rbar) rbar.style.width = `${Math.min(100, Number(h.ram_used_pct || 0))}%`;
  }
  if ($("tr-host-cpu")) {
    $("tr-host-cpu").textContent = `Load ${h.load_1m ?? "—"} (${h.cpu_cores ?? "?"}c) · SSD ${h.disk_free_gb ?? "—"} GB free`;
  }

  if ($("tr-serving-model")) {
    $("tr-serving-model").textContent = model?.loaded === true
      ? `Serving: ${model.model_id ?? "loaded"}`
      : model?.loaded === false ? "Serving: unloaded" : "Serving: unavailable";
  }
}

async function attachJobStream(runId) {
  if (activeStreamAbort) {
    activeStreamAbort.abort();
    activeStreamAbort = null;
  }
  activeStreamRunId = runId;
  const consoleEl = $("tr-console");
  const stopBtn = $("btn-stop-job");
  if (consoleEl) consoleEl.textContent = "";
  setConsoleBadge("running");
  if (stopBtn) stopBtn.disabled = false;

  const ctrl = new AbortController();
  activeStreamAbort = ctrl;
  try {
    await streamTrainingJobLogs(
      runId,
      (chunk) => {
        if (!consoleEl) return;
        consoleEl.textContent += chunk;
        consoleEl.scrollTop = consoleEl.scrollHeight;
      },
      (finalJob) => {
        setConsoleBadge(finalJob?.status || "done");
        if (stopBtn) stopBtn.disabled = true;
        refreshTraining();
        refreshStatus();
      },
      ctrl.signal,
      (metrics) => renderTrainingMetrics(metrics)
    );
  } catch (err) {
    if (err.name !== "AbortError" && consoleEl) {
      consoleEl.textContent += `\n[stream error: ${err.message}]`;
    }
  }
}

async function viewJobLogSnapshot(runId) {
  if (activeStreamAbort) {
    activeStreamAbort.abort();
    activeStreamAbort = null;
  }
  activeStreamRunId = runId;
  try {
    const res = await getTrainingJobLogs(runId, 500);
    $("tr-console").textContent = res.text || "(empty log)";
    $("tr-console").scrollTop = $("tr-console").scrollHeight;
    if (res.metrics) renderTrainingMetrics(res.metrics);
    setConsoleBadge(res.status);
    $("btn-stop-job").disabled = !["running", "stopping"].includes(res.status);
    if (res.status === "running" || res.status === "stopping") {
      attachJobStream(runId);
    }
  } catch (err) {
    $("tr-console").textContent = `Failed to load log: ${err.message}`;
  }
}

async function launchTrainingJob(spec) {
  const statusEl = $("tr-launch-status");
  const confirmLong = Boolean($("tr-confirm-long")?.checked);
  const unloadFirst = Boolean($("tr-unload-first")?.checked);
  if (spec.long_run && !confirmLong) {
    statusEl.textContent = `Check "Confirm multi-hour GPU run" first before launching ${spec.name}.`;
    return;
  }
  statusEl.textContent = `Starting ${spec.name}...`;
  try {
    const res = await startTrainingJob({
      job_id: spec.id,
      unload_serving_model: unloadFirst,
      confirm_long_run: confirmLong,
    });
    const job = res.job;
    statusEl.textContent = `Started ${job.name} (pid=${job.pid}, run_id=${job.run_id})`;
    await refreshStatus();
    await refreshTraining();
    attachJobStream(job.run_id);
  } catch (err) {
    statusEl.textContent = `Launch failed: ${err.message}`;
  }
}

function renderJobButton(spec) {
  const btn = document.createElement("button");
  btn.className = `job-btn ${spec.long_run ? "long-run" : ""}`;
  btn.innerHTML = `
    <div class="job-btn-title">
      <span>${escapeHtml(spec.name)}</span>
      <span class="badge ${spec.long_run ? "warn" : spec.uses_gpu ? "up" : ""}">${escapeHtml(spec.est_time)}</span>
    </div>
    <div class="job-btn-desc">${escapeHtml(spec.description)}</div>
  `;
  btn.addEventListener("click", () => launchTrainingJob(spec));
  return btn;
}

function renderPortalJob(job) {
  const running = job?.status === "running" || job?.status === "stopping";
  $("tr-active-job").textContent = running ? job.job_id : "No portal-managed job";
  $("tr-active-meta").textContent = running
    ? `${job.status} · ${job.elapsed_sec}s · pid ${job.pid}`
    : job ? `Last: ${job.job_id} (${job.status})` : "";
}

function setTrainingStatusStale(stale) {
  const notice = $("tr-telemetry-state");
  if (!notice) return;
  notice.hidden = !stale;
  const message = stale ? "Status refresh failed. Any readings shown are last seen." : "";
  if (notice.textContent !== message) notice.textContent = message;
}

async function refreshTraining() {
  try {
    const [data, auth] = await Promise.all([
      getTrainingOverview(),
      getAuthStatus().catch(() => ({ auth_required: false, authorized: true })),
    ]);

    const banner = $("train-auth-banner");
    if (banner) {
      banner.style.display = auth.auth_required && !auth.authorized ? "block" : "none";
    }

    renderComputeTelemetry(data.gpu, data.host, data.model);
    setTrainingStatusStale(false);
    $("tr-gpu-mode").textContent = (data.gpu_compute_mode?.summary || "status unavailable").slice(0, 60);
    if (data.live_metrics?.metrics) {
      renderTrainingMetrics(data.live_metrics.metrics);
    }

    const jobs = data.jobs || [];
    const running = jobs.find((j) => j.status === "running" || j.status === "stopping");
    renderPortalJob(running);
    if (running && !activeStreamRunId) {
      attachJobStream(running.run_id);
    }

    const dsets = data.datasets || [];
    $("tr-dataset-count").textContent = `${dsets.length} shard sets`;
    const totalTokM = dsets.reduce((acc, d) => acc + (Number(d.train_tokens) || 0), 0) / 1e6;
    $("tr-dataset-tokens").textContent = totalTokM > 0 ? `${totalTokM.toFixed(0)}M train BPE tok` : "uint16 .bin shards";

    // Render curated job buttons grouped by category
    const qWrap = $("tr-jobs-quick");
    const sWrap = $("tr-jobs-short");
    const lWrap = $("tr-jobs-long");
    qWrap.innerHTML = "";
    sWrap.innerHTML = "";
    lWrap.innerHTML = "";
    for (const spec of data.catalog || []) {
      const btn = renderJobButton(spec);
      if (spec.category === "train_long") lWrap.appendChild(btn);
      else if (spec.category === "train_short") sWrap.appendChild(btn);
      else qWrap.appendChild(btn);
    }

    // Render tracks & checkpoints
    const tt = $("tr-tracks-tbody");
    tt.innerHTML = "";
    for (const trk of data.tracks || []) {
      const ckptList = (trk.checkpoints || []).map((c) => `${c.name} (${c.size_mb} MB)`).join(", ") || "none";
      const sum = trk.summary;
      const metric = sum
        ? `step ${sum.final_step ?? "?"} · val ${sum.best_val_loss ?? "?"}`
        : "—";
      const bestCkpt = (trk.checkpoints || []).find((c) => c.name === "best.pt") || (trk.checkpoints || [])[0];
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${escapeHtml(trk.track)}</td>
        <td class="mono">${escapeHtml(ckptList)}</td>
        <td class="mono">${escapeHtml(metric)}</td>
        <td></td>
      `;
      if (bestCkpt) {
        const swapBtn = document.createElement("button");
        swapBtn.className = "btn btn-sm";
        swapBtn.textContent = "Serve in Chat";
        swapBtn.addEventListener("click", async () => {
          swapBtn.disabled = true;
          try {
            await loadModel(bestCkpt.path);
            await refreshStatus();
            await refreshModels();
            await refreshTraining();
          } catch (err) {
            alert(`Load failed: ${err.message}`);
          } finally {
            swapBtn.disabled = false;
          }
        });
        tr.lastElementChild.appendChild(swapBtn);
      }
      tt.appendChild(tr);
    }

    const dsStrip = $("tr-datasets-strip");
    dsStrip.innerHTML = "";
    for (const d of dsets) {
      const pill = document.createElement("span");
      pill.className = "pill";
      const tokStr = d.train_tokens ? `${(d.train_tokens / 1e6).toFixed(0)}M tok` : "";
      pill.textContent = `${d.name}: ${tokStr} (${d.train_mb} MB)`;
      dsStrip.appendChild(pill);
    }

    // Render recent jobs
    const jt = $("tr-jobs-tbody");
    jt.innerHTML = "";
    if (!jobs.length) {
      jt.innerHTML = `<tr><td colspan="4" style="color:var(--dim);">No jobs launched yet in this server session.</td></tr>`;
    } else {
      for (const j of jobs) {
        const cls = j.status === "running" || j.status === "succeeded" ? "up" : j.status === "stopping" ? "warn" : "down";
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${escapeHtml(j.job_id)}</td>
          <td><span class="badge ${cls}">${escapeHtml(j.status)}</span></td>
          <td class="mono">${j.elapsed_sec}s</td>
          <td></td>
        `;
        const logBtn = document.createElement("button");
        logBtn.className = "btn btn-sm";
        logBtn.textContent = "View Log";
        logBtn.addEventListener("click", () => viewJobLogSnapshot(j.run_id));
        tr.lastElementChild.appendChild(logBtn);
        jt.appendChild(tr);
      }
    }
  } catch (err) {
    setTrainingStatusStale(true);
    if ($("tr-launch-status")) $("tr-launch-status").textContent = `Training overview error: ${err.message}`;
  }
}

$("btn-refresh-training")?.addEventListener("click", refreshTraining);
$("btn-unload-model")?.addEventListener("click", async () => {
  try {
    await unloadModel();
    await refreshStatus();
    await refreshTraining();
  } catch (err) {
    $("tr-launch-status").textContent = `Unload failed: ${err.message}`;
  }
});
$("btn-stop-job")?.addEventListener("click", async () => {
  if (!activeStreamRunId) return;
  try {
    await stopTrainingJob(activeStreamRunId);
    setConsoleBadge("stopping");
    $("tr-launch-status").textContent = `Sent Ctrl+C (SIGINT) to ${activeStreamRunId} — waiting for atomic checkpoint save...`;
  } catch (err) {
    $("tr-launch-status").textContent = `Stop failed: ${err.message}`;
  }
});
$("btn-save-token")?.addEventListener("click", async () => {
  setAdminToken($("train-admin-token")?.value || "");
  await refreshTraining();
});
$("btn-clear-token")?.addEventListener("click", async () => {
  setAdminToken("");
  if ($("train-admin-token")) $("train-admin-token").value = "";
  await refreshTraining();
});
if ($("train-admin-token") && getAdminToken()) {
  $("train-admin-token").value = getAdminToken();
}

// Initial boot: auto-open SymonTraining control view when visited at /symontraining or matching hash
const initialMount = detectMountPrefix();
const initialHashView = (window.location.hash || "").replace(/^#/, "");
if (["training", "chat", "teach", "mcp", "admin", "home"].includes(initialHashView)) {
  switchView(initialHashView);
} else if (initialMount === "/symontraining") {
  switchView("training");
}
refreshStatus();
refreshModels();
refreshAdmin();
setInterval(refreshStatus, 8000);
// Fast 2-second real-time compute telemetry + live step counter poll while viewing SymonTraining
setInterval(async () => {
  const trView = $("view-training");
  if (!trView || !trView.classList.contains("active")) return;
  try {
    const live = await getTrainingLiveMetrics();
    renderComputeTelemetry(live.gpu, live.host, live.model);
    if (live.live_metrics?.metrics) renderTrainingMetrics(live.live_metrics.metrics);
    renderPortalJob(live.live_metrics?.job);
    setTrainingStatusStale(false);
  } catch {
    setTrainingStatusStale(true);
  }
}, 2500);

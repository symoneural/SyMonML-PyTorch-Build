/**
 * portal/js/hooks/api_hook.js — Pure HTTP/SSE Client Hook to engine/api (:9100).
 * Auto-detects subpath reverse proxy (e.g. https://symoneural.com/symontraining)
 * as well as local portal/server.py proxy, with optional custom override + Bearer token.
 */

const STORAGE_KEY = "symon_api_base";
const TOKEN_KEY = "symon_admin_token";

export function detectMountPrefix() {
  if (typeof window === "undefined") return "";
  const p = window.location.pathname || "/";
  for (const prefix of ["/symontraining", "/portal", "/administration"]) {
    if (p === prefix || p.startsWith(`${prefix}/`)) {
      return prefix;
    }
  }
  return "";
}

function defaultApiBase() {
  if (typeof window === "undefined" || !window.location?.origin || window.location.origin === "null") {
    return "http://127.0.0.1:9100";
  }
  return `${window.location.origin}${detectMountPrefix()}`;
}

export function getApiBase() {
  const saved = (localStorage.getItem(STORAGE_KEY) || "").trim();
  if (saved) {
    // Prevent stale localhost override from breaking HTTPS remote access (e.g. symoneural.com)
    const isRemote =
      typeof window !== "undefined" &&
      !["127.0.0.1", "localhost"].includes(window.location.hostname);
    if (isRemote && saved.startsWith("http://127.0.0.1")) {
      return defaultApiBase().replace(/\/+$/, "");
    }
    return saved.replace(/\/+$/, "");
  }
  return defaultApiBase().replace(/\/+$/, "");
}

export function setApiBase(url) {
  const clean = (url || "").trim().replace(/\/+$/, "");
  if (!clean) {
    localStorage.removeItem(STORAGE_KEY);
  } else {
    localStorage.setItem(STORAGE_KEY, clean);
  }
}

export function getAdminToken() {
  return (sessionStorage.getItem(TOKEN_KEY) || "").trim();
}

export function setAdminToken(token) {
  const clean = (token || "").trim();
  if (!clean) {
    sessionStorage.removeItem(TOKEN_KEY);
  } else {
    sessionStorage.setItem(TOKEN_KEY, clean);
  }
}

function authHeaders(extra = {}) {
  const tok = getAdminToken();
  return tok ? { Authorization: `Bearer ${tok}`, ...extra } : { ...extra };
}

async function apiJson(path, opts = {}) {
  const res = await fetch(`${getApiBase()}${path}`, {
    credentials: "same-origin",
    headers: authHeaders({ "Content-Type": "application/json", ...(opts.headers || {}) }),
    ...opts,
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  return data;
}

export const getHealth = () => apiJson("/health");
export const getAuthStatus = () => apiJson("/api/auth/status");
export const getModels = () => apiJson("/v1/models");
export const loadModel = (checkpoint) =>
  apiJson("/api/models/load", { method: "POST", body: JSON.stringify({ checkpoint }) });
export const unloadModel = () =>
  apiJson("/api/models/unload", { method: "POST" });

export const teachPair = (payload) =>
  apiJson("/api/teach", { method: "POST", body: JSON.stringify(payload) });

export const searchMemory = (q = "", limit = 50) =>
  apiJson(`/api/memory?q=${encodeURIComponent(q)}&limit=${limit}`);

export const getArtifacts = () => apiJson("/api/artifacts");
export const syncArtifacts = (action) =>
  apiJson("/api/artifacts/sync", { method: "POST", body: JSON.stringify({ action }) });

export const getAdminTelemetry = () => apiJson("/api/admin/telemetry");

// --- SymonTraining Remote Control API ---
export const getTrainingOverview = () => apiJson("/api/training/overview");
export const getTrainingLiveMetrics = () => apiJson("/api/training/metrics");
export const getTrainingJobs = (limit = 20) => apiJson(`/api/training/jobs?limit=${limit}`);
export const startTrainingJob = (payload) =>
  apiJson("/api/training/jobs", { method: "POST", body: JSON.stringify(payload) });
export const stopTrainingJob = (runId) =>
  apiJson(`/api/training/jobs/${encodeURIComponent(runId)}/stop`, { method: "POST" });
export const getTrainingJobLogs = (runId, tail = 400) =>
  apiJson(`/api/training/jobs/${encodeURIComponent(runId)}/logs?tail=${tail}`);

export async function streamTrainingJobLogs(runId, onLog, onDone, signal, onMetrics) {
  const res = await fetch(`${getApiBase()}/api/training/jobs/${encodeURIComponent(runId)}/stream`, {
    method: "GET",
    credentials: "same-origin",
    headers: authHeaders({ Accept: "text/event-stream" }),
    signal,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buf = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() || "";

    for (const raw of lines) {
      const line = raw.trim();
      if (!line.startsWith("data:")) continue;
      const body = line.slice(5).trim();
      if (!body) continue;
      try {
        const ev = JSON.parse(body);
        if (ev.type === "log" && ev.text && onLog) onLog(ev.text);
        if (ev.type === "metrics" && ev.metrics && onMetrics) onMetrics(ev.metrics);
        if (ev.type === "done" && onDone) onDone(ev.job);
      } catch {
        // ignore partial lines
      }
    }
  }
}

export async function streamChat(payload, onDelta, onDone) {
  const res = await fetch(`${getApiBase()}/v1/chat/completions`, {
    method: "POST",
    credentials: "same-origin",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ ...payload, stream: true }),
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buf = "";
  let usage = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() || "";

    for (const raw of lines) {
      const line = raw.trim();
      if (!line.startsWith("data:")) continue;
      const body = line.slice(5).trim();
      if (body === "[DONE]") continue;
      try {
        const chunk = JSON.parse(body);
        const delta = chunk.choices?.[0]?.delta?.content;
        if (delta) onDelta(delta);
        if (chunk.usage) usage = chunk.usage;
      } catch {
        // ignore partial keepalive lines
      }
    }
  }
  if (onDone) onDone(usage);
}

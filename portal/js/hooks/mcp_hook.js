/**
 * portal/js/hooks/mcp_hook.js — Pure HTTP JSON-RPC 2.0 Hook to bridges/mcp-outputs/symon-mcp (:9300).
 * Automatically uses same-origin reverse proxy at /symontraining or / when hosted via portal/server.py.
 */

const STORAGE_KEY = "symon_mcp_base";

function detectMountPrefix() {
  if (typeof window === "undefined") return "";
  const p = window.location.pathname || "/";
  for (const prefix of ["/symontraining", "/portal", "/administration"]) {
    if (p === prefix || p.startsWith(`${prefix}/`)) {
      return prefix;
    }
  }
  return "";
}

function defaultMcpBase() {
  if (typeof window === "undefined" || !window.location?.origin || window.location.origin === "null") {
    return "http://127.0.0.1:9300";
  }
  return `${window.location.origin}${detectMountPrefix()}`;
}

export function getMcpBase() {
  const saved = (localStorage.getItem(STORAGE_KEY) || "").trim();
  if (saved) {
    const isRemote =
      typeof window !== "undefined" &&
      !["127.0.0.1", "localhost"].includes(window.location.hostname);
    if (isRemote && saved.startsWith("http://127.0.0.1")) {
      return defaultMcpBase().replace(/\/+$/, "");
    }
    return saved.replace(/\/+$/, "");
  }
  return defaultMcpBase().replace(/\/+$/, "");
}

export function setMcpBase(url) {
  const clean = (url || "").trim().replace(/\/+$/, "");
  if (!clean) {
    localStorage.removeItem(STORAGE_KEY);
  } else {
    localStorage.setItem(STORAGE_KEY, clean);
  }
}

export async function getMcpHealth() {
  const base = getMcpBase();
  const isSameOrigin = typeof window !== "undefined" && base.startsWith(window.location.origin);
  const healthPath = isSameOrigin ? "/mcp/health" : "/health";
  const res = await fetch(`${base}${healthPath}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function mcpRpc(method, params = {}) {
  const res = await fetch(`${getMcpBase()}/mcp`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: Date.now(),
      method,
      params,
    }),
  });
  if (!res.ok) throw new Error(`MCP HTTP ${res.status}`);
  return res.json();
}

export const listMcpTools = () => mcpRpc("tools/list");
export const callMcpTool = (name, args = {}) => mcpRpc("tools/call", { name, arguments: args });

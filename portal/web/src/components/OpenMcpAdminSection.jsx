import React, { useEffect, useState } from "react";
import { reqJson } from "../utils/api.js";

const CATS = [
  { id: "chat", label: "Chat" },
  { id: "code", label: "Code" },
  { id: "image", label: "Image" },
];

export default function OpenMcpAdminSection({ initialRegistry = null, onRegistryChange }) {
  const [reg, setReg] = useState(initialRegistry);
  const [busyId, setBusyId] = useState("");
  const [probingId, setProbingId] = useState("");
  const [probeResults, setProbeResults] = useState({});
  const [scopeFilter, setScopeFilter] = useState("all");
  const [budgetDraft, setBudgetDraft] = useState(null);
  const [statusMsg, setStatusMsg] = useState({ text: "", kind: "" });

  useEffect(() => {
    if (initialRegistry && !reg) {
      setReg(initialRegistry);
      setBudgetDraft(initialRegistry.budgets || null);
    }
  }, [initialRegistry, reg]);

  async function refreshRegistry() {
    const res = await reqJson("/api/admin/open-mcp/registry");
    setReg(res);
    setBudgetDraft(res.budgets || null);
    onRegistryChange?.(res);
  }

  useEffect(() => {
    if (!reg) {
      refreshRegistry().catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function patchServer(serverId, patch) {
    setBusyId(serverId);
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson(`/api/admin/open-mcp/servers/${encodeURIComponent(serverId)}`, {
        method: "PUT",
        body: JSON.stringify(patch),
      });
      setReg(res);
      setBudgetDraft(res.budgets || null);
      onRegistryChange?.(res);
    } catch (err) {
      setStatusMsg({ text: err.message || String(err), kind: "err" });
    } finally {
      setBusyId("");
    }
  }

  async function probeServer(serverId) {
    setProbingId(serverId);
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson(`/api/admin/open-mcp/servers/${encodeURIComponent(serverId)}/probe`, {
        method: "POST",
      });
      setProbeResults((prev) => ({ ...prev, [serverId]: res }));
      if (res.registry) {
        setReg(res.registry);
        onRegistryChange?.(res.registry);
      }
    } catch (err) {
      setProbeResults((prev) => ({ ...prev, [serverId]: { ok: false, error: err.message || String(err) } }));
    } finally {
      setProbingId("");
    }
  }

  async function saveBudgets(e) {
    e.preventDefault();
    if (!budgetDraft) return;
    setBusyId("__budgets__");
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/open-mcp/budgets", {
        method: "PUT",
        body: JSON.stringify({
          max_calls_per_turn: Number(budgetDraft.max_calls_per_turn),
          max_exposed_tools: Number(budgetDraft.max_exposed_tools),
          max_chars_per_tool_result: Number(budgetDraft.max_chars_per_tool_result),
          max_total_evidence_chars: Number(budgetDraft.max_total_evidence_chars),
        }),
      });
      setBudgetDraft(res.budgets);
      setStatusMsg({ text: "Execution budgets updated.", kind: "ok" });
      await refreshRegistry();
    } catch (err) {
      setStatusMsg({ text: err.message || String(err), kind: "err" });
    } finally {
      setBusyId("");
    }
  }

  async function clearCache() {
    setBusyId("__cache__");
    setStatusMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/admin/open-mcp/cache/clear", { method: "POST" });
      setStatusMsg({ text: `Cleared ${res.cleared_entries || 0} cached Open MCP response(s).`, kind: "ok" });
      await refreshRegistry();
    } catch (err) {
      setStatusMsg({ text: err.message || String(err), kind: "err" });
    } finally {
      setBusyId("");
    }
  }

  const servers = reg?.servers || [];
  const stats = reg?.stats || {};
  const enabledCount = servers.filter((s) => s.enabled).length;
  const visibleServers = servers.filter((s) => {
    if (scopeFilter === "public") return (s.visibility || "public") === "public";
    if (scopeFilter === "admin") return s.visibility === "admin_only";
    if (scopeFilter === "chat" || scopeFilter === "code" || scopeFilter === "image") {
      return (s.categories || []).includes(scopeFilter);
    }
    return true;
  });

  return (
    <div id="open-mcp-management" data-open-mcp-registry="1" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="section-head section-head-stack">
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
          <span className="badge up">Keyless Public Intelligence</span>
          <span className="badge">CPU-Offloaded · SSRF Guarded</span>
          <span className="badge">Model-Controlled (Symon 27B)</span>
        </div>
        <h2>Open MCP &amp; Internet Intelligence Registry</h2>
        <p style={{ marginBottom: 0 }}>
          Unified gateway shared by <strong>Chat</strong>, <strong>Code</strong>, and <strong>Image</strong> interfaces.{" "}
          Unauthenticated public resources are strictly separated from private/admin execution services.
        </p>
      </div>

      {statusMsg.text && <div className={`notice ${statusMsg.kind}`}>{statusMsg.text}</div>}

      <div className="compact-card">
        <div className="ts-card-head">
          <div>
            <div className="kicker">Gateway Telemetry &amp; Cache Savings</div>
            <h3 style={{ margin: 0 }}>CPU Offload &amp; Execution Budgets</h3>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busyId === "__cache__"}
              onClick={clearCache}
            >
              {busyId === "__cache__" ? "Clearing..." : "Clear Cache"}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => refreshRegistry().catch(() => {})}
            >
              Refresh
            </button>
          </div>
        </div>

        <div className="admin-row-meta" style={{ marginTop: 10 }}>
          <span className="badge up">Enabled: {enabledCount}/{servers.length}</span>
          <span className="badge">Calls: {stats.total_calls ?? 0}</span>
          <span className="badge up">Cache Hit Rate: {stats.cache_hit_rate_pct ?? 0}%</span>
          <span className="badge">Cached Entries: {stats.cached_entries ?? 0}</span>
          <span className="badge up">Est. GPU Tokens Saved: {stats.estimated_gpu_tokens_saved ?? 0}</span>
          <span className="badge">Errors: {stats.error_count ?? 0}</span>
          <span className="badge">SSRF/Policy Blocked: {stats.blocked_count ?? 0}</span>
        </div>

        {budgetDraft && (
          <form onSubmit={saveBudgets} style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end", marginTop: 12 }}>
            <label className="field" style={{ minWidth: 130, marginBottom: 0 }}>
              <span>Max Calls / Turn</span>
              <input
                type="number"
                min={1}
                max={12}
                value={budgetDraft.max_calls_per_turn ?? 4}
                onChange={(e) => setBudgetDraft((p) => ({ ...p, max_calls_per_turn: e.target.value }))}
              />
            </label>
            <label className="field" style={{ minWidth: 130, marginBottom: 0 }}>
              <span>Top-K Tools / Turn</span>
              <input
                type="number"
                min={1}
                max={20}
                value={budgetDraft.max_exposed_tools ?? 6}
                onChange={(e) => setBudgetDraft((p) => ({ ...p, max_exposed_tools: e.target.value }))}
              />
            </label>
            <label className="field" style={{ minWidth: 150, marginBottom: 0 }}>
              <span>Max Chars / Result</span>
              <input
                type="number"
                min={300}
                max={12000}
                value={budgetDraft.max_chars_per_tool_result ?? 2600}
                onChange={(e) => setBudgetDraft((p) => ({ ...p, max_chars_per_tool_result: e.target.value }))}
              />
            </label>
            <label className="field" style={{ minWidth: 160, marginBottom: 0 }}>
              <span>Total Evidence Budget</span>
              <input
                type="number"
                min={600}
                max={24000}
                value={budgetDraft.max_total_evidence_chars ?? 7200}
                onChange={(e) => setBudgetDraft((p) => ({ ...p, max_total_evidence_chars: e.target.value }))}
              />
            </label>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busyId === "__budgets__"}>
              {busyId === "__budgets__" ? "Saving..." : "Save Budgets"}
            </button>
          </form>
        )}
      </div>

      <div className="filter-strip" role="group" aria-label="Filter Open MCP servers">
        {[
          { id: "all", label: `All (${servers.length})` },
          { id: "public", label: `Public Keyless (${servers.filter((s) => (s.visibility || "public") === "public").length})` },
          { id: "admin", label: `Admin / Restricted (${servers.filter((s) => s.visibility === "admin_only").length})` },
          { id: "chat", label: "Chat" },
          { id: "code", label: "Code" },
          { id: "image", label: "Image" },
        ].map((f) => (
          <button
            key={f.id}
            type="button"
            className={`btn btn-sm ${scopeFilter === f.id ? "btn-primary" : ""}`}
            onClick={() => setScopeFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div className="admin-list">
        {visibleServers.map((s) => {
          const pr = probeResults[s.id];
          const h = s.health || {};
          const cats = s.categories || [];
          return (
            <div
              key={s.id}
              className="admin-row"
              data-open-mcp-server={s.id}
              data-server-enabled={s.enabled ? "1" : "0"}
            >
              <div className="admin-row-main">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div className="admin-row-title">
                    {s.name}{" "}
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>({s.id})</span>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    <button
                      type="button"
                      className={`btn btn-sm ${s.enabled ? "btn-primary" : ""}`}
                      disabled={busyId === s.id}
                      onClick={() => patchServer(s.id, { enabled: !s.enabled })}
                    >
                      {s.enabled ? "Enabled" : "Disabled"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={probingId === s.id}
                      onClick={() => probeServer(s.id)}
                    >
                      {probingId === s.id ? "Probing..." : "Test Connection"}
                    </button>
                  </div>
                </div>

                <div className="admin-row-meta" style={{ marginTop: 4 }}>
                  <span className={`badge ${h.status === "healthy" ? "up" : h.status === "error" ? "err" : ""}`}>
                    {h.status || "unprobed"}
                    {s.avg_latency_ms ? ` (${s.avg_latency_ms}ms)` : ""}
                  </span>
                  <span className="badge">{s.transport}</span>
                  <span className="badge">{s.auth_status}</span>
                  <span className={`badge ${s.visibility === "admin_only" ? "warn" : "up"}`}>
                    {s.visibility === "admin_only" ? "admin-only" : "public"}
                  </span>
                  <span className="badge">{s.read_only ? "read-only" : "write-gated"}</span>
                  {s.requires_user_approval && <span className="badge warn">approval-required</span>}
                  <span className="badge">rpm: {s.rate_limit_rpm}</span>
                  <span className="badge">ttl: {s.cache_ttl_sec}s</span>
                  <span className="badge">{s.license}</span>
                </div>

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6, alignItems: "center" }}>
                  <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>Categories:</span>
                  {CATS.map((cat) => {
                    const active = cats.includes(cat.id);
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        className={`btn btn-sm ${active ? "btn-primary" : ""}`}
                        style={{ minHeight: 26, padding: "2px 8px", fontSize: 11.5 }}
                        disabled={busyId === s.id}
                        onClick={() => {
                          const next = active ? cats.filter((c) => c !== cat.id) : [...cats, cat.id];
                          patchServer(s.id, { categories: next });
                        }}
                      >
                        {cat.label}
                      </button>
                    );
                  })}
                  <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginLeft: 4 }}>
                    {s.endpoint}
                  </span>
                </div>

                <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--fg-secondary)" }}>{s.description}</p>

                {Array.isArray(s.discovered_tools) && s.discovered_tools.length > 0 && (
                  <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", marginTop: 4 }}>
                    Discovered tools ({s.discovered_tools.length}): {s.discovered_tools.map((t) => t.name).join(", ")}
                  </div>
                )}

                {pr && (
                  <div style={{ marginTop: 6 }}>
                    <span className={`badge ${pr.ok ? "up" : "err"}`}>
                      {pr.ok
                        ? `PROBE OK · ${pr.latency_ms}ms · ${pr.discovered_count} tools`
                        : `PROBE FAILED · ${pr.error || "error"}`}
                    </span>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

import React, { useEffect, useRef, useState } from "react";

const STORAGE_KEY = "symonchat.plugin-directory.v1";

const TOOL_TYPE_FILTERS = [
  { id: "all", label: "All Tools" },
  { id: "mcp", label: "MCP" },
  { id: "plugin", label: "Plugins" },
  { id: "connector", label: "Connectors" },
  { id: "agent", label: "Agents" },
];

const WORKSPACE_PLUGINS = [
  {
    name: "RavenCalc",
    tool_type: "plugin",
    description: "Deterministic SymPy calculus, equation solver, algebra & interactive graphing",
  },
  {
    name: "Suggest & Feedback (/suggest)",
    tool_type: "plugin",
    description: "Zero-token feature requests, bugs, improvements & feedback inbox",
  },
  {
    name: "Core MCP",
    tool_type: "mcp",
    description: "Status, models & memory search",
  },
  {
    name: "Stickers, SVGs & Images",
    tool_type: "plugin",
    description: "Ask directly in chat for transparent PNG stickers, photo cutouts, SVG badges, or generated images",
  },
  {
    name: "Code & Artifacts",
    tool_type: "plugin",
    description: "Runnable code, multi-turn debugging & interactive HTML/JS Canvas previews",
  },
];

function loadSavedPlugins() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item) =>
          item &&
          typeof item.name === "string" &&
          typeof item.url === "string" &&
          typeof item.description === "string"
      )
      .slice(0, 50);
  } catch {
    return [];
  }
}

function formatTypeTag(rawType) {
  const t = String(rawType || "plugin").toLowerCase();
  if (t === "mcp") return "MCP";
  if (t === "agent") return "AGENT";
  if (t === "connector") return "CONNECTOR";
  return "PLUGIN";
}

export default function PluginPickerDialog({
  open,
  onClose,
  authenticated = false,
  onOpenDot,
  onOpenRavenCalc,
  onQuickPrompt,
  onStartSuggest,
  mcpPrivacyMode = "standard",
  onPrivacyModeChange = null,
}) {
  const dialogRef = useRef(null);
  const [customMode, setCustomMode] = useState(false);
  const [scope, setScope] = useState("workspace");
  const [typeFilter, setTypeFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [saved, setSaved] = useState(loadSavedPlugins);
  const [status, setStatus] = useState("");
  const [name, setName] = useState("");
  const [toolType, setToolType] = useState("plugin");
  const [description, setDescription] = useState("");
  const [urlInput, setUrlInput] = useState("");
  const [serverConnectors, setServerConnectors] = useState({
    loaded: false,
    loading: false,
    state: "",
    connectors: [],
    note: "",
    error: "",
  });
  const [openMcpPublic, setOpenMcpPublic] = useState([]);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      setCustomMode(false);
      setStatus("");
      dlg.showModal();
    } else if (!open && dlg.open) {
      dlg.close();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setServerConnectors((prev) => ({ ...prev, loading: true, error: "" }));
    fetch("/api/chat/open-mcp/catalog", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (alive && d && Array.isArray(d.servers)) {
          setOpenMcpPublic(d.servers);
        }
      })
      .catch(() => {});
    fetch("/api/chat/connectors", { credentials: "same-origin" })
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!alive) return;
        if (res.status === 401) {
          setServerConnectors({
            loaded: true,
            loading: false,
            state: "needs_sign_in",
            connectors: [],
            note: data.detail || "Sign in to view session tool status.",
            error: "",
          });
          return;
        }
        if (!res.ok) {
          setServerConnectors({
            loaded: true,
            loading: false,
            state: "unavailable",
            connectors: [],
            note: "",
            error: data.detail || `HTTP ${res.status}`,
          });
          return;
        }
        setServerConnectors({
          loaded: true,
          loading: false,
          state: "ok",
          connectors: Array.isArray(data.connectors) ? data.connectors : [],
          note: data.note || "",
          error: "",
        });
      })
      .catch(() => {
        if (!alive) return;
        setServerConnectors({
          loaded: true,
          loading: false,
          state: "unavailable",
          connectors: [],
          note: "",
          error: "Could not reach Symon's tool gateway endpoint.",
        });
      });
    return () => {
      alive = false;
    };
  }, [open, authenticated]);

  function persist(next) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      setSaved(next);
      return true;
    } catch {
      setStatus("This browser did not allow saving.");
      return false;
    }
  }

  function handleRemove(target) {
    if (!persist(saved.filter((item) => item !== target))) return;
    setStatus("Tool bookmark removed.");
  }

  function handleSave(e) {
    e.preventDefault();
    const cleanName = name.trim();
    const cleanDesc = description.trim();
    let parsedUrl;
    try {
      parsedUrl = new URL(urlInput.trim());
    } catch {
      setStatus("Enter a valid HTTPS URL.");
      return;
    }
    if (
      !cleanName ||
      parsedUrl.protocol !== "https:" ||
      parsedUrl.username ||
      parsedUrl.password ||
      parsedUrl.search ||
      parsedUrl.hash
    ) {
      setStatus("Enter a name and an HTTPS URL without credentials, query parameters, or a fragment.");
      return;
    }
    if (saved.some((item) => item.url === parsedUrl.href)) {
      setStatus("This tool endpoint is already saved.");
      return;
    }
    if (saved.length >= 50) {
      setStatus("Remove a saved tool before adding another.");
      return;
    }
    if (
      !persist([
        ...saved,
        {
          name: cleanName,
          tool_type: toolType,
          description: cleanDesc,
          url: parsedUrl.href,
        },
      ])
    ) {
      return;
    }
    setName("");
    setDescription("");
    setUrlInput("");
    setQuery("");
    setScope("personal");
    setTypeFilter("all");
    setCustomMode(false);
    setStatus("Tool saved. Not connected to chat.");
  }

  const q = query.trim().toLowerCase();
  const matchesType = (rawType) =>
    typeFilter === "all" || String(rawType || "plugin").toLowerCase() === typeFilter;

  const filteredServerTools = serverConnectors.connectors.filter(
    (c) =>
      matchesType(c.tool_type || "connector") &&
      (!q || [c.label, c.detail, c.tool_type, c.id].join(" ").toLowerCase().includes(q))
  );

  const publicCatalogItems = openMcpPublic
    .filter((s) => s.enabled)
    .map((s) => ({
      name: s.name,
      tool_type: "mcp",
      description: `${s.description || ""} [${(s.categories || []).join(", ")}]`.trim(),
      url: s.license || s.transport,
    }));

  const items = scope === "workspace" ? WORKSPACE_PLUGINS : scope === "personal" ? saved : publicCatalogItems;
  const matches = items.filter(
    (item) =>
      matchesType(item.tool_type || "plugin") &&
      (!q || [item.name, item.description, item.url, item.tool_type].join(" ").toLowerCase().includes(q))
  );
  const emptyText =
    q && items.length
      ? "No matching tools."
      : scope === "public"
      ? "No public tool catalog configured yet."
      : "No saved browser tools in this filter.";

  return (
    <dialog
      ref={dialogRef}
      id="sc-plugins"
      className="plugin-sheet"
      aria-labelledby="sc-plugins-title"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current) onClose();
      }}
    >
      <header className="plugin-head">
        <div>
          <h2 id="sc-plugins-title">Tools</h2>
          <span style={{ fontSize: 12, color: "var(--fg-tertiary)" }}>
            Filter workspace, connected &amp; public tools by type
          </span>
        </div>
        <button className="btn btn-sm" type="button" id="sc-plugins-close" onClick={onClose}>
          Close
        </button>
      </header>

      <div className="tool-type-strip composer-seg-group" role="group" aria-label="Filter tools by type">
        {TOOL_TYPE_FILTERS.map((f) => (
          <button
            key={f.id}
            type="button"
            className={`composer-pill-btn ${typeFilter === f.id ? "active" : ""}`}
            data-tool-type-filter={f.id}
            aria-pressed={String(typeFilter === f.id)}
            onClick={() => setTypeFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {onPrivacyModeChange && (
        <section className="connector-status-box" aria-label="Tool privacy setting">
          <div className="connector-status-head" style={{ marginBottom: 6 }}>
            <span className="kicker" style={{ margin: 0 }}>Tool Egress Privacy</span>
            <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
              {mcpPrivacyMode}
            </span>
          </div>
          <div className="composer-seg-group" role="group" aria-label="Tool egress mode" style={{ flexWrap: "wrap", borderRadius: 12 }}>
            {[
              { id: "standard", label: "Web + MCP" },
              { id: "direct_web", label: "Direct Web" },
              { id: "zero_egress", label: "Local Only" },
              { id: "offline", label: "Tools Off" },
            ].map((p) => (
              <button
                key={p.id}
                type="button"
                data-privacy-mode={p.id}
                className={`composer-pill-btn ${mcpPrivacyMode === p.id ? "active" : ""}`}
                aria-pressed={String(mcpPrivacyMode === p.id)}
                onClick={() => onPrivacyModeChange(p.id)}
              >
                {p.label}
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="connector-status-box" aria-label="Session tools" data-connector-panel="true">
        <div className="connector-status-head">
          <span className="kicker" style={{ margin: 0 }}>Connected Tools</span>
          <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
            {serverConnectors.loading ? "checking..." : "read-only"}
          </span>
        </div>
        {serverConnectors.state === "needs_sign_in" && (
          <p className="plugin-help" style={{ margin: "6px 0 0" }}>
            <strong>Needs sign-in:</strong> {serverConnectors.note}
          </p>
        )}
        {serverConnectors.error && (
          <p className="plugin-help" style={{ margin: "6px 0 0", color: "var(--red)" }}>
            <strong>Unavailable:</strong> {serverConnectors.error}
          </p>
        )}
        {filteredServerTools.length > 0 && (
          <ul className="connector-status-list">
            {filteredServerTools.map((c) => {
              const labelMap = {
                not_configured: "Not configured",
                needs_sign_in: "Needs sign-in",
                unavailable: "Unavailable",
                connected: "Connected",
              };
              const toneClass =
                c.state === "connected" ? "up" : c.state === "unavailable" ? "err" : "warn";
              const typeTag = formatTypeTag(c.tool_type || "connector");
              return (
                <li
                  key={c.id}
                  className="connector-status-row"
                  data-connector-id={c.id}
                  data-connector-state={c.state}
                  data-tool-type={String(c.tool_type || "connector").toLowerCase()}
                >
                  <div className="connector-status-row-top">
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong>{c.label}</strong>
                      <span className="badge">{typeTag}</span>
                    </div>
                    <span className={`badge ${toneClass}`}>{labelMap[c.state] || c.state}</span>
                  </div>
                  <p className="plugin-help" style={{ margin: "4px 0 0" }}>{c.detail}</p>
                  {c.state === "connected" && c.id === "symon_suggest" && onStartSuggest && (
                    <div style={{ marginTop: 6 }}>
                      <button
                        id="btn-tools-start-suggest"
                        type="button"
                        className="code-card-btn accent"
                        onClick={() => {
                          onClose?.();
                          onStartSuggest();
                        }}
                      >
                        Start /suggest
                      </button>
                    </div>
                  )}
                  {c.state === "connected" && c.id === "symon_dot_agent" && onOpenDot && (
                    <div style={{ marginTop: 6 }}>
                      <button
                        type="button"
                        className="code-card-btn"
                        onClick={() => {
                          onClose?.();
                          onOpenDot();
                        }}
                      >
                        Open Tool
                      </button>
                    </div>
                  )}
                  {c.state === "connected" && c.id === "symon_ravencalc" && (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                      {onOpenRavenCalc && (
                        <button
                          id="btn-tools-open-ravencalc"
                          type="button"
                          className="code-card-btn accent"
                          onClick={() => {
                            onClose?.();
                            onOpenRavenCalc();
                          }}
                        >
                          Open in Chat
                        </button>
                      )}
                      <a
                        className="code-card-btn"
                        href="/calculate/"
                        onClick={onClose}
                      >
                        Standalone ↗
                      </a>
                    </div>
                  )}
                  {c.state === "connected" && c.id === "symon_sigil_studio" && onQuickPrompt && (
                    <div style={{ marginTop: 6 }}>
                      <button
                        type="button"
                        className="code-card-btn accent"
                        onClick={() => {
                          onClose?.();
                          onQuickPrompt("Create a minimalist SVG badge for Symon 27B");
                        }}
                      >
                        Try Example
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {serverConnectors.loaded && serverConnectors.connectors.length > 0 && filteredServerTools.length === 0 && (
          <p className="plugin-help" style={{ margin: "6px 0 0" }}>
            No gateway tools match this type/search filter.
          </p>
        )}
      </section>

      <div className="plugin-actions">
        <div className="composer-seg-group" role="group" aria-label="Directory mode">
          <button
            className={`composer-pill-btn ${!customMode ? "active" : ""}`}
            type="button"
            id="sc-plugins-browse"
            aria-pressed={String(!customMode)}
            onClick={() => {
              setCustomMode(false);
              setStatus("");
            }}
          >
            Browse
          </button>
          <button
            className={`composer-pill-btn ${customMode ? "active" : ""}`}
            type="button"
            id="sc-plugins-custom"
            aria-pressed={String(customMode)}
            onClick={() => {
              setCustomMode(true);
              setStatus("");
            }}
          >
            + Custom
          </button>
        </div>

        {!customMode && (
          <div className="plugin-tabs composer-seg-group" role="group" aria-label="Tool scope">
            {[
              { id: "public", label: "Public" },
              { id: "workspace", label: "Built-in" },
              { id: "personal", label: "Saved" },
            ].map((tab) => (
              <button
                key={tab.id}
                className={`composer-pill-btn ${scope === tab.id ? "active" : ""}`}
                type="button"
                data-plugin-scope={tab.id}
                aria-pressed={String(scope === tab.id)}
                onClick={() => setScope(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {!customMode ? (
        <section id="sc-plugins-directory" aria-label="Tool directory">
          <input
            className="plugin-search"
            id="sc-plugins-search"
            type="search"
            aria-label="Search tools"
            placeholder="Search tools…"
            maxLength={100}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <ul id="sc-plugins-list" className="plugin-list">
            {matches.map((item) => (
              <li key={item.url || item.name} data-tool-type={String(item.tool_type || "plugin").toLowerCase()}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <strong>{item.name}</strong>
                  <span className="badge">{formatTypeTag(item.tool_type || "plugin")}</span>
                </div>
                {item.description && <p>{item.description}</p>}
                {item.url && <p className="mono">{item.url}</p>}
                {scope === "personal" && (
                  <button
                    type="button"
                    className="code-card-btn"
                    aria-label={`Remove ${item.name}`}
                    onClick={() => handleRemove(item)}
                  >
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
          {matches.length === 0 && (
            <p id="sc-plugins-empty" className="plugin-help">
              {emptyText}
            </p>
          )}
        </section>
      ) : (
        <form id="sc-plugins-form" onSubmit={handleSave}>
          <label className="field">
            <span>Name</span>
            <input
              id="sc-plugin-name"
              required
              maxLength={80}
              placeholder="Custom Tool"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Tool Type</span>
            <select
              id="sc-plugin-type"
              className="select-field"
              value={toolType}
              onChange={(e) => setToolType(e.target.value)}
            >
              <option value="plugin">Plugin</option>
              <option value="mcp">MCP Endpoint</option>
              <option value="connector">Connector</option>
              <option value="agent">Agent</option>
            </select>
          </label>
          <label className="field">
            <span>Description (optional)</span>
            <input
              id="sc-plugin-description"
              maxLength={200}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Tool HTTPS URL</span>
            <input
              id="sc-plugin-url"
              type="url"
              inputMode="url"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={500}
              required
              placeholder="https://example.com/mcp"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
            />
          </label>
          <p className="plugin-help">
            Saved in this browser only. This does not connect the tool to chat. Do not enter credentials or tokens.
          </p>
          <button className="btn btn-primary" type="submit">
            Save tool
          </button>
        </form>
      )}

      <p id="sc-plugins-message" className="plugin-message" role="status">
        {status}
      </p>
    </dialog>
  );
}

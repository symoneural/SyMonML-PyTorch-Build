import React, { useEffect, useRef, useState } from "react";

const STORAGE_KEY = "symonchat.plugin-directory.v1";
const WORKSPACE_PLUGINS = [
  {
    name: "Symon MCP",
    description: "Workspace bridge for Symon tools. Chat activation is not configured in this picker.",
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

export default function PluginPickerDialog({ open, onClose, authenticated = false }) {
  const dialogRef = useRef(null);
  const [customMode, setCustomMode] = useState(false);
  const [scope, setScope] = useState("workspace");
  const [query, setQuery] = useState("");
  const [saved, setSaved] = useState(loadSavedPlugins);
  const [status, setStatus] = useState("");
  const [name, setName] = useState("");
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
            note: data.detail || "Sign in to view session connector status.",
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
          error: "Could not reach Symon's connector status endpoint.",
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
    setStatus("Server removed.");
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
      setStatus("This server is already saved.");
      return;
    }
    if (saved.length >= 50) {
      setStatus("Remove a saved server before adding another.");
      return;
    }
    if (!persist([...saved, { name: cleanName, description: cleanDesc, url: parsedUrl.href }])) return;
    setName("");
    setDescription("");
    setUrlInput("");
    setQuery("");
    setScope("personal");
    setCustomMode(false);
    setStatus("Server saved. Not connected to chat.");
  }

  const q = query.trim().toLowerCase();
  const items = scope === "workspace" ? WORKSPACE_PLUGINS : scope === "personal" ? saved : [];
  const matches = items.filter((item) =>
    [item.name, item.description, item.url].join(" ").toLowerCase().includes(q)
  );
  const emptyText =
    q && items.length
      ? "No matching plugins."
      : scope === "public"
      ? "No public catalog is configured."
      : "No saved servers.";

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
        <h2 id="sc-plugins-title">Plugins &amp; Connectors</h2>
        <button className="btn btn-sm" type="button" id="sc-plugins-close" onClick={onClose}>
          Close
        </button>
      </header>

      <section className="connector-status-box" aria-label="Server connector status" data-connector-panel="true">
        <div className="connector-status-head">
          <span className="kicker" style={{ margin: 0 }}>Server Session Connectors (Verified)</span>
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
        {serverConnectors.connectors.length > 0 && (
          <ul className="connector-status-list">
            {serverConnectors.connectors.map((c) => {
              const labelMap = {
                not_configured: "Not configured",
                needs_sign_in: "Needs sign-in",
                unavailable: "Unavailable",
                connected: "Connected",
              };
              const toneClass =
                c.state === "connected" ? "up" : c.state === "unavailable" ? "err" : "warn";
              return (
                <li key={c.id} className="connector-status-row" data-connector-id={c.id} data-connector-state={c.state}>
                  <div className="connector-status-row-top">
                    <strong>{c.label}</strong>
                    <span className={`badge ${toneClass}`}>{labelMap[c.state] || c.state}</span>
                  </div>
                  <p className="plugin-help" style={{ margin: "4px 0 0" }}>{c.detail}</p>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <div className="plugin-actions">
        <button
          className="btn btn-sm"
          type="button"
          id="sc-plugins-browse"
          aria-pressed={String(!customMode)}
          onClick={() => {
            setCustomMode(false);
            setStatus("");
          }}
        >
          Browse plugins
        </button>
        <button
          className="btn btn-sm"
          type="button"
          id="sc-plugins-custom"
          aria-pressed={String(customMode)}
          onClick={() => {
            setCustomMode(true);
            setStatus("");
          }}
        >
          Add custom MCP server
        </button>
      </div>

      {!customMode ? (
        <section id="sc-plugins-directory" aria-label="Plugin directory">
          <input
            className="plugin-search"
            id="sc-plugins-search"
            type="search"
            aria-label="Search plugins"
            placeholder="Search plugins"
            maxLength={100}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="plugin-tabs" role="group" aria-label="Plugin scope">
            {[
              { id: "public", label: "Public" },
              { id: "workspace", label: "SyMoNeuRaL" },
              { id: "personal", label: "Personal" },
            ].map((tab) => (
              <button
                key={tab.id}
                className="btn btn-sm"
                type="button"
                data-plugin-scope={tab.id}
                aria-pressed={String(scope === tab.id)}
                onClick={() => setScope(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <ul id="sc-plugins-list" className="plugin-list">
            {matches.map((item) => (
              <li key={item.url || item.name}>
                <strong>{item.name}</strong>
                {item.description && <p>{item.description}</p>}
                {item.url && <p className="mono">{item.url}</p>}
                {scope === "personal" && (
                  <button
                    type="button"
                    className="btn btn-sm"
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
            <span>Description (optional)</span>
            <input
              id="sc-plugin-description"
              maxLength={200}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label className="field">
            <span>MCP server URL</span>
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
            Saved in this browser only. This does not connect the server to chat. Do not enter credentials or tokens.
          </p>
          <button className="btn btn-primary" type="submit">
            Save server
          </button>
        </form>
      )}

      <p id="sc-plugins-message" className="plugin-message" role="status">
        {status}
      </p>
    </dialog>
  );
}

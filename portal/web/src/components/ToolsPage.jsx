import React, { useCallback, useEffect, useState } from "react";
import McpConnectCard from "./McpConnectCard.jsx";

const MCP_API = "/api/chat/custom-mcp";
const TABS = [
  { id: "agents", label: "Agents" },
  { id: "skills", label: "Skills" },
  { id: "connectors", label: "Connectors" },
];
// Shown before sign-in (the live list comes from /api/chat/connectors).
const GUEST_SKILLS = [
  { id: "symon_ravencalc", label: "RavenCalc", detail: "Exact math, calculus and interactive graphs" },
  { id: "symon_sigil_studio", label: "Stickers, SVGs & Images", detail: "Ask in chat for stickers, cutouts, SVG badges or images" },
  { id: "symon_code_workbench", label: "Code & Artifacts", detail: "Runnable code, debugging and HTML/JS previews" },
  { id: "symon_suggest", label: "Suggest & Feedback", detail: "Feature requests, bugs and feedback (0 tokens)" },
];
const GUEST_AGENTS = [{ id: "symon_dot_agent", label: "Symon Dot", detail: "Persistent agent that works on tasks for you" }];

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function Avatar({ name }) {
  const label = String(name || "?").trim();
  let hue = 0;
  for (const ch of label) hue = (hue * 31 + ch.charCodeAt(0)) % 360;
  return (
    <span className="tools-avatar" style={{ background: `hsl(${hue} 45% 32%)` }} aria-hidden="true">
      {label.charAt(0).toUpperCase()}
    </span>
  );
}

function Row({ name, description, action, actionLabel, onAction, onOpen, actionId, toolId }) {
  return (
    <li className="tools-row" data-tool-id={toolId || undefined}>
      <button type="button" className="tools-row-main" onClick={onOpen || onAction} disabled={!onOpen && !onAction}>
        <Avatar name={name} />
        <span className="tools-row-text">
          <span className="tools-row-name">{name}</span>
          {description ? <span className="tools-row-desc">{description}</span> : null}
        </span>
      </button>
      {action === "add" && (
        <button type="button" className="tools-row-action" aria-label={actionLabel || `Add ${name}`} onClick={onAction}>
          +
        </button>
      )}
      {action === "on" && (
        <span className="tools-row-action is-on" aria-label={`${name} is on`} title="On">
          ✓
        </span>
      )}
      {action === "open" && (
        <button id={actionId} type="button" className="tools-row-action is-text" onClick={onAction}>
          {actionLabel || "Open"}
        </button>
      )}
    </li>
  );
}

function Section({ title, children }) {
  const items = React.Children.toArray(children).filter(Boolean);
  if (items.length === 0) return null;
  return (
    <section className="tools-section">
      <h2>{title}</h2>
      <ul className="tools-grid">{items}</ul>
    </section>
  );
}

const matches = (q, ...fields) => !q || fields.join(" ").toLowerCase().includes(q);

export default function ToolsPage({
  open,
  onClose,
  authenticated = false,
  notice = "",
  onOpenDot,
  onOpenRavenCalc,
  onQuickPrompt,
  onStartSuggest,
}) {
  const [tab, setTab] = useState("connectors");
  const [query, setQuery] = useState("");
  const [addMenu, setAddMenu] = useState(false);
  const [modal, setModal] = useState(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [sessionTools, setSessionTools] = useState([]);
  const [mine, setMine] = useState([]);
  const [form, setForm] = useState({ name: "", url: "", consent: false });

  const load = useCallback(async () => {
    if (!authenticated) {
      setSessionTools([]);
      setMine([]);
      return;
    }
    apiJson("/api/chat/connectors").then((d) => setSessionTools(d.connectors || [])).catch(() => setSessionTools([]));
    apiJson(`${MCP_API}/servers`).then((d) => setMine(d.servers || [])).catch(() => setMine([]));
  }, [authenticated]);

  useEffect(() => {
    if (!open) return;
    setStatus(notice || "");
    if (notice) setTab("connectors");
    load();
  }, [open, notice, load]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (modal) setModal(null);
      else if (addMenu) setAddMenu(false);
      else onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, modal, addMenu, onClose]);

  if (!open) return null;
  const q = query.trim().toLowerCase();
  // Only servers you're actually connected to (or that need no sign-in) are listed as yours.
  const connected = mine.filter((s) => s.enabled && (s.status === "connected" || s.status === "ready"));

  async function preview(body) {
    if (!authenticated) {
      setStatus("Sign in to add connectors.");
      return;
    }
    setBusy(true);
    setStatus("Reading what it offers…");
    try {
      const data = await apiJson(`${MCP_API}/preview`, { method: "POST", body: JSON.stringify(body) });
      setModal({ type: "preview", card: data.card });
      setStatus("");
    } catch (err) {
      setStatus(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function serverAction(server, action) {
    setBusy(true);
    try {
      if (action === "remove") {
        await apiJson(`${MCP_API}/servers/${server.id}`, { method: "DELETE" });
        setStatus(`Removed ${server.name}.`);
      } else {
        const d = await apiJson(`${MCP_API}/servers/${server.id}/${action}`, { method: "POST" });
        setStatus(action === "disconnect" ? `Disconnected ${server.name}.` : `${server.name}: ${d.server.tools_count} tools.`);
      }
      setModal(null);
      load();
    } catch (err) {
      setStatus(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function addCustom(e) {
    e.preventDefault();
    setBusy(true);
    setStatus("Checking the server…");
    try {
      const d = await apiJson(`${MCP_API}/servers`, {
        method: "POST",
        body: JSON.stringify({ name: form.name.trim(), url: form.url.trim(), description: "", consent: form.consent }),
      });
      if (d.server.auth_mode === "oauth") {
        const start = await apiJson(`${MCP_API}/servers/${d.server.id}/oauth/start`, { method: "POST" });
        window.location.assign(start.authorization_url);
        return;
      }
      setForm({ name: "", url: "", consent: false });
      setModal(null);
      setStatus(`Added ${d.server.name}.`);
      load();
    } catch (err) {
      setStatus(err.message);
    } finally {
      setBusy(false);
    }
  }

  const skillAction = {
    symon_ravencalc: onOpenRavenCalc,
    symon_suggest: onStartSuggest,
    symon_sigil_studio: onQuickPrompt ? () => onQuickPrompt("Create a minimalist SVG badge for Symon 27B") : null,
  };
  const runAndClose = (fn) => (fn ? () => { onClose?.(); fn(); } : null);
  const agents = authenticated ? sessionTools.filter((c) => c.tool_type === "agent" && c.state === "connected") : GUEST_AGENTS;
  const skills = authenticated
    ? sessionTools.filter((c) => (c.tool_type === "plugin" || c.tool_type === "mcp") && c.state === "connected")
    : GUEST_SKILLS;

  return (
    <div id="sc-tools" className="tools-page" role="region" aria-label="Tools">
      <div className="tools-page-inner">
        <header className="tools-head">
          <h1>Tools</h1>
          <div className="tools-head-actions">
            <input
              className="tools-search"
              type="search"
              placeholder="Search tools"
              aria-label="Search tools"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="tools-add-wrap">
              <button id="sc-tools-add" type="button" className="tools-add-btn" aria-expanded={String(addMenu)} onClick={() => setAddMenu((v) => !v)}>
                Add ▾
              </button>
              {addMenu && (
                <div className="tools-add-menu" role="menu">
                  <button
                    id="sc-tools-add-custom"
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAddMenu(false);
                      setModal({ type: "add" });
                    }}
                  >
                    Add custom MCP server
                  </button>
                </div>
              )}
            </div>
            <button id="sc-tools-close" type="button" className="tools-close" aria-label="Close tools" onClick={onClose}>
              ✕
            </button>
          </div>
        </header>

        <div className="tools-tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.id}
              id={`sc-tools-tab-${t.id}`}
              type="button"
              role="tab"
              aria-selected={String(tab === t.id)}
              className={tab === t.id ? "active" : ""}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {status && (
          <p id="sc-tools-message" className="tools-status" role="status">
            {status}
          </p>
        )}

        {tab === "agents" && (
          <Section title="Agents">
            {agents
              .filter((a) => matches(q, a.label, a.detail))
              .map((a) => {
                const fn = a.id === "symon_dot_agent" ? onOpenDot : null;
                return (
                  <Row
                    key={a.id}
                    name={a.label}
                    description={a.detail}
                    action={fn ? "open" : "on"}
                    onAction={runAndClose(fn)}
                  />
                );
              })}
          </Section>
        )}

        {tab === "skills" && (
          <Section title="Skills">
            {skills
              .filter((s) => matches(q, s.label, s.detail))
              .map((s) => {
                const fn = skillAction[s.id];
                return (
                  <Row
                    key={s.id}
                    name={s.label}
                    description={s.detail}
                    action={fn ? "open" : "on"}
                    actionLabel={s.id === "symon_suggest" ? "Start" : "Open"}
                    actionId={s.id === "symon_suggest" ? "btn-tools-start-suggest" : undefined}
                    toolId={s.id}
                    onAction={runAndClose(fn)}
                  />
                );
              })}
          </Section>
        )}

        {tab === "connectors" && (
          <>
            <Section title="Your connectors">
              {connected
                .filter((s) => matches(q, s.name, s.description, s.url))
                .map((s) => (
                  <Row
                    key={s.id}
                    toolId={s.server_id}
                    name={s.name}
                    description={s.description || `${s.tools_count} tools · ${new URL(s.url).host}`}
                    action="on"
                    onOpen={() => setModal({ type: "manage", server: s })}
                  />
                ))}
            </Section>
            {q && authenticated && (
              <Section title="More">
                <Row
                  name={`Find “${query.trim()}”`}
                  description="Search the MCP Registry for a server"
                  action="add"
                  onAction={() => preview({ service: query.trim() })}
                />
              </Section>
            )}
            {connected.length === 0 && !q && (
              <p id="sc-tools-empty" className="tools-empty">
                {authenticated
                  ? "No connectors yet. Search for a service above, or use Add."
                  : "Sign in to add connectors."}
              </p>
            )}
          </>
        )}
      </div>

      {modal && (
        <div className="tools-modal-backdrop" onClick={(e) => e.target === e.currentTarget && setModal(null)}>
          <div className="tools-modal" role="dialog" aria-modal="true">
            <button id="sc-tools-modal-close" type="button" className="tools-close tools-modal-close" aria-label="Close" onClick={() => setModal(null)}>
              ✕
            </button>
            {modal.type === "preview" && (
              <McpConnectCard
                card={modal.card}
                onAskSymon={(text) => {
                  const url = String(text).split(/\s+/).pop();
                  if (/^https:\/\//.test(url)) preview({ url, service: "" });
                }}
                onCardUpdate={(card) => setModal({ type: "preview", card })}
              />
            )}
            {modal.type === "manage" && (
              <div className="tools-manage">
                <h3>{modal.server.name}</h3>
                <p className="tools-row-desc">{modal.server.url}</p>
                <p className="tools-row-desc">
                  {modal.server.tools_count} tools · {modal.server.auth_mode === "oauth" ? "signed in" : "no sign-in needed"}
                </p>
                <div className="tools-manage-actions">
                  <button type="button" disabled={busy} onClick={() => serverAction(modal.server, "refresh")}>
                    Refresh tools
                  </button>
                  {modal.server.auth_mode === "oauth" && (
                    <button type="button" disabled={busy} onClick={() => serverAction(modal.server, "disconnect")}>
                      Disconnect
                    </button>
                  )}
                  <button type="button" className="danger" disabled={busy} onClick={() => serverAction(modal.server, "remove")}>
                    Remove
                  </button>
                </div>
              </div>
            )}
            {modal.type === "add" && (
              <form id="sc-tools-form" className="tools-manage" onSubmit={addCustom}>
                <h3>Add custom MCP server</h3>
                <label>
                  <span>Name</span>
                  <input id="sc-tool-name" required maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                </label>
                <label>
                  <span>Server URL</span>
                  <input
                    id="sc-tool-url"
                    required
                    type="url"
                    placeholder="https://…/mcp"
                    value={form.url}
                    onChange={(e) => setForm({ ...form, url: e.target.value })}
                  />
                </label>
                <label className="tools-consent">
                  <input id="sc-tool-consent" type="checkbox" checked={form.consent} onChange={(e) => setForm({ ...form, consent: e.target.checked })} />
                  <span>I trust this server and want to continue</span>
                </label>
                <div className="tools-manage-actions">
                  <button id="sc-tool-submit" type="submit" className="primary" disabled={busy || !form.consent || !authenticated}>
                    {busy ? "Checking…" : "Add"}
                  </button>
                </div>
                {!authenticated && <p className="tools-row-desc">Sign in to add MCP servers.</p>}
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

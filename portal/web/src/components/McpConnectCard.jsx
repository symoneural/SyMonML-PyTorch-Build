import React, { useState } from "react";

const API = "/api/chat/custom-mcp/servers";
const TOOL_PREVIEW_COUNT = 6;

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

function sourceLabel(card) {
  if (card.source === "official") return { text: "Official", tone: "up" };
  if (card.source === "registry") return { text: `MCP Registry · ${card.registry_name}`, tone: "" };
  return { text: "Your URL", tone: "" };
}

function fetchedAt(card) {
  try {
    return new Date(card.fetched_at).toLocaleString();
  } catch {
    return card.fetched_at || "";
  }
}

/** Verbatim words from the provider: rendered as plain text, never rewritten by Symon. */
function ProviderText({ children }) {
  return <p className="mcpc-verbatim">{children}</p>;
}

function Alternatives({ card, onAskSymon }) {
  if (!Array.isArray(card.alternatives) || card.alternatives.length === 0) return null;
  return (
    <details className="mcpc-section">
      <summary>Other matching servers ({card.alternatives.length})</summary>
      <ul className="mcpc-alt-list">
        {card.alternatives.map((a) => (
          <li key={a.url}>
            <div className="mcpc-row">
              <strong>{a.name || a.registry_name}</strong>
              {a.registry_name && <span className="mono mcpc-dim">{a.registry_name}</span>}
            </div>
            {a.description && <ProviderText>{a.description}</ProviderText>}
            <div className="mono mcpc-dim">{a.url}</div>
            {a.cannot_connect ? (
              <p className="plugin-help" style={{ color: "var(--red)", margin: "2px 0 0" }}>
                Can't connect from Symon: {a.cannot_connect}
              </p>
            ) : (
              onAskSymon && (
                <button
                  type="button"
                  className="code-card-btn"
                  onClick={() => onAskSymon(`connect ${a.name || a.registry_name} ${a.url}`)}
                >
                  Preview this one
                </button>
              )
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function McpConnectCard({ card, onAskSymon = null, onCardUpdate = null }) {
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [showAllTools, setShowAllTools] = useState(false);
  const [urlInput, setUrlInput] = useState("");

  if (!card) return null;
  const service = card.service || "this service";
  const src = sourceLabel(card);

  async function findExisting() {
    const data = await apiJson(API);
    return (data.servers || []).find((s) => s.url === card.url) || null;
  }

  async function handleAdd() {
    setBusy(true);
    setStatus(card.auth === "oauth" ? `Adding ${service}…` : `Adding ${service}…`);
    try {
      let server;
      try {
        server = (await apiJson(API, {
          method: "POST",
          body: JSON.stringify({ name: service, description: "", url: card.url, consent: true }),
        })).server;
      } catch (err) {
        if (err.status === 401) throw new Error("Sign in to SymonStack first, then press Add again.");
        server = /already added/i.test(err.message) ? await findExisting() : null;
        if (!server) throw err;
      }
      onCardUpdate?.({ ...card, added_server_id: server.id });
      if (server.auth_mode === "oauth" && !server.connected) {
        setStatus(`Opening ${card.sign_in_host || service} sign-in…`);
        const start = await apiJson(`${API}/${server.id}/oauth/start`, { method: "POST" });
        window.location.assign(start.authorization_url);
        return;
      }
      setStatus(`${service} is connected. Ask me anything it covers, in Web + MCP mode.`);
    } catch (err) {
      setStatus(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (card.kind === "not_found") {
    return (
      <article className="rc-card mcpc" data-mcp-connect="not_found">
        <header className="code-card-head">
          <div className="sigil-card-head-left">
            <span className="sigil-card-title">{card.title}</span>
          </div>
        </header>
        <div className="mcpc-body">
          <p className="plugin-help" style={{ margin: 0 }}>
            I couldn't find an MCP server for <strong>{service}</strong> in my directory or the MCP Registry. If {service}{" "}
            publishes one, paste its server URL from their docs:
          </p>
          <form
            className="mcpc-row"
            onSubmit={(e) => {
              e.preventDefault();
              if (urlInput.trim() && onAskSymon) onAskSymon(`connect ${service} ${urlInput.trim()}`);
            }}
          >
            <input
              className="plugin-search"
              type="url"
              placeholder="https://…/mcp"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              style={{ flex: 1 }}
            />
            <button type="submit" className="code-card-btn accent">
              Preview
            </button>
          </form>
        </div>
      </article>
    );
  }

  const tools = Array.isArray(card.tools) ? card.tools : [];
  const visibleTools = showAllTools ? tools : tools.slice(0, TOOL_PREVIEW_COUNT);
  const info = card.server_info || {};
  const added = Boolean(card.added_server_id);

  return (
    <article className="rc-card mcpc" data-mcp-connect={card.kind}>
      <header className="code-card-head">
        <div className="sigil-card-head-left">
          <span className="sigil-card-title">{card.title}</span>
          <span className={`badge ${src.tone}`}>{src.text}</span>
          {card.kind === "preview" && (
            <span className="asst-mode-tag mono">{card.auth === "oauth" ? "OAuth sign-in" : "No sign-in"}</span>
          )}
        </div>
      </header>

      <div className="mcpc-body">
        <div className="mono mcpc-dim">{card.url}</div>

        {card.kind === "unreachable" ? (
          <p className="plugin-help" style={{ color: "var(--red)", margin: 0 }}>
            This server didn't connect: {card.error}
          </p>
        ) : (
          <>
            <div className="mcpc-provenance">
              In {service}'s own words: unedited, fetched {fetchedAt(card)}.
            </div>

            {(info.title || info.name) && (
              <div className="mcpc-row">
                <strong>{info.title || info.name}</strong>
                {info.version && <span className="mono mcpc-dim">v{info.version}</span>}
              </div>
            )}
            {card.registry_description && <ProviderText>{card.registry_description}</ProviderText>}

            {card.instructions && (
              <details className="mcpc-section" open>
                <summary>Server instructions</summary>
                <ProviderText>{card.instructions}</ProviderText>
              </details>
            )}

            {card.auth === "oauth" && (
              <section className="mcpc-section">
                <div className="mcpc-label">
                  Sign-in happens on <span className="mono">{card.sign_in_host || "the provider's site"}</span>. It asks for:
                </div>
                <div className="mcpc-chips">
                  {(card.scopes || []).length > 0 ? (
                    card.scopes.map((s) => (
                      <code key={s} className="mcpc-chip">
                        {s}
                      </code>
                    ))
                  ) : (
                    <span className="plugin-help">account access (no scopes listed)</span>
                  )}
                </div>
              </section>
            )}

            <section className="mcpc-section">
              <div className="mcpc-label">What it offers ({tools.length} tools)</div>
              {tools.length === 0 && (
                <p className="plugin-help" style={{ margin: 0 }}>
                  {card.auth === "oauth"
                    ? `${service} lists its tools after you sign in.`
                    : "This server didn't list any tools."}
                </p>
              )}
              <ul className="mcpc-tool-list">
                {visibleTools.map((t) => (
                  <li key={t.name}>
                    <div className="mcpc-row">
                      <code>{t.name}</code>
                      {t.title && t.title !== t.name && <span className="mcpc-dim">{t.title}</span>}
                      {t.read_only && <span className="badge up">read-only</span>}
                      {t.changes_things && <span className="badge warn">can change things</span>}
                      {t.needs_sign_in && <span className="badge">needs sign-in</span>}
                    </div>
                    {t.description && <ProviderText>{t.description}</ProviderText>}
                  </li>
                ))}
              </ul>
              {tools.length > TOOL_PREVIEW_COUNT && (
                <button type="button" className="code-card-btn" onClick={() => setShowAllTools((v) => !v)}>
                  {showAllTools ? "Show fewer" : `Show all ${tools.length} tools`}
                </button>
              )}
            </section>

            {(card.docs_url || card.website || info.websiteUrl) && (
              <div className="mcpc-row">
                {card.docs_url && (
                  <a className="code-card-btn" href={card.docs_url} target="_blank" rel="noopener noreferrer">
                    {service}'s guide ↗
                  </a>
                )}
                {(card.website || info.websiteUrl) && (
                  <a className="code-card-btn" href={card.website || info.websiteUrl} target="_blank" rel="noopener noreferrer">
                    Website ↗
                  </a>
                )}
              </div>
            )}

            <div className="mcpc-actions">
              {!added && (
                <label className="mcpc-consent">
                  <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                  <span>I trust this server and want to continue</span>
                </label>
              )}
              <button
                type="button"
                className="code-card-btn accent"
                disabled={busy || (!added && !consent)}
                onClick={handleAdd}
              >
                {added
                  ? card.auth === "oauth"
                    ? `Sign in to ${service}`
                    : "Added"
                  : card.auth === "oauth"
                  ? "Add & sign in"
                  : "Add"}
              </button>
            </div>
          </>
        )}

        <Alternatives card={card} onAskSymon={onAskSymon} />

        {status && (
          <p className="plugin-help" role="status" style={{ margin: 0 }}>
            {status}
          </p>
        )}
      </div>
    </article>
  );
}

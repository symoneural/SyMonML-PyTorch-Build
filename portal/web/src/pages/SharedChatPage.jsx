import React, { useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import ArtifactDrawer from "../components/ArtifactDrawer.jsx";
import FirstPartyAppCard from "../components/FirstPartyAppCard.jsx";
import RichMarkdown from "../components/RichMessageRenderer.jsx";
import SiteDrawerNav, { PublicTopRight } from "../components/SiteDrawerNav.jsx";
import { IconBrandGlyph } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

function sharedDate(epochSec) {
  try {
    return new Date(epochSec * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  } catch {
    return "";
  }
}

/** A read-only copy of a SymonChat conversation, opened from a shared link (/share/<id>/). */
export default function SharedChatPage({ shareId }) {
  const [railOpen, setRailOpen] = useState(false);
  const [user, setUser] = useState(null);
  const [state, setState] = useState({ loading: true, doc: null, missing: false });
  const [activeArtifact, setActiveArtifactRaw] = useState(null);
  // A public page never runs someone else's HTML/JS, not even in the sandboxed preview frame.
  const setActiveArtifact = (a) => {
    if (a && /^(html?|xhtml)$/i.test(String(a.lang || ""))) return;
    setActiveArtifactRaw(a);
  };

  useEffect(() => {
    let alive = true;
    reqJson("/api/auth/status")
      .then((auth) => alive && setUser(auth?.user || null))
      .catch(() => {});
    fetch(`/api/public/chat-shares/${encodeURIComponent(shareId)}`, { credentials: "omit", cache: "no-store" })
      .then(async (res) => {
        if (!alive) return;
        if (!res.ok) {
          setState({ loading: false, doc: null, missing: true });
          return;
        }
        const doc = await res.json();
        setState({ loading: false, doc, missing: false });
      })
      .catch(() => alive && setState({ loading: false, doc: null, missing: true }));
    return () => {
      alive = false;
    };
  }, [shareId]);

  const doc = state.doc;
  useEffect(() => {
    document.title = doc ? `${doc.title} — shared on SyMoNeuRaL` : "Shared chat — SyMoNeuRaL";
  }, [doc]);

  return (
    <AppShell
      id="shared-chat-shell"
      title={doc?.title || "Shared chat"}
      subtitle={doc ? `Shared ${sharedDate(doc.updated_at)} · read-only` : ""}
      drawerOpen={railOpen}
      onToggleDrawer={() => setRailOpen((v) => !v)}
      onCloseDrawer={() => setRailOpen(false)}
      sidebarHeader={
        <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setRailOpen(false))}>
          <span className="brand-mark">
            <IconBrandGlyph size={20} />
          </span>
          <span>SyMoNeuRaL</span>
        </a>
      }
      sidebarBody={<SiteDrawerNav user={user} activeId="" showAdminNav={isAdminUser(user)} onNavigate={() => setRailOpen(false)} />}
      sidebarFooter={<DrawerSessionFooter user={user} />}
      topRight={<PublicTopRight user={user} />}
    >
      <div className="chat-workspace-row">
        <div className="thread-scroll" id="shared-chat-scroll">
          {state.loading ? (
            <div className="welcome" role="status">
              <p className="welcome-onboarding">Opening shared chat…</p>
            </div>
          ) : state.missing ? (
            <div className="welcome" id="shared-chat-missing">
              <h2>This chat isn't shared</h2>
              <p className="welcome-onboarding">The link may be mistyped, or its owner stopped sharing it.</p>
              <a className="btn btn-primary" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                Chat with Symon
              </a>
            </div>
          ) : (
            <div id="shared-chat-log" className="thread" data-share-id={doc.id}>
              <p className="shared-chat-note">
                A copy someone shared on {sharedDate(doc.updated_at)}. It doesn't change when they keep chatting.
              </p>
              {doc.messages.map((m, i) =>
                m.role === "user" ? (
                  <div key={`u-${i}`} className="turn user">
                    <div className="bubble">
                      {m.attachment_note && <div className="shared-attach-note">{m.attachment_note}</div>}
                      {m.content}
                    </div>
                  </div>
                ) : (
                  <div key={`a-${i}`} className="turn assistant">
                    <div className="asst-col">
                      <div className="asst-header-bar">
                        <div className="asst-header-left">
                          <div className="avatar" aria-hidden="true">
                            <IconBrandGlyph size={16} alt="" />
                          </div>
                          <span className="asst-model-title">Symon 27B</span>
                        </div>
                      </div>
                      {Array.isArray(m.toolExecutions) && m.toolExecutions.length > 0 && (
                        <details className="tool-disclosure" open={m.toolExecutions.length <= 2}>
                          <summary>
                            <span>
                              Tools recorded in snapshot · {m.toolExecutions.length} run{m.toolExecutions.length > 1 ? "s" : ""}
                            </span>
                          </summary>
                          <div className="tool-attr-list" data-tool-executions="true">
                            {m.toolExecutions.map((rec, ri) => (
                              <div key={`t-${ri}`} className="tool-attr-chip" data-tool-name={rec.tool_name}>
                                <span className={`status-dot ${rec.status === "ok" ? "ok" : rec.status === "error" ? "err" : "warn"}`} />
                                <strong>{rec.connector_label}</strong>
                                <span className="mono">{rec.tool_name}</span>
                                <span className="badge">{String(rec.connector_state || rec.status).replace(/_/g, " ")}</span>
                                <span className="mono tool-attr-meta">
                                  {[rec.read_only ? "read-only" : "", rec.latency_ms != null ? `${rec.latency_ms}ms` : ""].filter(Boolean).join(" · ")}
                                </span>
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                      <div className="asst-body">
                        {Array.isArray(m.appCards) &&
                          m.appCards.map((ac, ai) => (
                            <FirstPartyAppCard key={`app-${ai}`} card={ac} onOpenArtifact={setActiveArtifact} />
                          ))}
                        <RichMarkdown content={m.content} onOpenArtifact={setActiveArtifact} allowHtmlPreview={false} />
                      </div>
                      {m.meta && (
                        <div className="asst-meta">
                          <span>{m.meta}</span>
                        </div>
                      )}
                    </div>
                  </div>
                )
              )}
            </div>
          )}
        </div>
        <ArtifactDrawer artifact={activeArtifact} onClose={() => setActiveArtifactRaw(null)} />
      </div>
    </AppShell>
  );
}

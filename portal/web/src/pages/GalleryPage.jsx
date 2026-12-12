import React, { useCallback, useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";

/**
 * Approved gallery entries live here once product visuals are cleared and bundled under
 * portal/web/public/gallery/. Never publish developer component showcases or unapproved
 * private captures in this list.
 */
const APPROVED_MEDIA = [];

const SYSTEM_SNAPSHOTS = [
  {
    id: "speed",
    tag: "Speed",
    title: "51.5 tok/s",
    summary: "0.16s first token.",
  },
  {
    id: "model",
    tag: "Model",
    title: "Symon 27B",
    summary: "262K context · 12/12 coding.",
  },
  {
    id: "modes",
    tag: "Studio",
    title: "Chat · Code · Sigils",
    summary: "Tools + SVG export.",
  },
];

export default function GalleryPage() {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [user, setUser] = useState(null);

  const loadSession = useCallback(async () => {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (!res.ok) {
        setUser(null);
        return;
      }
      const me = await res.json();
      setUser(me.authenticated && me.user ? me.user : null);
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    loadSession();
  }, [loadSession]);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    setUser(null);
    setDrawerOpen(false);
  }

  return (
    <AppShell
      title="Gallery"
      subtitle="Approved product visuals"
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={<SiteDrawerNav user={user} activeId="gallery" onNavigate={() => setDrawerOpen(false)} />}
      sidebarFooter={<DrawerSessionFooter user={user} onLogout={handleLogout} />}
      topRight={<PublicTopRight user={user} />}
      bottomBar={<PublicBottomBar activeId="gallery" onSelect={() => setDrawerOpen(false)} />}
    >
      <div className="screen-pane screen-pane-top" data-page-state="gallery">
        <div className="section-head section-head-stack">
          <h2>Product Gallery</h2>
          <p style={{ marginBottom: 0 }}>Hardware and interface captures.</p>
        </div>

        {APPROVED_MEDIA.length > 0 ? (
          <div className="gallery-grid" style={{ marginTop: 16 }}>
            {APPROVED_MEDIA.map((item) => (
              <figure key={item.id} className="compact-card gallery-card">
                <img src={item.src} alt={item.alt} loading="lazy" />
                <figcaption>
                  <strong>{item.title}</strong>
                  <span>{item.caption}</span>
                </figcaption>
              </figure>
            ))}
          </div>
        ) : (
          <div className="compact-card" style={{ marginTop: 16 }} data-gallery-empty="true">
            <div className="kicker">Media</div>
            <h3>No captures published yet</h3>
            <p style={{ marginBottom: 0 }}>Screenshots appear here once cleared.</p>
          </div>
        )}

        <div className="section-head section-head-stack" style={{ marginTop: 24 }}>
          <h3 style={{ margin: "0 0 4px", fontSize: 16 }}>System</h3>
        </div>

        <div className="compact-grid-4" style={{ marginTop: 12 }}>
          {SYSTEM_SNAPSHOTS.map((s) => (
            <article key={s.id} className="compact-card">
              <div className="kicker">{s.tag}</div>
              <h3>{s.title}</h3>
              <p style={{ marginBottom: 0 }}>{s.summary}</p>
            </article>
          ))}
        </div>
      </div>
    </AppShell>
  );
}

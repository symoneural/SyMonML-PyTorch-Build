import React, { useEffect, useState } from "react";
import AppShell from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconAlert } from "../components/Icons.jsx";
import { handleLinkClick } from "../nav/destinations.js";

export default function NotFoundPage({ path = "/" }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [user, setUser] = useState(null);

  useEffect(() => {
    let active = true;
    fetch("/api/auth/me", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((me) => {
        if (active && me?.authenticated && me.user) setUser(me.user);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  return (
    <AppShell
      title="Page Not Found"
      subtitle="404"
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarHeader={
        <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setDrawerOpen(false))}>
          <span className="brand-mark">S</span>
          <span>SyMoNeuRaL</span>
        </a>
      }
      sidebarBody={<SiteDrawerNav user={user} activeId="" onNavigate={() => setDrawerOpen(false)} />}
      topRight={
        <a className="btn btn-primary btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
          Overview
        </a>
      }
    >
      <div className="screen-pane">
        <div className="compact-card" data-page-state="not-found" role="alert">
          <div className="kicker" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <IconAlert width={14} height={14} />
            <span>404 · Not Found</span>
          </div>
          <h1 style={{ fontSize: 22, margin: "6px 0 8px" }}>This page does not exist</h1>
          <p style={{ color: "var(--fg-secondary)", marginBottom: 14 }}>
            No SyMoNeuRaL page is registered at <span className="mono">{path}</span>.
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <a className="btn btn-primary btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
              Go to Overview
            </a>
            <a className="btn btn-sm" href="/symonchat/" onClick={(e) => handleLinkClick(e, "/symonchat/", true)}>
              Open SymonChat
            </a>
          </div>
        </div>
      </div>
    </AppShell>
  );
}

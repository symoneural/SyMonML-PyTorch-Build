import React, { useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconCalculator, IconChat, IconGrid, IconRefresh, IconSearch } from "../components/Icons.jsx";
import { useAppCatalog } from "../apps/useAppCatalog.js";
import "../styles/app-portal.css";

function AppCard({ app, pending, launch }) {
  const Glyph = app.id === "ravencalc" ? IconCalculator : app.id === "symonchat" ? IconChat : IconGrid;
  const unavailable = app.readiness === "unavailable";
  return (
    <button
      className={`sp-app-card${unavailable ? " sp-app-unavailable" : ""}`}
      type="button"
      data-app-id={app.id}
      data-readiness={app.readiness || "ready"}
      disabled={!!pending || unavailable}
      aria-label={(unavailable ? "Unavailable: " : "Open ") + app.name}
      onClick={() => launch(app)}
    >
      <span className="sp-icon"><Glyph width={28} height={28} /></span>
      <span className="sp-summary">
        <strong>{app.name}</strong>
        <span>{app.description}</span>
      </span>
      <span className="sp-open">
        {unavailable ? "Unavailable" : pending === app.id ? "Opening…" : "Open"}
        {!unavailable && (
          <svg aria-hidden="true" viewBox="0 0 20 20" width="16" height="16" fill="none"
            stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <path d="M4 10h12m-5-5 5 5-5 5" />
          </svg>
        )}
      </span>
    </button>
  );
}

export default function AppPortalPage({ deepLinkAppId = "", search = "" }) {
  const [drawer, setDrawer] = useState(false);
  const [query, setQuery] = useState("");
  const { data, error, refresh, launch, pending, logout, requestedAppId, clearDeepLink } = useAppCatalog({
    deepLinkAppId,
    search,
  });
  const term = query.toLowerCase().trim();
  const visible = data?.apps.filter((app) => {
    const caps = Array.isArray(app.capabilities) ? app.capabilities.join(" ") : "";
    return `${app.name} ${app.description} ${caps}`.toLowerCase().includes(term);
  }) || [];
  return (
    <div className="chat-viewport">
      <AppShell id="symon-apps" title="Symon Portal" drawerOpen={drawer}
        onToggleDrawer={() => setDrawer(!drawer)} onCloseDrawer={() => setDrawer(false)}
        sidebarBody={<SiteDrawerNav user={data?.account} activeId="apps" onNavigate={() => setDrawer(false)} showSuggest={false} />}
        sidebarFooter={<DrawerSessionFooter user={data?.account} onLogout={logout} />}
        topRight={<button type="button" className="bar-icon-btn" title="Refresh apps" aria-label="Refresh apps"
          disabled={!!pending} onClick={() => refresh()}><IconRefresh /></button>}>
        <main className="sp-library">
          <header className="sp-heading">
            <div>
              <h1>My apps</h1>
              <p>{data?.account.email}</p>
            </div>
            <label className="sp-search">
              <IconSearch />
              <input type="search" autoComplete="off" aria-label="Search apps" placeholder="Search apps"
                value={query} onChange={event => setQuery(event.target.value)} />
            </label>
          </header>
          {error && (
            <div role="alert" className="sp-error">
              <span>{error}</span>
              <button type="button" className="btn btn-sm" onClick={() => refresh()}>Refresh</button>
              {requestedAppId && (
                <button type="button" className="btn btn-sm" onClick={clearDeepLink}>Back to My apps</button>
              )}
            </div>
          )}
          {!data && !error && <p role="status" aria-live="polite">Loading apps…</p>}
          {data && !visible.length && (
            <section className="sp-empty" role="status" aria-live="polite">
              <IconGrid width={30} height={30} />
              <h2>{data.apps.length ? "No matching apps" : "No apps assigned yet"}</h2>
              {data.apps.length
                ? <button type="button" className="btn" onClick={() => setQuery("")}>Clear search</button>
                : <p>Apps will appear here when your administrator activates them for this account.</p>}
            </section>
          )}
          <div className="sp-grid">
            {visible.map(app => <AppCard key={app.id} app={app} pending={pending} launch={launch} />)}
          </div>
        </main>
      </AppShell>
    </div>
  );
}

import React, { useCallback, useEffect, useState } from "react";
import AppShell, { BottomTabBar } from "../components/AppShell.jsx";
import SiteDrawerNav from "../components/SiteDrawerNav.jsx";
import { IconCard, IconChat, IconHome, IconImage, IconLayers, IconLogOut } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser } from "../nav/destinations.js";

/**
 * Approved gallery entries live here once product visuals are cleared and bundled under
 * portal/web/public/gallery/. Never publish developer component showcases or unapproved
 * private captures in this list.
 */
const APPROVED_MEDIA = [];

const SYSTEM_SNAPSHOTS = [
  {
    id: "inference",
    tag: "Runtime",
    title: "Native C++ & PyTorch Inference",
    summary: "Dedicated Linux host running local C++ GGUF serving and PyTorch inference behind same-origin HTTPS.",
  },
  {
    id: "training",
    tag: "Training",
    title: "Reproducible 322M Pipeline",
    summary: "Deterministic offline SFT baselines verified bit-for-bit across paired runs with SHA-256 checkpoint provenance.",
  },
  {
    id: "storage",
    tag: "Storage",
    title: "Self-Hosted S3 Artifacts",
    summary: "All model checkpoints, binary shards, and exports checksum-verified in local MinIO storage.",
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

  const isAdmin = isAdminUser(user);

  const bottomTabs = [
    { id: "overview", label: "Home", href: "/", icon: <IconHome />, spa: true },
    { id: "architecture", label: "Stack", href: "/architecture/", icon: <IconLayers />, spa: true },
    { id: "gallery", label: "Gallery", href: "/gallery/", icon: <IconImage />, spa: true },
    { id: "pricing", label: "Pricing", href: "/pricing/", icon: <IconCard />, spa: true },
    { id: "symonchat", label: "Chat", href: "/symonchat/", icon: <IconChat />, spa: true },
  ];

  const topRight = user ? (
    <a
      className="btn btn-primary btn-sm"
      href={isAdmin ? "/portal/" : "/symonchat/"}
      onClick={(e) => handleLinkClick(e, isAdmin ? "/portal/" : "/symonchat/", true)}
    >
      {isAdmin ? "Portal" : "SymonChat"}
    </a>
  ) : (
    <a
      className="btn btn-primary btn-sm"
      href="/symonchat/?auth=signin"
      onClick={(e) => handleLinkClick(e, "/symonchat/?auth=signin", true)}
    >
      Sign in
    </a>
  );

  return (
    <AppShell
      title="Gallery"
      subtitle="Approved product visuals"
      drawerOpen={drawerOpen}
      onToggleDrawer={() => setDrawerOpen((v) => !v)}
      onCloseDrawer={() => setDrawerOpen(false)}
      sidebarBody={<SiteDrawerNav user={user} activeId="gallery" onNavigate={() => setDrawerOpen(false)} />}
      sidebarFooter={
        user ? (
          <>
            <div className="wallet-email">{user.email}</div>
            <button
              type="button"
              className="bar-icon-btn"
              title="Sign Out"
              aria-label="Sign Out"
              style={{ color: "var(--red)" }}
              onClick={handleLogout}
            >
              <IconLogOut />
            </button>
          </>
        ) : (
          <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
            © 2026 SymonSaysLLC
          </span>
        )
      }
      topRight={topRight}
      bottomBar={<BottomTabBar tabs={bottomTabs} activeId="gallery" onSelect={() => setDrawerOpen(false)} />}
    >
      <div className="screen-pane screen-pane-top" data-page-state="gallery">
        <div className="section-head section-head-stack">
          <h2>Product Gallery</h2>
          <p style={{ marginBottom: 0 }}>
            Approved SyMoNeuRaL hardware, training, and interface captures live here — separate
            from the homepage and free of internal developer mockups.
          </p>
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
            <div className="kicker">Media Status</div>
            <h3>No approved raster screenshots published yet</h3>
            <p style={{ marginBottom: 0 }}>
              Approved product captures of Symon hardware, training metrics, and chat interfaces
              will be published here once cleared. Private workspace captures and retired design
              mockups are deliberately excluded.
            </p>
          </div>
        )}

        <div className="section-head section-head-stack" style={{ marginTop: 24 }}>
          <h3 style={{ margin: "0 0 4px", fontSize: 16 }}>Platform Highlights</h3>
          <p style={{ marginBottom: 0 }}>Verified subsystems running on SYMON.</p>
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

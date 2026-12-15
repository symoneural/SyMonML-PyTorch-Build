import React, { useEffect } from "react";
import { IconBrandGlyph, IconClose, IconLogOut, IconMenu } from "./Icons.jsx";
import { handleLinkClick } from "../nav/destinations.js";

/**
 * Shared DrawerSessionFooter — unified sidebar footer across public and admin pages.
 */
export function DrawerSessionFooter({ user = null, onLogout, emailId = undefined, logoutId = undefined }) {
  if (!user) {
    return (
      <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
        © 2026 SymonSaysLLC
      </span>
    );
  }
  return (
    <>
      <div id={emailId} className="wallet-email">{user.email}</div>
      <button
        id={logoutId}
        type="button"
        className="bar-icon-btn"
        title="Sign Out"
        aria-label="Sign Out"
        style={{ color: "var(--red)" }}
        onClick={onLogout}
      >
        <IconLogOut />
      </button>
    </>
  );
}

/**
 * Shared BottomTabBar — Claude / iOS style icon tab bar with active pill.
 * Switches views cleanly without long vertical scrolling.
 */
export function BottomTabBar({ tabs = [], activeId = "", onSelect }) {
  return (
    <nav className="bottom-tabbar" aria-label="Bottom navigation">
      <div className="bottom-tabbar-inner">
        {tabs.map((tab) => {
          const isActive = tab.id === activeId;
          const content = (
            <>
              <span className="tab-pill-icon">{tab.icon}</span>
              <span className="tab-pill-label">{tab.label}</span>
            </>
          );
          if (tab.href) {
            const useSpa = tab.spa !== false;
            return (
              <a
                key={tab.id}
                href={tab.href}
                className={`bottom-tab ${isActive ? "active" : ""}`}
                aria-current={isActive ? "page" : undefined}
                onClick={(e) => handleLinkClick(e, tab.href, useSpa, () => onSelect?.(tab.id))}
              >
                {content}
              </a>
            );
          }
          return (
            <button
              key={tab.id}
              type="button"
              className={`bottom-tab ${isActive ? "active" : ""}`}
              aria-current={isActive ? "page" : undefined}
              onClick={() => onSelect?.(tab.id)}
            >
              {content}
            </button>
          );
        })}
      </div>
    </nav>
  );
}

/**
 * Shared AppShell — Minimal Top Bar + Left Side Drawer/Rail + Main View + Optional Bottom Bar.
 * Matches ChatGPT / Gemini / GitHub / Claude canonical bar placements on both iPhone & Desktop.
 */
export default function AppShell({
  title = "SyMoNeuRaL",
  subtitle = "",
  drawerOpen = false,
  onToggleDrawer,
  onCloseDrawer,
  topRight = null,
  subBar = null,
  sidebarHeader = null,
  sidebarBody = null,
  sidebarStatus = null,
  sidebarFooter = null,
  bottomBar = null,
  viewportRef = null,
  id = undefined,
  style = undefined,
  children,
}) {
  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") onCloseDrawer?.();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen, onCloseDrawer]);

  return (
    <div ref={viewportRef} id={id} style={style} className="app-shell">
      <div
        className={`drawer-backdrop ${drawerOpen ? "open" : ""}`}
        onClick={() => onCloseDrawer?.()}
      />

      <aside className={`side-drawer ${drawerOpen ? "open" : ""}`} aria-label="Navigation menu">
        <div className="drawer-head">
          {sidebarHeader || (
            <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => onCloseDrawer?.())}>
              <span className="brand-mark">
                <IconBrandGlyph size={20} />
              </span>
              <span>SyMoNeuRaL</span>
            </a>
          )}
          <button
            type="button"
            className="bar-icon-btn drawer-close-btn"
            aria-label="Close menu"
            onClick={() => onCloseDrawer?.()}
          >
            <IconClose />
          </button>
        </div>

        <div className="drawer-body">{sidebarBody}</div>

        {sidebarStatus ? <div className="drawer-status">{sidebarStatus}</div> : null}
        {sidebarFooter ? <div className="drawer-foot">{sidebarFooter}</div> : null}
      </aside>

      <div className="shell-main">
        <header className="shell-topbar">
          <div className="shell-topbar-left">
            <button
              id="btn-mobile-rail"
              type="button"
              className="bar-icon-btn shell-menu-btn"
              aria-label="Open menu"
              onClick={() => onToggleDrawer?.()}
            >
              <IconMenu />
            </button>
            <div className="shell-title-group">
              <span className="shell-title">{title}</span>
              {subtitle ? <span className="shell-subtitle">{subtitle}</span> : null}
            </div>
          </div>
          {topRight ? <div className="shell-topbar-right">{topRight}</div> : null}
        </header>

        {subBar}

        <div className="shell-content">{children}</div>

        {bottomBar}
      </div>
    </div>
  );
}

import React from "react";
import {
  IconBook,
  IconCard,
  IconChat,
  IconCheck,
  IconClock,
  IconCpu,
  IconDatabase,
  IconGrid,
  IconHome,
  IconImage,
  IconLayers,
  IconRoute,
  IconShield,
  IconSwatch,
  IconTerminal,
  IconUsers,
} from "./Icons.jsx";
import { BottomTabBar } from "./AppShell.jsx";
import { DESTINATIONS, getVisibleGroups, handleLinkClick, isAdminUser } from "../nav/destinations.js";

const ICON_MAP = {
  home: <IconHome />,
  layers: <IconLayers />,
  image: <IconImage />,
  card: <IconCard />,
  chat: <IconChat />,
  check: <IconCheck />,
  book: <IconBook />,
  cpu: <IconCpu />,
  shield: <IconShield />,
  database: <IconDatabase />,
  grid: <IconGrid />,
  swatch: <IconSwatch />,
  terminal: <IconTerminal />,
  route: <IconRoute />,
  users: <IconUsers />,
  clock: <IconClock />,
};

export function NavIcon({ name }) {
  return ICON_MAP[name] || <IconRoute />;
}

const PUBLIC_BAR_ORDER = ["overview", "gallery", "pricing"];

/**
 * Shared mobile-only BottomTabBar for public/normal-site routes.
 * Hidden on desktop (>820px) where the persistent left rail already shows these links.
 */
export function PublicBottomBar({ activeId = "", onSelect }) {
  const byId = new Map(DESTINATIONS.map((d) => [d.id, d]));
  const tabs = PUBLIC_BAR_ORDER.map((id) => byId.get(id))
    .filter(Boolean)
    .map((d) => ({
      id: d.id,
      label: d.shortLabel || d.label,
      href: d.href,
      icon: <NavIcon name={d.icon} />,
      spa: d.spa !== false,
    }));
  return <BottomTabBar tabs={tabs} activeId={activeId} onSelect={onSelect} />;
}

/**
 * Shared top-right action button across public landing & gallery routes.
 */
export function PublicTopRight({ user = null }) {
  if (user) {
    return (
      <a className="btn btn-primary btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
        Chat with Symon
      </a>
    );
  }
  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <a
        className="btn btn-sm hide-xs"
        href="/pricing/"
        onClick={(e) => handleLinkClick(e, "/pricing/", true)}
      >
        Tokens
      </a>
      <a
        className="btn btn-primary btn-sm"
        href="/symonchat/?auth=signin&next=/"
        onClick={(e) => handleLinkClick(e, "/symonchat/?auth=signin&next=/", true)}
      >
        Sign in / Sign up
      </a>
    </div>
  );
}

/**
 * Shared SiteDrawerNav — renders role-aware Explore, Apps (with MinIO nested
 * directly under Administration for admins), granted custom routes, and optional
 * page-specific sections consistently across every React page.
 */
export default function SiteDrawerNav({
  user = null,
  activeId = "",
  onNavigate,
  topSlot = null,
  bottomSlot = null,
  showAdminNav = false,
  showSuggest = true,
  onOpenSuggest = null,
}) {
  const { explore, apps, adminItems = [], customAccess, tools } = getVisibleGroups(user, {
    includeAdmin: showAdminNav,
  });

  const renderLink = (item) => {
    const isActive = activeId === item.id;
    const isChild = Boolean(item.parentId);
    return (
      <a
        key={item.id}
        href={item.href}
        data-nav-id={item.id}
        className={`drawer-item ${isChild ? "drawer-item-child" : ""} ${isActive ? "active" : ""}`}
        aria-current={isActive ? "page" : undefined}
        onClick={(e) => handleLinkClick(e, item.href, item.spa, onNavigate)}
      >
        <span className="drawer-item-icon">
          <NavIcon name={item.icon} />
        </span>
        <span>{item.label}</span>
      </a>
    );
  };

  return (
    <>
      {topSlot}

      <div className="drawer-section" data-nav-group="explore">
        <div className="drawer-section-label">Explore</div>
        {explore.map(renderLink)}
      </div>

      {apps.length > 0 && (
        <div className="drawer-section" data-nav-group="apps">
          <div className="drawer-section-label">Apps</div>
          {apps.map(renderLink)}
        </div>
      )}

      {adminItems.length > 0 && (
        <div className="drawer-section" data-nav-group="admin">
          <div className="drawer-section-label">Admin</div>
          {adminItems.map(renderLink)}
        </div>
      )}

      {customAccess.length > 0 && (
        <div className="drawer-section" data-nav-group="access">
          <div className="drawer-section-label">My Access</div>
          {customAccess.map(renderLink)}
        </div>
      )}

      {showSuggest && (
        <div className="drawer-section" data-nav-group="feedback">
          <div className="drawer-section-label">Feedback</div>
          <button
            id="btn-drawer-suggest"
            type="button"
            className="drawer-item"
            title="Submit feature request, bug report, or feedback (/suggest · 0 tokens)"
            onClick={(e) => {
              if (onOpenSuggest) {
                if (onNavigate) onNavigate();
                onOpenSuggest(e);
                return;
              }
              const target = user
                ? "/?view=suggest"
                : "/symonchat/?auth=signin&next=/%3Fview%3Dsuggest";
              handleLinkClick(e, target, true, onNavigate);
            }}
          >
            <span className="drawer-item-icon">
              <IconChat />
            </span>
            <span className="drawer-item-label">/suggest</span>
          </button>
        </div>
      )}

      {bottomSlot}

      {tools.length > 0 && (
        <div className="drawer-section" data-nav-group="tools">
          <div className="drawer-section-label">Tools</div>
          {tools.map(renderLink)}
        </div>
      )}
    </>
  );
}

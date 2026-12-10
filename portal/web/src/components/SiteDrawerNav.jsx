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

const PUBLIC_BAR_ORDER = ["overview", "symonchat", "pricing", "architecture", "gallery"];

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
    const isAdmin = isAdminUser(user);
    const href = isAdmin ? "/portal/" : "/symonchat/";
    return (
      <a className="btn btn-primary btn-sm" href={href} onClick={(e) => handleLinkClick(e, href, true)}>
        {isAdmin ? "Portal" : "SymonChat"}
      </a>
    );
  }
  return (
    <a
      className="btn btn-primary btn-sm"
      href="/symonchat/?auth=signin"
      onClick={(e) => handleLinkClick(e, "/symonchat/?auth=signin", true)}
    >
      Sign in / Sign up
    </a>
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
}) {
  const { explore, apps, customAccess, tools } = getVisibleGroups(user);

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

      <div className="drawer-section" data-nav-group="apps">
        <div className="drawer-section-label">Apps</div>
        {apps.map(renderLink)}
      </div>

      {customAccess.length > 0 && (
        <div className="drawer-section" data-nav-group="access">
          <div className="drawer-section-label">My Access</div>
          {customAccess.map(renderLink)}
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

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
import { DESTINATIONS, getVisibleGroups, handleLinkClick } from "../nav/destinations.js";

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

const PUBLIC_BAR_IDS = new Set(["overview", "architecture", "gallery", "pricing", "symonchat"]);

/**
 * Shared mobile-only BottomTabBar for public/normal-site routes.
 * Hidden on desktop (>820px) where the persistent left rail already shows these links.
 */
export function PublicBottomBar({ activeId = "", onSelect }) {
  const tabs = DESTINATIONS.filter((d) => PUBLIC_BAR_IDS.has(d.id)).map((d) => ({
    id: d.id,
    label: d.shortLabel || d.label,
    href: d.href,
    icon: <NavIcon name={d.icon} />,
    spa: d.spa !== false,
  }));
  return <BottomTabBar tabs={tabs} activeId={activeId} onSelect={onSelect} />;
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

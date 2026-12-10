/**
 * portal/web/src/nav/destinations.js — Shared Navigation & Route Registry
 * =========================================================================
 * Single source of truth for drawer sections, bottom bars, page actions,
 * role visibility, SPA history navigation, and safe post-login redirects.
 *
 * IMPORTANT: Hiding an item here is UX only — real authorization is enforced
 * server-side by Flask (/api/auth/check) and Engine API dependencies.
 */

export const NAV_EVENT = "symon:navigate";

export const ADMIN_ROLES = new Set(["owner", "admin"]);
export const ADMIN_ONLY_PREFIXES = ["/administration", "/symontraining", "/portal", "/learn", "/minio", "/s3"];

export function isAdminUser(user) {
  return Boolean(user && ADMIN_ROLES.has(user.role));
}

export function isAdminOnlyPath(pathname) {
  const norm = normalizePath(pathname);
  return ADMIN_ONLY_PREFIXES.some((p) => norm === p || norm.startsWith(`${p}/`));
}

export function normalizePath(raw) {
  const path = String(raw || "/").split("?")[0].split("#")[0] || "/";
  if (path === "/") return "/";
  return path.endsWith("/") ? path.slice(0, -1) : path;
}

/**
 * Validate a same-origin relative ?next= target to prevent open redirects or loops.
 */
export function sanitizeNextPath(raw) {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\")) {
    return null;
  }
  if (/[\r\n\t\0]/.test(trimmed)) return null;
  try {
    const u = new URL(trimmed, window.location.origin);
    if (u.origin !== window.location.origin) return null;
    const norm = normalizePath(u.pathname);
    if (norm === "/administration" && u.searchParams.has("next")) {
      return null;
    }
    return `${u.pathname}${u.search}${u.hash}`;
  } catch {
    return null;
  }
}

/**
 * Canonical destination definitions shared by drawer, bottom bars, and CTAs.
 * Design Preview is retired; all live pages share the Design Preview design system.
 */
export const DESTINATIONS = [
  // Explore (Public)
  {
    id: "overview",
    group: "explore",
    label: "Overview",
    shortLabel: "Home",
    href: "/",
    icon: "home",
    roles: "public",
    spa: true,
  },
  {
    id: "architecture",
    group: "explore",
    label: "Architecture",
    shortLabel: "Stack",
    href: "/architecture/",
    icon: "layers",
    roles: "public",
    spa: true,
  },
  {
    id: "gallery",
    group: "explore",
    label: "Gallery",
    shortLabel: "Gallery",
    href: "/gallery/",
    icon: "image",
    roles: "public",
    spa: true,
  },
  {
    id: "pricing",
    group: "explore",
    label: "Pricing",
    shortLabel: "Billing",
    href: "/pricing/",
    icon: "card",
    roles: "public",
    spa: true,
  },

  // Apps
  {
    id: "symonchat",
    group: "apps",
    label: "SymonChat",
    shortLabel: "Chat",
    href: "/symonchat/",
    icon: "chat",
    roles: "public",
    spa: true,
  },
  {
    id: "learn",
    group: "apps",
    label: "Learn",
    shortLabel: "Learn",
    href: "/learn/",
    icon: "book",
    roles: "admin",
    spa: true,
  },
  {
    id: "training",
    group: "apps",
    label: "Training",
    shortLabel: "Training",
    href: "/symontraining/",
    icon: "cpu",
    roles: "admin",
    spa: true,
  },
  {
    id: "portal",
    group: "apps",
    label: "Portal",
    shortLabel: "Portal",
    href: "/portal/",
    icon: "grid",
    roles: "admin",
    spa: true,
  },
  {
    id: "administration",
    group: "apps",
    label: "Administration",
    shortLabel: "Admin",
    href: "/administration/",
    icon: "shield",
    roles: "admin",
    spa: true,
  },
  {
    id: "minio",
    group: "apps",
    parentId: "administration",
    label: "MinIO",
    shortLabel: "MinIO",
    href: "/administration/minio/",
    icon: "database",
    roles: "admin",
    spa: true,
  },
];

export const ADMIN_TABS = [
  { id: "settings", label: "Settings", href: "/administration/settings/", icon: "sliders" },
  { id: "training", label: "Monitoring", href: "/administration/training/", icon: "cpu" },
  { id: "models", label: "Models", href: "/administration/models/", icon: "layers" },
  { id: "users", label: "Users", href: "/administration/users/", icon: "users" },
  { id: "billing", label: "Billing", href: "/administration/billing/", icon: "card" },
  { id: "routes", label: "Routes", href: "/administration/routes/", icon: "route" },
  { id: "sessions", label: "Sessions", href: "/administration/sessions/", icon: "clock" },
  { id: "minio", label: "MinIO", href: "/administration/minio/", icon: "database" },
];

export const PORTAL_TABS = [
  { id: "readiness", label: "Readiness", href: "/portal/", icon: "check" },
  { id: "system", label: "System", href: "/portal/system/", icon: "grid" },
  { id: "advanced", label: "Advanced", href: "/portal/advanced/", icon: "cpu" },
  { id: "mcp", label: "MCP", href: "/portal/mcp/", icon: "terminal" },
];

const BUILTIN_SLUGS = new Set([
  "/",
  "/architecture",
  "/gallery",
  "/pricing",
  "/symonchat",
  "/learn",
  "/symontraining",
  "/administration",
  "/administration/minio",
  "/portal",
]);

/**
 * Compute visible drawer groups for the current user session.
 */
export function getVisibleGroups(user) {
  const admin = isAdminUser(user);
  const canSee = (item) => {
    if (item.roles === "public") return true;
    if (item.roles === "admin") return admin;
    return Boolean(user);
  };

  const explore = DESTINATIONS.filter((d) => d.group === "explore" && canSee(d));
  const apps = DESTINATIONS.filter((d) => d.group === "apps" && canSee(d));

  // Surface any additional explicitly granted non-admin custom routes for members/customers
  const customAccess = [];
  if (user && Array.isArray(user.accessible_routes)) {
    for (const r of user.accessible_routes) {
      const slug = normalizePath(r.slug);
      if (BUILTIN_SLUGS.has(slug)) continue;
      if (!admin && isAdminOnlyPath(slug)) continue;
      customAccess.push({
        id: `custom:${slug}`,
        group: "access",
        label: r.name || slug,
        href: slug.endsWith("/") ? slug : `${slug}/`,
        icon: "route",
        spa: false,
      });
    }
  }

  return { explore, apps, customAccess, tools: [] };
}

/**
 * Parse a browser pathname into the active page & sub-view.
 */
export function parseRoute(rawPathname) {
  const norm = normalizePath(rawPathname);
  if (norm === "/" || norm === "/index.html") {
    return { page: "landing", view: "home", activeId: "overview" };
  }
  if (norm === "/architecture") {
    return { page: "landing", view: "stack", activeId: "architecture" };
  }
  if (norm === "/gallery") {
    return { page: "gallery", view: "gallery", activeId: "gallery" };
  }
  if (norm === "/pricing") {
    return { page: "landing", view: "pricing", activeId: "pricing" };
  }
  if (norm === "/symonchat") {
    return { page: "symonchat", view: "chat", activeId: "symonchat" };
  }
  if (norm === "/learn") {
    return { page: "learn", view: "teach", activeId: "learn" };
  }
  if (norm === "/portal" || norm === "/portal/readiness") {
    return { page: "portal", tab: "readiness", activeId: "portal" };
  }
  if (norm === "/portal/system") {
    return { page: "portal", tab: "system", activeId: "portal" };
  }
  if (norm === "/portal/advanced") {
    return { page: "portal", tab: "advanced", activeId: "portal" };
  }
  if (norm === "/portal/mcp") {
    return { page: "portal", tab: "mcp", activeId: "portal" };
  }
  if (norm === "/portal/models") {
    return { page: "portal", tab: "model", modelId: "symon-322m-instruct", activeId: "portal" };
  }
  if (norm.startsWith("/portal/models/")) {
    const seg = norm.slice("/portal/models/".length).split("/")[0];
    if (seg) {
      return { page: "portal", tab: "model", modelId: seg, activeId: "portal" };
    }
  }
  if (norm === "/symontraining") {
    return { page: "portal", tab: "readiness", activeId: "training", isTrainingEntry: true };
  }
  if (norm === "/administration") {
    return { page: "administration", tab: "settings", activeId: "administration" };
  }
  if (norm === "/administration/settings") {
    return { page: "administration", tab: "settings", activeId: "administration" };
  }
  if (norm === "/administration/training") {
    return { page: "administration", tab: "training", activeId: "administration" };
  }
  if (norm === "/administration/models") {
    return { page: "administration", tab: "models", activeId: "administration" };
  }
  if (norm === "/administration/users") {
    return { page: "administration", tab: "users", activeId: "administration" };
  }
  if (norm === "/administration/billing") {
    return { page: "administration", tab: "billing", activeId: "administration" };
  }
  if (norm === "/administration/routes") {
    return { page: "administration", tab: "routes", activeId: "administration" };
  }
  if (norm === "/administration/sessions") {
    return { page: "administration", tab: "sessions", activeId: "administration" };
  }
  if (norm === "/administration/minio") {
    return { page: "administration", tab: "minio", activeId: "minio" };
  }
  return { page: "not-found", path: rawPathname || "/", activeId: "" };
}

/**
 * Navigate cleanly via History API for SPA routes (preserving Back/Forward & fast switching),
 * or full browser navigation for non-SPA external/custom routes.
 */
export function navigateTo(href, { spa = true, replace = false } = {}) {
  if (!href) return;
  if (!spa) {
    window.location.assign(href);
    return;
  }
  const target = new URL(href, window.location.origin);
  if (target.origin !== window.location.origin) {
    window.location.assign(href);
    return;
  }
  const nextUrl = `${target.pathname}${target.search}${target.hash}`;
  const curUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (nextUrl !== curUrl) {
    if (replace) {
      window.history.replaceState({}, "", nextUrl);
    } else {
      window.history.pushState({}, "", nextUrl);
    }
  }
  window.dispatchEvent(new CustomEvent(NAV_EVENT, { detail: { href: nextUrl } }));
}

export function handleLinkClick(e, href, spa = true, onAfter) {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) {
    return;
  }
  if (spa) {
    e.preventDefault();
    navigateTo(href, { spa: true });
    onAfter?.();
  }
}

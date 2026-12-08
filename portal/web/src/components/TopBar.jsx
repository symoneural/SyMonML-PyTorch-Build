import React from "react";

/**
 * Canonical Apple-dark TopBar component shared across Landing, SymonChat, and Design Preview.
 * Keeps navigation and page actions inside a single top menu bar instead of embedded in page bodies.
 */
export function TopBar({ left, center = null, right = null, sticky = false, className = "" }) {
  return (
    <header className={`topbar ${sticky ? "topbar-sticky" : ""} ${className}`.trim()}>
      <div className="topbar-inner">
        <div className="topbar-slot topbar-left">{left}</div>
        {center ? <div className="topbar-slot topbar-center">{center}</div> : null}
        {right ? <div className="topbar-slot topbar-right">{right}</div> : null}
      </div>
    </header>
  );
}

/**
 * Secondary docked Toolbar strip (e.g., Design Preview controls bar or SymonChat docked status bar).
 */
export function Toolbar({ children, sticky = false, tone = "", className = "", id = undefined, style = undefined }) {
  return (
    <div
      id={id}
      style={style}
      className={`toolbar ${sticky ? "toolbar-sticky" : ""} ${tone ? `toolbar-${tone}` : ""} ${className}`.trim()}
    >
      <div className="toolbar-inner">{children}</div>
    </div>
  );
}

export default TopBar;

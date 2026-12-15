import React, { useState } from "react";
import { handleLinkClick, isAdminUser } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

const APP_ID = /^[a-z][a-z0-9\-]{0,47}$/;
const LOCAL_ROUTES = ["/symonchat", "/ravencalc"];

function remoteRoute(slug) {
  const id = slug.slice("/apps/".length);
  return slug.startsWith("/apps/") && APP_ID.test(id) && !LOCAL_ROUTES.includes("/" + id);
}

function isPortalRoute(slug) {
  return LOCAL_ROUTES.includes(slug) || remoteRoute(slug);
}

export function AppRouteSetup({ routes, onCreated }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function createRoute(slug, name, form) {
    if (busy) return;
    if (!isPortalRoute(slug) || !name || routes.some((r) => r.slug === slug)) {
      setError("Choose a unique app ID and name. RavenCalc and SymonChat have built-in IDs.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await reqJson("/api/admin/routes", {
        method: "POST",
        body: JSON.stringify({ slug, name, target_url: "", is_public: false }),
      });
      form?.reset();
      await onCreated(name);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function addRemote(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    createRoute("/apps/" + fields.get("appId").trim(), fields.get("appName").trim(), form);
  }

  return (
    <section className="compact-card" aria-label="Symon Portal routes">
      <div className="admin-row-actions">
        <strong>Symon Portal</strong>
        {!routes.some((r) => r.slug === "/ravencalc") && (
          <button type="button" className="btn btn-sm" disabled={busy}
            onClick={() => createRoute("/ravencalc", "RavenCalc")}>
            Add RavenCalc
          </button>
        )}
      </div>
      <p>For a remote app, use the ID configured on the server. This adds a protected route under <code>/apps/</code>.</p>
      <form className="admin-row-actions" onSubmit={addRemote}>
        <label className="field">
          <span>App ID</span>
          <input name="appId" required maxLength={48} pattern={APP_ID.source} placeholder="design-studio"
            title="Use lowercase letters, numbers and hyphens. Start with a letter." />
        </label>
        <label className="field">
          <span>Admin label</span>
          <input name="appName" required maxLength={80} placeholder="Design Studio" />
        </label>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>Add remote app</button>
      </form>
      <p>To activate an app, open <a href="/administration/users/" onClick={(e) => handleLinkClick(e, "/administration/users/", true)}>Users</a> and select Apps beside the account.</p>
      {error && <div role="alert" className="notice err">{error}</div>}
    </section>
  );
}

export function AppAccessEditor({ user, routes, onSaved, onRefresh }) {
  const [draft, setDraft] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const changes = Object.values(draft);

  function toggle(id, previous) {
    const updated = { ...draft };
    if (updated[id]) delete updated[id];
    else updated[id] = { route_id: id, allowed: !previous, expected_allowed: previous };
    setDraft(updated);
    setError("");
  }

  async function save(event) {
    event.preventDefault();
    if (busy || !changes.length) return;
    setBusy(true);
    setError("");
    try {
      const res = await reqJson("/api/admin/access/apply", {
        method: "PUT",
        body: JSON.stringify({ user_id: user.id, changes }),
      });
      onSaved(res.user);
    } catch (err) {
      if (err.status === 409) {
        setDraft({});
        await onRefresh();
        setError("Someone changed these permissions. Review the current settings before saving again.");
      } else {
        setError(err.message);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <form style={{ flexBasis: "100%", minWidth: 0 }} id={`apps-for-${user.id}`} onSubmit={save}>
      <div className="kicker">Symon Portal apps</div>
      <p>These settings control portal launches. Existing direct links to local apps keep their own access rules.</p>
      <div className="admin-list">
        {routes.filter((r) => isPortalRoute(r.slug)).map((r) => {
          const previous = !r.is_public && user.route_ids.includes(r.id);
          const locked = r.is_public || (isAdminUser(user) && !remoteRoute(r.slug));
          return (
            <label className="admin-row" key={r.id}>
              <span className="admin-row-main">
                <span className="admin-row-title">{r.name}</span>
                <span className="mono">{r.slug}</span>
              </span>
              {locked && <span className="badge">{r.is_public ? "Public route" : "Admin role"}</span>}
              <input type="checkbox" checked={draft[r.id]?.allowed ?? previous} aria-label={r.name}
                disabled={busy || locked} onChange={() => toggle(r.id, previous)} />
            </label>
          );
        })}
      </div>
      <p>Register missing apps under <a href="/administration/routes/" onClick={(e) => handleLinkClick(e, "/administration/routes/", true)}>Routes</a>.</p>
      <div className="admin-row-actions">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !changes.length || changes.length > 100}>
          {busy ? "Saving…" : "Save apps"}
        </button>
        {changes.length > 0 && (
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setDraft({})}>Discard changes</button>
        )}
      </div>
      {changes.length > 100 && <div role="alert" className="notice err">Save up to 100 changes at a time.</div>}
      {error && <div role="alert" className="notice err">{error}</div>}
    </form>
  );
}

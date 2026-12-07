/**
 * portal/js/admin_app.js — SyMoNeuRaL Administration & Access Control Controller
 * Zero external dependencies; authenticates via HttpOnly session cookies against /api/auth/* & /api/admin/*.
 */

const $ = (id) => document.getElementById(id);

function apiBase() {
  const origin = window.location.origin;
  const p = window.location.pathname || "/";
  if (p === "/administration" || p.startsWith("/administration/")) {
    return `${origin}/administration`;
  }
  return origin;
}

async function reqJson(path, opts = {}) {
  const res = await fetch(`${apiBase()}${path}`, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const err = new Error(data.detail || data.error || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function showMsg(elId, text, kind = "") {
  const el = $(elId);
  if (!el) return;
  el.textContent = text;
  el.className = `notice ${kind}`.trim();
  el.style.display = text ? "block" : "none";
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

let currentUser = null;
let cachedUsers = [];
let cachedRoutes = [];

function showScreen(mode) {
  $("auth-login-section").style.display = mode === "login" ? "block" : "none";
  $("auth-setup-section").style.display = mode === "setup" ? "block" : "none";
  $("admin-dashboard").style.display = mode === "dashboard" ? "block" : "none";
  $("adm-user-pill").style.display = mode === "dashboard" ? "inline-flex" : "none";
  $("btn-logout").style.display = mode === "dashboard" ? "inline-block" : "none";
}

function renderMyApps(user) {
  const grid = $("my-apps-grid");
  grid.innerHTML = "";
  const routes = (user.accessible_routes || []).filter((r) => r.slug !== "/administration");
  for (const r of routes) {
    const href = r.slug.endsWith("/") ? r.slug : `${r.slug}/`;
    const a = document.createElement("a");
    a.className = "app-launch";
    a.href = href;
    a.innerHTML = `
      <span class="slug">${esc(r.slug)}</span>
      <strong>${esc(r.name)}</strong>
      <span class="desc">${r.is_public ? "Public" : "Protected"} · Click to open →</span>
    `;
    grid.appendChild(a);
  }
}

function renderUsersTable() {
  const tbody = $("adm-users-tbody");
  tbody.innerHTML = "";
  for (const u of cachedUsers) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="mono">${esc(u.email)}</td>
      <td><span class="badge ${u.role === "owner" ? "up" : u.role === "admin" ? "warn" : ""}">${esc(u.role)}</span></td>
      <td><span class="badge ${u.active ? "up" : "down"}">${u.active ? "ACTIVE" : "DISABLED"}</span></td>
      <td><span class="badge ${u.has_password ? "up" : "warn"}">${u.has_password ? "SET" : "NOT SET"}</span></td>
      <td><div class="row"></div></td>
    `;
    const actions = tr.lastElementChild.firstElementChild;

    const invBtn = document.createElement("button");
    invBtn.className = "btn btn-sm";
    invBtn.textContent = u.has_password ? "Reset Link" : "Setup Link";
    invBtn.addEventListener("click", async () => {
      try {
        const res = await reqJson(`/api/admin/users/${u.id}/invite`, { method: "POST" });
        const fullUrl = `${window.location.origin}${res.invite.setup_path}`;
        const box = $("invite-output");
        box.style.display = "block";
        box.innerHTML = `<strong>One-time setup link for ${esc(res.invite.email)}</strong> (expires ${esc(res.invite.expires_utc)}):<br />${esc(fullUrl)}`;
      } catch (err) {
        alert(`Invite error: ${err.message}`);
      }
    });
    actions.appendChild(invBtn);

    if (currentUser && u.id !== currentUser.id) {
      const toggleBtn = document.createElement("button");
      toggleBtn.className = "btn btn-sm";
      toggleBtn.textContent = u.active ? "Disable" : "Enable";
      toggleBtn.addEventListener("click", async () => {
        try {
          await reqJson(`/api/admin/users/${u.id}`, {
            method: "PATCH",
            body: JSON.stringify({ active: !u.active }),
          });
          await loadAdminData();
        } catch (err) {
          alert(`Update failed: ${err.message}`);
        }
      });
      actions.appendChild(toggleBtn);
    }

    tbody.appendChild(tr);
  }
}

function renderAccessMatrix() {
  const thead = $("access-matrix-head");
  const tbody = $("access-matrix-body");

  const headRow = document.createElement("tr");
  headRow.innerHTML = `<th>Route</th><th>Visibility</th>`;
  for (const u of cachedUsers) {
    const th = document.createElement("th");
    th.textContent = u.email.split("@")[0];
    th.title = `${u.email} (${u.role})`;
    headRow.appendChild(th);
  }
  const actTh = document.createElement("th");
  actTh.textContent = "Manage";
  headRow.appendChild(actTh);
  thead.innerHTML = "";
  thead.appendChild(headRow);

  tbody.innerHTML = "";
  for (const r of cachedRoutes) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>
        <div class="mono" style="color:var(--accent);">${esc(r.slug)}</div>
        <div style="font-size:12px;color:var(--dim);">${esc(r.name)}</div>
      </td>
      <td>
        <span class="badge ${r.is_public ? "up" : "warn"}">${r.is_public ? "PUBLIC" : "LOGIN REQ"}</span>
      </td>
    `;

    for (const u of cachedUsers) {
      const td = document.createElement("td");
      const isAdmin = u.role === "owner" || u.role === "admin";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.className = "matrix-chk";
      chk.checked = isAdmin || r.is_public || (u.route_ids || []).includes(r.id);
      if (isAdmin || r.is_public) {
        chk.disabled = true;
        chk.title = isAdmin ? `${u.role} always has access` : "Route is public";
      } else {
        chk.addEventListener("change", async () => {
          try {
            await reqJson("/api/admin/access", {
              method: "PUT",
              body: JSON.stringify({ user_id: u.id, route_id: r.id, allowed: chk.checked }),
            });
            await loadAdminData();
          } catch (err) {
            chk.checked = !chk.checked;
            alert(`Access update failed: ${err.message}`);
          }
        });
      }
      td.appendChild(chk);
      tr.appendChild(td);
    }

    const mgTd = document.createElement("td");
    const mgRow = document.createElement("div");
    mgRow.className = "row";

    if (r.slug !== "/administration") {
      const pubBtn = document.createElement("button");
      pubBtn.className = "btn btn-sm";
      pubBtn.textContent = r.is_public ? "Make Private" : "Make Public";
      pubBtn.addEventListener("click", async () => {
        try {
          await reqJson(`/api/admin/routes/${r.id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_public: !r.is_public }),
          });
          await loadAdminData();
        } catch (err) {
          alert(`Route update failed: ${err.message}`);
        }
      });
      mgRow.appendChild(pubBtn);

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-danger";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Delete route ${r.slug}?`)) return;
        try {
          await reqJson(`/api/admin/routes/${r.id}`, { method: "DELETE" });
          await loadAdminData();
        } catch (err) {
          alert(`Delete failed: ${err.message}`);
        }
      });
      mgRow.appendChild(delBtn);
    } else {
      mgRow.innerHTML = `<span class="badge">CORE</span>`;
    }

    mgTd.appendChild(mgRow);
    tr.appendChild(mgTd);
    tbody.appendChild(tr);
  }
}

function renderCaddySnippet() {
  const customRoutes = cachedRoutes.filter(
    (r) => !["/administration", "/symontraining", "/portal"].includes(r.slug)
  );
  const extraBlocks = customRoutes
    .map((r) => {
      const upstream = r.target_url || "127.0.0.1:9301";
      const authBlock = r.is_public
        ? ""
        : `        forward_auth 127.0.0.1:9100 {\n            uri /api/auth/check\n            copy_headers X-Symon-User\n        }\n`;
      return `    handle ${r.slug}* {\n${authBlock}        reverse_proxy ${upstream.replace(/^https?:\/\//, "")}\n    }`;
    })
    .join("\n\n");

  const snippet = `symoneural.com, www.symoneural.com {
    # Existing routes (keep if still used)
    handle /docs* { reverse_proxy 127.0.0.1:65080 }
    handle /openapi.json* { reverse_proxy 127.0.0.1:65080 }
    handle /symon_links/* { reverse_proxy 127.0.0.1:65080 }

    # SyMoNeuRaL Landing, Administration, SymonTraining & Portal
    handle /administration* {
        reverse_proxy 127.0.0.1:8000 { flush_interval -1 }
    }
    handle /symontraining* {
        reverse_proxy 127.0.0.1:8000 { flush_interval -1 }
    }
    handle /portal* {
        reverse_proxy 127.0.0.1:8000 { flush_interval -1 }
    }
${extraBlocks ? "\n" + extraBlocks + "\n" : ""}
    # Public Under-Construction Landing Page (/)
    handle {
        reverse_proxy 127.0.0.1:8000
    }
}`;
  $("caddy-snippet").textContent = snippet;
}

async function renderSessions() {
  const tbody = $("adm-sessions-tbody");
  const res = await reqJson("/api/admin/sessions");
  tbody.innerHTML = "";
  for (const s of res.sessions || []) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="mono">${s.id}</td>
      <td class="mono">${esc(s.email)} <span class="badge">${esc(s.role)}</span></td>
      <td class="mono">${esc(s.ip_addr || "—")}</td>
      <td class="mono">${esc((s.created_utc || "").slice(0, 19).replace("T", " "))}</td>
      <td class="mono">${esc((s.expires_utc || "").slice(0, 19).replace("T", " "))}</td>
      <td></td>
    `;
    const revBtn = document.createElement("button");
    revBtn.className = "btn btn-sm btn-danger";
    revBtn.textContent = "Revoke";
    revBtn.addEventListener("click", async () => {
      await reqJson(`/api/admin/sessions/${s.id}`, { method: "DELETE" });
      await boot();
    });
    tr.lastElementChild.appendChild(revBtn);
    tbody.appendChild(tr);
  }
}

async function loadAdminData() {
  const [uRes, rRes, tRes, bRes] = await Promise.all([
    reqJson("/api/admin/users"),
    reqJson("/api/admin/routes"),
    reqJson("/api/admin/tokens"),
    reqJson("/api/admin/billing/summary"),
  ]);
  cachedUsers = uRes.users || [];
  cachedRoutes = rRes.routes || [];
  renderUsersTable();
  renderAccessMatrix();
  renderTokensAndBilling(tRes.tokens || [], bRes);
  renderCaddySnippet();
  await renderSessions();
}

function renderTokensAndBilling(tokens, billing) {
  // Populate owner/admin dropdown for Bearer token minting
  const tokSel = $("tok-user-select");
  if (tokSel) {
    tokSel.innerHTML = "";
    for (const u of cachedUsers.filter((x) => ["owner", "admin"].includes(x.role))) {
      const opt = document.createElement("option");
      opt.value = u.id;
      opt.textContent = `${u.email} (${u.role})`;
      tokSel.appendChild(opt);
    }
  }

  // Populate grant-tokens user dropdown
  const gSel = $("grant-user-select");
  if (gSel) {
    gSel.innerHTML = "";
    for (const u of cachedUsers) {
      const opt = document.createElement("option");
      opt.value = u.id;
      opt.textContent = `${u.email} (${u.role})`;
      gSel.appendChild(opt);
    }
  }

  // Render issued Bearer tokens
  const tBody = $("adm-tokens-tbody");
  if (tBody) {
    tBody.innerHTML = "";
    if (!tokens.length) {
      tBody.innerHTML = `<tr><td colspan="8" style="color:var(--dim);">No Bearer tokens minted yet.</td></tr>`;
    } else {
      for (const t of tokens) {
        const active = !t.revoked_utc;
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${t.id}</td>
          <td class="mono">${esc(t.email)}</td>
          <td>${esc(t.label)}</td>
          <td><span class="badge up">${esc(t.scope)}</span></td>
          <td class="mono">${esc(t.token_prefix)}…</td>
          <td class="mono">${esc((t.last_used_utc || "never").slice(0, 19).replace("T", " "))}</td>
          <td><span class="badge ${active ? "up" : "down"}">${active ? "ACTIVE" : "REVOKED"}</span></td>
          <td></td>
        `;
        if (active) {
          const revBtn = document.createElement("button");
          revBtn.className = "btn btn-sm btn-danger";
          revBtn.textContent = "Revoke";
          revBtn.addEventListener("click", async () => {
            await reqJson(`/api/admin/tokens/${t.id}`, { method: "DELETE" });
            await loadAdminData();
          });
          tr.lastElementChild.appendChild(revBtn);
        }
        tBody.appendChild(tr);
      }
    }
  }

  // Render Stripe billing stats & customer wallets
  if (billing) {
    const st = billing.stripe || {};
    $("bill-stripe-mode").textContent = (st.mode || "unconfigured").toUpperCase();
    $("bill-stripe-wh").textContent = `webhook: ${st.webhook_configured ? "configured" : "not set"}`;
    $("bill-revenue").textContent = `$${Number(billing.revenue_usd || 0).toFixed(2)}`;
    $("bill-tok-stats").textContent = `${Number(billing.tokens_sold || 0).toLocaleString()} sold · ${Number(billing.tokens_consumed || 0).toLocaleString()} spent`;

    const wBody = $("adm-wallets-tbody");
    wBody.innerHTML = "";
    const wallets = billing.wallets || [];
    if (!wallets.length) {
      wBody.innerHTML = `<tr><td colspan="5" style="color:var(--dim);">No customer wallets yet.</td></tr>`;
    } else {
      for (const w of wallets) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${esc(w.email || `user#${w.user_id}`)}</td>
          <td class="mono">${Number(w.balance_tokens).toLocaleString()}</td>
          <td class="mono">${Number(w.lifetime_purchased).toLocaleString()}</td>
          <td class="mono">${Number(w.lifetime_spent).toLocaleString()}</td>
          <td class="mono">${esc((w.updated_utc || "").slice(0, 19).replace("T", " "))}</td>
        `;
        wBody.appendChild(tr);
      }
    }
  }
}

// --- Tabs ---
document.querySelectorAll(".tab-btn").forEach((btn) =>
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  })
);

// --- Auth Forms ---
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("login-msg", "");
  const btn = $("btn-login-submit");
  btn.disabled = true;
  try {
    const res = await reqJson("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: $("login-email").value.trim(),
        password: $("login-password").value,
      }),
    });
    $("login-password").value = "";
    const params = new URLSearchParams(window.location.search);
    const nextUrl = params.get("next");
    if (nextUrl && nextUrl.startsWith("/") && !nextUrl.startsWith("//")) {
      window.location.href = nextUrl;
      return;
    }
    if (res.redirect && res.redirect !== "/administration/") {
      window.location.href = res.redirect;
      return;
    }
    await boot();
  } catch (err) {
    showMsg("login-msg", err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

$("setup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("setup-msg", "");
  const pw1 = $("setup-pw1").value;
  const pw2 = $("setup-pw2").value;
  if (pw1 !== pw2) {
    showMsg("setup-msg", "Passwords do not match.", "err");
    return;
  }
  try {
    const res = await reqJson("/api/auth/setup-password", {
      method: "POST",
      body: JSON.stringify({ token: $("setup-token").value.trim(), new_password: pw1 }),
    });
    showMsg("setup-msg", `Password set for ${res.email}! Redirecting to sign in...`, "ok");
    setTimeout(() => {
      window.location.href = "/administration/";
    }, 1200);
  } catch (err) {
    showMsg("setup-msg", err.message, "err");
  }
});

$("btn-logout").addEventListener("click", async () => {
  await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
  currentUser = null;
  showScreen("login");
});

$("btn-refresh-all").addEventListener("click", boot);

// --- Admin CRUD Forms ---
$("create-user-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("create-user-msg", "");
  try {
    const pw = $("new-user-pw").value;
    const res = await reqJson("/api/admin/users", {
      method: "POST",
      body: JSON.stringify({
        email: $("new-user-email").value.trim(),
        role: $("new-user-role").value,
        password: pw ? pw : null,
      }),
    });
    $("new-user-email").value = "";
    $("new-user-pw").value = "";
    showMsg("create-user-msg", `Created ${res.user.email} (${res.user.role}).`, "ok");
    await loadAdminData();
  } catch (err) {
    showMsg("create-user-msg", err.message, "err");
  }
});

$("change-pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("change-pw-msg", "");
  const p1 = $("chg-pw-new1").value;
  const p2 = $("chg-pw-new2").value;
  if (p1 !== p2) {
    showMsg("change-pw-msg", "New passwords do not match.", "err");
    return;
  }
  try {
    await reqJson("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password: $("chg-pw-cur").value, new_password: p1 }),
    });
    $("chg-pw-cur").value = "";
    $("chg-pw-new1").value = "";
    $("chg-pw-new2").value = "";
    showMsg("change-pw-msg", "Password updated cleanly.", "ok");
  } catch (err) {
    showMsg("change-pw-msg", err.message, "err");
  }
});

$("create-route-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("create-route-msg", "");
  try {
    const res = await reqJson("/api/admin/routes", {
      method: "POST",
      body: JSON.stringify({
        slug: $("new-route-slug").value.trim(),
        name: $("new-route-name").value.trim(),
        target_url: $("new-route-target").value.trim(),
        is_public: $("new-route-public").checked,
        description: $("new-route-desc").value.trim(),
      }),
    });
    $("new-route-slug").value = "";
    $("new-route-name").value = "";
    $("new-route-target").value = "";
    $("new-route-desc").value = "";
    $("new-route-public").checked = false;
    showMsg("create-route-msg", `Registered ${res.route.slug}.`, "ok");
    await loadAdminData();
  } catch (err) {
    showMsg("create-route-msg", err.message, "err");
  }
});

$("create-token-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await reqJson("/api/admin/tokens", {
      method: "POST",
      body: JSON.stringify({
        user_id: Number($("tok-user-select").value),
        label: $("tok-label").value.trim(),
        scope: "symontraining",
      }),
    });
    $("tok-label").value = "";
    const box = $("tok-created-box");
    box.style.display = "block";
    box.innerHTML = `<strong>Copy Bearer token now (shown ONCE) for ${esc(res.token.email)}:</strong><br />${esc(res.token.token)}`;
    await loadAdminData();
  } catch (err) {
    alert(`Token creation failed: ${err.message}`);
  }
});

$("grant-tokens-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("grant-msg", "");
  try {
    const res = await reqJson("/api/admin/billing/grant", {
      method: "POST",
      body: JSON.stringify({
        user_id: Number($("grant-user-select").value),
        tokens: Number($("grant-tokens-amt").value),
        note: $("grant-tokens-note").value.trim() || "Admin grant",
      }),
    });
    showMsg("grant-msg", `Granted! New balance for ${res.wallet.email}: ${Number(res.wallet.balance_tokens).toLocaleString()} tokens.`, "ok");
    await loadAdminData();
  } catch (err) {
    showMsg("grant-msg", err.message, "err");
  }
});

async function boot() {
  const params = new URLSearchParams(window.location.search);
  const setupTok = params.get("setup");
  if (setupTok) {
    $("setup-token").value = setupTok;
    showScreen("setup");
    return;
  }

  try {
    const me = await reqJson("/api/auth/me");
    if (!me.authenticated || !me.user) {
      showScreen("login");
      return;
    }
    currentUser = me.user;
    if (currentUser.role === "customer") {
      window.location.href = "/symonchat/";
      return;
    }
    $("adm-user-pill").textContent = `${currentUser.email} · ${currentUser.role}`;
    renderMyApps(currentUser);
    showScreen("dashboard");

    const isAdmin = currentUser.role === "owner" || currentUser.role === "admin";
    $("admin-controls-wrap").style.display = isAdmin ? "block" : "none";
    $("member-only-note").style.display = isAdmin ? "none" : "block";
    if (isAdmin) {
      await loadAdminData();
    }
  } catch (err) {
    showScreen("login");
    showMsg("login-msg", `Cannot reach auth API: ${err.message}`, "err");
  }
}

boot();

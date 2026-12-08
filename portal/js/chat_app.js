/**
 * portal/js/chat_app.js — Commercial ChatGPT-Grade SymonChat Controller (/symonchat/)
 * Zero external dependencies: multi-conversation sidebar, safe Markdown + code copy,
 * SSE streaming with Stop button, Stripe Checkout modal, and live token ledger.
 */

const $ = (id) => document.getElementById(id);

let currentUser = null;
let walletState = { unlimited: false, balance_tokens: 0 };
let conversations = [];
let activeConvId = null;
let activeStreamAbort = null;

function basePrefix() {
  const origin = window.location.origin;
  const p = window.location.pathname || "/";
  if (p === "/symonchat" || p.startsWith("/symonchat/")) return `${origin}/symonchat`;
  return origin;
}

function storeKey() {
  return `symonchat_convs_${currentUser?.email || "anon"}`;
}

function loadConversations() {
  try {
    conversations = JSON.parse(localStorage.getItem(storeKey()) || "[]");
  } catch {
    conversations = [];
  }
  if (!Array.isArray(conversations)) conversations = [];
}

function saveConversations() {
  try {
    localStorage.setItem(storeKey(), JSON.stringify(conversations.slice(0, 40)));
  } catch {
    // ignore storage quota errors
  }
}

function activeConv() {
  return conversations.find((c) => c.id === activeConvId) || null;
}

async function reqJson(path, opts = {}) {
  const res = await fetch(`${basePrefix()}${path}`, {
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

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Zero-dependency safe Markdown renderer (fenced code blocks, inline code, bold, bullets, paragraphs). */
function renderMarkdown(raw) {
  const text = String(raw || "");
  const parts = text.split(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g);
  let html = "";
  for (let i = 0; i < parts.length; i++) {
    if (i % 3 === 0) {
      const blocks = parts[i].split(/\n{2,}/);
      for (const blk of blocks) {
        const trimmed = blk.trim();
        if (!trimmed) continue;
        const lines = trimmed.split("\n");
        if (lines.every((l) => /^[-*]\s+/.test(l.trim()))) {
          const lis = lines
            .map((l) => `<li>${formatInline(l.trim().replace(/^[-*]\s+/, ""))}</li>`)
            .join("");
          html += `<ul>${lis}</ul>`;
        } else {
          html += `<p>${lines.map(formatInline).join("<br />")}</p>`;
        }
      }
    } else if (i % 3 === 1) {
      const lang = esc(parts[i] || "code");
      const code = esc((parts[i + 1] || "").replace(/\n$/, ""));
      html += `<div class="code-wrap"><div class="code-bar"><span>${lang}</span><button class="btn btn-sm copy-code-btn" type="button">Copy</button></div><pre><code>${code}</code></pre></div>`;
      i++; // skip code body index
    }
  }
  return html || "<p></p>";
}

function formatInline(s) {
  let out = esc(s);
  out = out.replace(/`([^`]+)`/g, '<code class="inline">$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return out;
}

function bindCopyButtons(root) {
  root.querySelectorAll(".copy-code-btn").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      const code = btn.closest(".code-wrap")?.querySelector("code")?.textContent || "";
      navigator.clipboard?.writeText(code);
      btn.textContent = "Copied!";
      setTimeout(() => (btn.textContent = "Copy"), 1200);
    });
  });
}

function showAuthMsg(text, kind = "") {
  const el = $("sc-auth-msg");
  el.textContent = text;
  el.className = `notice ${kind}`.trim();
  el.style.display = text ? "block" : "none";
}

function showView(signedIn) {
  $("sc-auth-view").style.display = signedIn ? "none" : "flex";
  $("sc-chat-view").style.display = signedIn ? "grid" : "none";
  const isAdmin = signedIn && currentUser && ["owner", "admin"].includes(currentUser.role);
  $("sc-admin-link").style.display = isAdmin ? "inline-flex" : "none";
}

function updateBalanceUi() {
  const pill = $("sc-balance-pill");
  const zeroBanner = $("sc-zero-banner");
  if (walletState.unlimited) {
    pill.innerHTML = `<span style="color:var(--accent);">UNLIMITED</span> <span class="badge up">${esc(currentUser.role.toUpperCase())}</span>`;
    zeroBanner.style.display = "none";
  } else {
    const bal = Number(walletState.balance_tokens || 0);
    pill.innerHTML = `<i class="dot ${bal > 0 ? "up" : "warn"}" style="display:inline-block;margin-right:6px;"></i>${bal.toLocaleString()} tok`;
    zeroBanner.style.display = bal <= 0 ? "flex" : "none";
  }
}

async function refreshBalance() {
  const data = await reqJson("/api/billing/balance");
  walletState = data;
  if (data.active_model_label && $("sc-model-chip")) {
    $("sc-model-chip").textContent = data.active_model_label;
  }
  if (data.build_note && $("sc-build-note")) {
    $("sc-build-note").textContent = data.build_note;
  }
  updateBalanceUi();

  const tbody = $("sc-ledger-tbody");
  tbody.innerHTML = "";
  const items = data.ledger || [];
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="5" style="color:var(--dim);">No purchases or usage recorded yet.</td></tr>`;
  } else {
    for (const row of items) {
      const tr = document.createElement("tr");
      const deltaStr = row.delta_tokens >= 0 ? `+${row.delta_tokens.toLocaleString()}` : row.delta_tokens.toLocaleString();
      tr.innerHTML = `
        <td class="mono">${esc((row.created_utc || "").slice(0, 19).replace("T", " "))}</td>
        <td><span class="badge ${row.delta_tokens >= 0 ? "up" : ""}">${esc(row.kind)}</span></td>
        <td class="mono">${deltaStr}</td>
        <td class="mono">${Number(row.balance_after).toLocaleString()}</td>
        <td style="color:var(--dim);font-size:12px;">${esc(row.note)}</td>
      `;
      tbody.appendChild(tr);
    }
  }
}

async function loadPacks() {
  const data = await reqJson("/api/billing/packs");
  const mode = data.stripe?.mode || "unconfigured";
  $("sc-stripe-mode").textContent =
    mode === "live"
      ? "Stripe Live Checkout · Instant token delivery"
      : mode === "test"
      ? "Stripe Sandbox Mode · Test card 4242 4242 4242 4242"
      : "Stripe not configured yet";

  const grid = $("sc-packs-grid");
  grid.innerHTML = "";
  for (const p of data.packs || []) {
    const card = document.createElement("div");
    card.className = `pack-card ${p.id === "pro" ? "featured" : ""}`;
    card.innerHTML = `
      <div class="row" style="justify-content:space-between;">
        <strong>${esc(p.name)}</strong>
        ${p.id === "pro" ? `<span class="badge up">MOST POPULAR</span>` : ""}
      </div>
      <div class="pack-price">${esc(p.price_display)}</div>
      <div class="pack-tokens">${Number(p.tokens).toLocaleString()} tokens</div>
      <div class="pack-desc">${esc(p.description)}</div>
      <button class="btn btn-primary" type="button">Buy ${esc(p.name)}</button>
    `;
    const btn = card.querySelector("button");
    btn.addEventListener("click", async () => {
      const msg = $("sc-packs-msg");
      msg.style.display = "none";
      btn.disabled = true;
      btn.textContent = "Opening Stripe Checkout...";
      try {
        const res = await reqJson("/api/billing/checkout", {
          method: "POST",
          body: JSON.stringify({ pack_id: p.id }),
        });
        window.location.href = res.checkout_url;
      } catch (err) {
        msg.textContent = err.message;
        msg.className = "notice err";
        msg.style.display = "block";
        btn.disabled = false;
        btn.textContent = `Buy ${p.name}`;
      }
    });
    grid.appendChild(card);
  }
}

// --- Conversation Management ---
function renderSidebar() {
  const list = $("conv-list");
  list.innerHTML = "";
  for (const c of conversations) {
    const item = document.createElement("div");
    item.className = `conv-item ${c.id === activeConvId ? "active" : ""}`;
    item.innerHTML = `<span class="conv-title">${esc(c.title || "New Chat")}</span><button class="conv-del" title="Delete chat" type="button">×</button>`;
    item.addEventListener("click", (e) => {
      if (e.target.classList.contains("conv-del")) return;
      activeConvId = c.id;
      $("sc-rail").classList.remove("open");
      renderSidebar();
      renderThread();
    });
    item.querySelector(".conv-del").addEventListener("click", () => {
      conversations = conversations.filter((x) => x.id !== c.id);
      if (activeConvId === c.id) activeConvId = conversations[0]?.id || null;
      saveConversations();
      renderSidebar();
      renderThread();
    });
    list.appendChild(item);
  }
}

function createNewChat() {
  activeConvId = null;
  $("active-conv-title").textContent = "New Chat";
  $("sc-rail").classList.remove("open");
  renderSidebar();
  renderThread();
  $("sc-input").focus();
}

function appendTurnDom(msg, streaming = false) {
  const log = $("sc-log");
  const row = document.createElement("div");
  row.className = `turn ${msg.role}`;

  if (msg.role === "user") {
    const b = document.createElement("div");
    b.className = "bubble";
    b.textContent = msg.content;
    row.appendChild(b);
    log.appendChild(row);
    return { body: b, meta: null };
  }

  const av = document.createElement("div");
  av.className = "avatar";
  av.textContent = "S";
  const col = document.createElement("div");
  col.className = "asst-col";
  const body = document.createElement("div");
  body.className = `asst-body ${streaming ? "cursor-blink" : ""}`;
  body.innerHTML = renderMarkdown(msg.content);
  bindCopyButtons(body);

  const meta = document.createElement("div");
  meta.className = "asst-meta";
  meta.textContent = msg.meta || (streaming ? "generating..." : "");
  if (!streaming && msg.content) {
    const copyBtn = document.createElement("button");
    copyBtn.className = "btn btn-sm";
    copyBtn.style.padding = "2px 7px";
    copyBtn.style.fontSize = "10.5px";
    copyBtn.textContent = "Copy";
    copyBtn.addEventListener("click", () => {
      navigator.clipboard?.writeText(msg.content);
      copyBtn.textContent = "Copied";
      setTimeout(() => (copyBtn.textContent = "Copy"), 1200);
    });
    meta.appendChild(copyBtn);
  }

  col.append(body, meta);
  row.append(av, col);
  log.appendChild(row);
  return { body, meta };
}

function renderThread() {
  const conv = activeConv();
  const log = $("sc-log");
  log.innerHTML = "";
  if (!conv || !conv.messages.length) {
    $("sc-welcome").style.display = "flex";
    $("active-conv-title").textContent = "New Chat";
    return;
  }
  $("sc-welcome").style.display = "none";
  $("active-conv-title").textContent = conv.title || "SymonChat";
  for (const m of conv.messages) {
    appendTurnDom(m, false);
  }
  $("sc-scroll").scrollTop = $("sc-scroll").scrollHeight;
}

// --- Streaming Send / Stop ---
function setStreamingUi(isStreaming) {
  const btn = $("btn-sc-send");
  if (isStreaming) {
    btn.textContent = "■";
    btn.classList.add("stop");
    btn.title = "Stop generating";
    $("sc-foot-status").textContent = "Streaming...";
  } else {
    btn.textContent = "↑";
    btn.classList.remove("stop");
    btn.title = "Send message";
    $("sc-foot-status").textContent = "Ready";
  }
}

async function sendMessage(overrideText = null) {
  if (activeStreamAbort) {
    activeStreamAbort.abort();
    activeStreamAbort = null;
    setStreamingUi(false);
    return;
  }

  const input = $("sc-input");
  const text = (overrideText !== null ? overrideText : input.value).trim();
  if (!text) return;

  if (!walletState.unlimited && Number(walletState.balance_tokens || 0) <= 0) {
    openPacksModal();
    return;
  }

  input.value = "";
  autoSizeTextarea();

  let conv = activeConv();
  if (!conv) {
    conv = {
      id: `c_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      title: text.slice(0, 44),
      messages: [],
    };
    conversations.unshift(conv);
    activeConvId = conv.id;
  }
  conv.messages.push({ role: "user", content: text });
  saveConversations();
  renderSidebar();

  $("sc-welcome").style.display = "none";
  $("active-conv-title").textContent = conv.title;
  appendTurnDom({ role: "user", content: text }, false);
  const { body, meta } = appendTurnDom({ role: "assistant", content: "" }, true);
  $("sc-scroll").scrollTop = $("sc-scroll").scrollHeight;

  const ctrl = new AbortController();
  activeStreamAbort = ctrl;
  setStreamingUi(true);

  let fullReply = "";
  let usage = null;
  try {
    const res = await fetch(`${basePrefix()}/v1/chat/completions`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      signal: ctrl.signal,
      body: JSON.stringify({
        messages: conv.messages.slice(-10).map((m) => ({ role: m.role, content: m.content })),
        max_tokens: Number($("sc-max-tokens").value || 256),
        temperature: Number($("sc-temp").value || 0.7),
        stream: true,
      }),
    });

    if (res.status === 402) {
      conv.messages.pop();
      saveConversations();
      body.classList.remove("cursor-blink");
      body.innerHTML = `<p style="color:var(--amber);">Out of SymonChat tokens. Choose a token pack to continue.</p>`;
      if (meta) meta.textContent = "0 tokens";
      openPacksModal();
      return;
    }
    if (!res.ok) {
      const errText = await res.text();
      throw new Error(errText || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const raw of lines) {
        const line = raw.trim();
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") continue;
        try {
          const chunk = JSON.parse(payload);
          const delta = chunk.choices?.[0]?.delta?.content;
          if (delta) {
            fullReply += delta;
            body.innerHTML = renderMarkdown(fullReply);
            $("sc-scroll").scrollTop = $("sc-scroll").scrollHeight;
          }
          if (chunk.usage) usage = chunk.usage;
        } catch {
          // ignore partial chunks
        }
      }
    }

    body.classList.remove("cursor-blink");
    bindCopyButtons(body);
    let metaText = "";
    if (usage) {
      const rem = usage.remaining_tokens !== undefined ? ` · ${Number(usage.remaining_tokens).toLocaleString()} left` : "";
      metaText = `${usage.total_tokens} tok · ${usage.tok_per_sec} tok/s${rem}`;
      if (usage.remaining_tokens !== undefined) {
        walletState.balance_tokens = usage.remaining_tokens;
        updateBalanceUi();
      }
    }
    if (meta) meta.textContent = metaText || "done";
    conv.messages.push({ role: "assistant", content: fullReply, meta: metaText });
    saveConversations();
    refreshBalance().catch(() => {});
  } catch (err) {
    body.classList.remove("cursor-blink");
    if (err.name === "AbortError") {
      if (fullReply) {
        conv.messages.push({ role: "assistant", content: fullReply, meta: "stopped" });
        saveConversations();
      }
      if (meta) meta.textContent = "stopped";
    } else {
      body.innerHTML = `<p style="color:var(--red);">[Error: ${esc(err.message)}]</p>`;
      if (meta) meta.textContent = "failed";
    }
  } finally {
    activeStreamAbort = null;
    setStreamingUi(false);
  }
}

// --- Modals & UI Wiring ---
function openPacksModal() {
  $("modal-packs").classList.add("open");
  loadPacks().catch(() => {});
}
function closePacksModal() {
  $("modal-packs").classList.remove("open");
}
function openLedgerModal() {
  $("modal-ledger").classList.add("open");
  refreshBalance().catch(() => {});
}
function closeLedgerModal() {
  $("modal-ledger").classList.remove("open");
}

function autoSizeTextarea() {
  const ta = $("sc-input");
  ta.style.height = "auto";
  ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
}

$("sc-input").addEventListener("input", autoSizeTextarea);
$("sc-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});
$("btn-sc-send").addEventListener("click", () => sendMessage());
$("btn-new-chat").addEventListener("click", createNewChat);
$("btn-toggle-packs").addEventListener("click", openPacksModal);
$("btn-zero-buy").addEventListener("click", openPacksModal);
$("btn-close-packs").addEventListener("click", closePacksModal);
$("btn-toggle-ledger").addEventListener("click", openLedgerModal);
$("btn-close-ledger").addEventListener("click", closeLedgerModal);
$("modal-packs").addEventListener("click", (e) => { if (e.target === $("modal-packs")) closePacksModal(); });
$("modal-ledger").addEventListener("click", (e) => { if (e.target === $("modal-ledger")) closeLedgerModal(); });
const settingsButton = $("btn-settings");
const settingsPanel = $("settings-pop");
function setSettingsOpen(open, restoreFocus = false) {
  settingsPanel.classList.toggle("open", open);
  settingsButton.setAttribute("aria-expanded", String(open));
  if (restoreFocus) settingsButton.focus();
}
settingsButton.addEventListener("click", () => setSettingsOpen(!settingsPanel.classList.contains("open")));
for (const node of [settingsButton, settingsPanel]) {
  node.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !settingsPanel.classList.contains("open")) return;
    event.preventDefault();
    setSettingsOpen(false, true);
  });
}
document.addEventListener("pointerdown", (event) => {
  if (!settingsPanel.contains(event.target) && !settingsButton.contains(event.target)) {
    setSettingsOpen(false);
  }
});
$("btn-mobile-rail").addEventListener("click", () => $("sc-rail").classList.toggle("open"));
document.querySelectorAll(".starter-card").forEach((card) =>
  card.addEventListener("click", () => sendMessage(card.dataset.prompt))
);

// Auth Forms
$("tab-signin").addEventListener("click", () => {
  $("tab-signin").classList.add("active");
  $("tab-signup").classList.remove("active");
  $("sc-signin-form").style.display = "block";
  $("sc-signup-form").style.display = "none";
  showAuthMsg("");
});
$("tab-signup").addEventListener("click", () => {
  $("tab-signup").classList.add("active");
  $("tab-signin").classList.remove("active");
  $("sc-signup-form").style.display = "block";
  $("sc-signin-form").style.display = "none";
  showAuthMsg("");
});

$("sc-signin-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showAuthMsg("");
  try {
    await reqJson("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: $("sc-in-email").value.trim(), password: $("sc-in-pw").value }),
    });
    $("sc-in-pw").value = "";
    await boot();
  } catch (err) {
    showAuthMsg(err.message, "err");
  }
});

$("sc-signup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  showAuthMsg("");
  const p1 = $("sc-up-pw1").value;
  const p2 = $("sc-up-pw2").value;
  if (p1 !== p2) {
    showAuthMsg("Passwords do not match.", "err");
    return;
  }
  try {
    await reqJson("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ email: $("sc-up-email").value.trim(), password: p1 }),
    });
    $("sc-up-pw1").value = "";
    $("sc-up-pw2").value = "";
    await boot();
  } catch (err) {
    showAuthMsg(err.message, "err");
  }
});

$("btn-sc-logout").addEventListener("click", async () => {
  await reqJson("/api/auth/logout", { method: "POST" }).catch(() => {});
  currentUser = null;
  activeConvId = null;
  showView(false);
});

async function boot() {
  const params = new URLSearchParams(window.location.search);
  const checkoutState = params.get("checkout");
  const sessionId = params.get("session_id");
  if (checkoutState === "success") {
    $("sc-checkout-banner").textContent = "Returned from Stripe. Check History for the purchase once the credit posts.";
    $("sc-checkout-banner").style.display = "block";
  } else if (checkoutState === "cancelled") {
    $("sc-checkout-banner").textContent = "Stripe Checkout cancelled — no charge was made.";
    $("sc-checkout-banner").className = "notice";
    $("sc-checkout-banner").style.display = "block";
  }

  try {
    const me = await reqJson("/api/auth/me");
    if (!me.authenticated || !me.user) {
      showView(false);
      return;
    }
    currentUser = me.user;
    $("sc-user-sub").textContent = currentUser.email;
    loadConversations();
    activeConvId = conversations[0]?.id || null;
    showView(true);
    renderSidebar();
    renderThread();
    if (checkoutState === "success" && sessionId && sessionId.startsWith("cs_")) {
      try {
        const verified = await reqJson("/api/billing/verify-session", {
          method: "POST",
          body: JSON.stringify({ session_id: sessionId }),
        });
        if (verified.paid) {
          $("sc-checkout-banner").textContent = "Stripe payment confirmed — tokens credited. See History for details.";
          $("sc-checkout-banner").style.display = "block";
        }
        window.history.replaceState({}, "", window.location.pathname);
      } catch {
        // Keep the neutral redirect notice if Stripe verification cannot complete yet.
      }
    }
    await refreshBalance();
    if (!walletState.unlimited && Number(walletState.balance_tokens || 0) <= 0) {
      openPacksModal();
    }
  } catch (err) {
    showView(false);
    showAuthMsg(`Service unavailable: ${err.message}`, "err");
  }
}

boot();

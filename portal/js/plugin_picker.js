const byId = (id) => document.getElementById(id);
const dialog = byId("sc-plugins");
const form = byId("sc-plugins-form");
const directory = byId("sc-plugins-directory");
const search = byId("sc-plugins-search");
const status = byId("sc-plugins-message");
const list = byId("sc-plugins-list");
const empty = byId("sc-plugins-empty");
const scopes = [...dialog.querySelectorAll("[data-plugin-scope]")];
const key = "symonchat.plugin-directory.v1";
const workspace = [{ name: "Symon MCP", description: "Workspace bridge for Symon tools. Chat activation is not configured in this picker." }];
let scope = "workspace";
let saved = [];
try {
  const data = JSON.parse(localStorage.getItem(key) ?? "[]");
  if (Array.isArray(data)) saved = data.filter((item) =>
    item && typeof item.name === "string" && typeof item.url === "string" && typeof item.description === "string").slice(0, 50);
} catch { /* Storage can be unavailable in a browser privacy mode. */ }

function persist(next) {
  try { localStorage.setItem(key, JSON.stringify(next)); }
  catch { status.textContent = "This browser did not allow saving."; return false; }
  saved = next;
  return true;
}

function render() {
  const query = search.value.trim().toLowerCase();
  const items = scope === "workspace" ? workspace : scope === "personal" ? saved : [];
  const matches = items.filter((item) =>
    [item.name, item.description, item.url].join(" ").toLowerCase().includes(query));
  list.replaceChildren();
  for (const item of matches) {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    name.textContent = item.name;
    row.append(name);
    for (const value of [item.description, item.url]) {
      if (!value) continue;
      const detail = document.createElement("p");
      detail.textContent = value;
      row.append(detail);
    }
    if (scope === "personal") {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-sm";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", "Remove " + item.name);
      remove.addEventListener("click", () => {
        if (!persist(saved.filter((candidate) => candidate !== item))) return;
        render();
        search.focus();
        status.textContent = "Server removed.";
      });
      row.append(remove);
    }
    list.append(row);
  }
  empty.hidden = matches.length > 0;
  empty.textContent = query && items.length ? "No matching plugins." : scope === "public"
    ? "No public catalog is configured." : "No saved servers.";
  for (const button of scopes) button.setAttribute("aria-pressed", String(button.dataset.pluginScope === scope));
}

function view(custom) {
  directory.hidden = custom;
  form.hidden = !custom;
  byId("sc-plugins-browse").setAttribute("aria-pressed", String(!custom));
  byId("sc-plugins-custom").setAttribute("aria-pressed", String(custom));
  status.textContent = "";
  if (!custom) render();
}

byId("btn-sc-plugins").addEventListener("click", () => {
  view(false);
  if (!dialog.open) dialog.showModal();
});
byId("sc-plugins-close").addEventListener("click", () => dialog.close());
byId("sc-plugins-browse").addEventListener("click", () => view(false));
byId("sc-plugins-custom").addEventListener("click", () => view(true));
search.addEventListener("input", render);
for (const button of scopes) button.addEventListener("click", () => { scope = button.dataset.pluginScope; render(); });

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const name = byId("sc-plugin-name").value.trim();
  const description = byId("sc-plugin-description").value.trim();
  let url;
  try { url = new URL(byId("sc-plugin-url").value.trim()); }
  catch { status.textContent = "Enter a valid HTTPS URL."; return; }
  if (!name || url.protocol !== "https:" || url.username || url.password || url.search || url.hash) {
    status.textContent = "Enter a name and an HTTPS URL without credentials, query parameters, or a fragment.";
    return;
  }
  if (saved.some((item) => item.url === url.href)) { status.textContent = "This server is already saved."; return; }
  if (saved.length >= 50) { status.textContent = "Remove a saved server before adding another."; return; }
  if (!persist([...saved, { name, description, url: url.href }])) return;
  form.reset();
  search.value = "";
  scope = "personal";
  view(false);
  byId("sc-plugins-browse").focus();
  status.textContent = "Server saved. Not connected to chat.";
});

export const PRIVACY_BADGE_LABELS = {
  standard: "Web + MCP",
  direct_web: "Direct Web",
  zero_egress: "Local Only",
  offline: "Tools Off",
};

export function convKey(email) {
  return `symonchat_convs_v2_${email || "user"}`;
}

export function loadConvs(email) {
  try {
    const parsed = JSON.parse(localStorage.getItem(convKey(email)) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveConvs(email, list) {
  try {
    localStorage.setItem(convKey(email), JSON.stringify(list.slice(0, 40)));
  } catch {
    // ignore quota errors
  }
}

export function exportConversationMarkdown(conv, modelLabel) {
  if (!conv || !Array.isArray(conv.messages) || conv.messages.length === 0) return;
  const lines = [`# ${conv.title || "SymonChat Conversation"}`, ""];
  for (const m of conv.messages) {
    if (!m || m.suggestState || m.guestAuthPrompt) continue;
    const roleTitle = m.role === "user" ? "User" : modelLabel || "Symon 27B";
    lines.push(`## ${roleTitle}`);
    if (m.reasoning) {
      lines.push(`<details><summary>Reasoning</summary>\n\n${m.reasoning}\n\n</details>`, "");
    }
    if (m.content) lines.push(m.content, "");
  }
  const slug =
    String(conv.title || "symonchat")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 48) || "symonchat";
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = `${slug}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}

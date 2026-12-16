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

const LEGACY_SUGGEST_META_RE =
  /^0 tokens · (?:\/suggest|awaiting confirmation|feedback (?:submitted|error)|cancelled)$/i;
const LEGACY_SUGGEST_REPLY_META_RE =
  /^0 tokens · (?:awaiting confirmation|feedback (?:submitted|error)|cancelled)$/i;
const SUGGEST_CMD_RE = /^\/suggest(?:\s+|$)/i;

export function isSuggestMessage(m) {
  if (!m || typeof m !== "object") return false;
  if (m.suggestTurn || m.suggestState || m.suggestTicketRef) return true;
  if (m.role === "assistant" && LEGACY_SUGGEST_META_RE.test(String(m.meta || "").trim())) {
    return true;
  }
  if (m.role === "user" && typeof m.content === "string" && SUGGEST_CMD_RE.test(m.content.trim())) {
    return true;
  }
  return false;
}

export function isSuggestFlowTurn(messages, idx) {
  const m = messages?.[idx];
  if (!m) return false;
  if (isSuggestMessage(m)) return true;
  if (m.role === "user") {
    const next = messages?.[idx + 1];
    if (next && next.role === "assistant") {
      const nextMode = next.suggestState?.mode || "";
      if (
        (nextMode && nextMode !== "prompt") ||
        next.suggestTicketRef ||
        LEGACY_SUGGEST_REPLY_META_RE.test(String(next.meta || "").trim())
      ) {
        return true;
      }
    }
  }
  return false;
}

export function filterNonSuggestMessages(messages) {
  if (!Array.isArray(messages)) return [];
  return messages.filter((m, idx) => Boolean(m) && !isSuggestFlowTurn(messages, idx));
}

export function exportConversationMarkdown(conv, modelLabel) {
  if (!conv || !Array.isArray(conv.messages) || conv.messages.length === 0) return;
  const lines = [`# ${conv.title || "SymonChat Conversation"}`, ""];
  for (let i = 0; i < conv.messages.length; i += 1) {
    const m = conv.messages[i];
    if (!m || isSuggestFlowTurn(conv.messages, i) || m.guestAuthPrompt) continue;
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

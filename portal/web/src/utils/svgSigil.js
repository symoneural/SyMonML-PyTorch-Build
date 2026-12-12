/**
 * Shared SVG normalization, sanitization, metadata extraction, and file export
 * utilities for Symon Sigils / Symojis across inline cards and Artifact Drawer.
 */

export function sanitizeSvgMarkup(rawSvg, { autoClose = true } = {}) {
  const src = String(rawSvg || "").trim();
  if (!src) return { svg: "", valid: false, autoClosed: false };

  const startIdx = src.search(/<svg\b/i);
  if (startIdx === -1) return { svg: "", valid: false, autoClosed: false };

  let body = src.slice(startIdx);
  let autoClosed = false;

  const closeIdx = body.toLowerCase().lastIndexOf("</svg>");
  if (closeIdx !== -1) {
    body = body.slice(0, closeIdx + 6);
  } else if (autoClose) {
    // Strip an incomplete trailing open tag before auto-closing salvaged paths
    body = body.replace(/<[^>]*$/, "").trimEnd() + "\n</svg>";
    autoClosed = true;
  } else {
    return { svg: "", valid: false, autoClosed: false };
  }

  // Strip unsafe active content, external active tags, and executable URI schemes
  body = body
    .replace(/<script\b[\s\S]*?(?:<\/script>|\/>)/gi, "")
    .replace(/<foreignObject\b[\s\S]*?(?:<\/foreignObject>|\/>)/gi, "")
    .replace(/<(?:iframe|object|embed)\b[\s\S]*?(?:<\/(?:iframe|object|embed)>|\/>)/gi, "")
    .replace(/\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, "")
    .replace(/(?:xlink:)?href\s*=\s*("|\')\s*(?:javascript|data\s*:\s*text\/html|vbscript):[^"']*\1/gi, "");

  // Ensure standard XML namespace + viewBox so Chromium/Safari render <img> cleanly
  body = body.replace(/<svg\b([^>]*)>/i, (full, attrs) => {
    let nextAttrs = attrs || "";
    if (!/\bxmlns\s*=/i.test(nextAttrs)) {
      nextAttrs = ` xmlns="http://www.w3.org/2000/svg"${nextAttrs}`;
    }
    if (!/\bviewBox\s*=/i.test(nextAttrs)) {
      const wMatch = /\bwidth\s*=\s*["']?(\d+(?:\.\d+)?)/i.exec(nextAttrs);
      const hMatch = /\bheight\s*=\s*["']?(\d+(?:\.\d+)?)/i.exec(nextAttrs);
      const vw = wMatch ? wMatch[1] : "256";
      const vh = hMatch ? hMatch[1] : "256";
      nextAttrs += ` viewBox="0 0 ${vw} ${vh}"`;
    }
    return `<svg${nextAttrs}>`;
  });

  return { svg: body.trim(), valid: /<svg\b[\s\S]*<\/svg>$/i.test(body.trim()), autoClosed };
}

export function extractSvgTitle(svg) {
  const s = String(svg || "");
  const aria = /\baria-label\s*=\s*["']([^"']{2,64})["']/i.exec(s);
  if (aria && aria[1]) {
    return aria[1].replace(/^Symon\s*27B\s*Symoji\s*[—:-]*\s*/i, "").trim();
  }
  const title = /<title>([^<]{2,64})<\/title>/i.exec(s);
  if (title && title[1]) return title[1].trim();
  return "";
}

export function downloadSvgFile(svg, filename = "symon-sigil.svg") {
  const { svg: clean } = sanitizeSvgMarkup(svg, { autoClose: true });
  const payload = clean || String(svg || "");
  const blob = new Blob([payload], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 500);
}

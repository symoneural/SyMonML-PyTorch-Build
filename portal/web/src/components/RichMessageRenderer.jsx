import React, { useLayoutEffect, useRef } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";
import { StickerAttachmentCard, ThinkingTrace } from "./ChatMessageCards.jsx";
import { IconExternalLink } from "./Icons.jsx";
import RichCodeBlock from "./RichCodeBlock.jsx";

export { StickerAttachmentCard, ThinkingTrace };

/* --------------------------------------------------------------------------
 * Pure-React KaTeX helper (local CSS + .woff2 bundled via Vite; zero CDN)
 * -------------------------------------------------------------------------- */
function renderLatexHtml(expr, displayMode = false) {
  try {
    return katex.renderToString(expr.trim(), {
      displayMode,
      throwOnError: false,
      strict: "ignore",
      trust: false,
      output: "htmlAndMathml",
    });
  } catch {
    return null;
  }
}

function isLikelyMathDollar(inner) {
  const s = String(inner || "").trim();
  if (!s) return false;
  // Guard currency like $9, $9/$24, $500, $9.99–$19.99
  if (/^\d[\d,.\s/–-]*$/.test(s)) return false;
  // Currency followed by ordinary words without math symbols/TeX macros
  if (/^\d[\d,.]*\s+[A-Za-z]{2,}/.test(s) && !/[\\^_{}=<>+*/]/.test(s)) return false;
  return true;
}

const MIN_MATH_SCALE = 0.62;

/**
 * Display math that shrinks to fit narrow screens (down to 62% so it stays readable). Anything still too
 * wide keeps horizontal scrolling and gets the `is-overflowing` class, which draws an edge shadow: iOS
 * Safari hides scrollbars, so without a cue a scrollable formula just looks cut off.
 */
function FitDisplayMath({ html }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return undefined;
    const fit = () => {
      const inner = box.querySelector(".katex-display") || box.firstElementChild;
      if (!inner) return;
      inner.style.fontSize = "";
      for (let pass = 0; pass < 2; pass += 1) {
        const avail = inner.clientWidth;
        const natural = inner.scrollWidth;
        if (!avail || natural <= avail + 1) break;
        const current = parseFloat(inner.style.fontSize) || 1;
        inner.style.fontSize = `${Math.max(MIN_MATH_SCALE, current * (avail / natural))}em`;
      }
      box.classList.toggle("is-overflowing", box.scrollWidth > box.clientWidth + 1);
    };
    fit();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(fit) : null;
    ro?.observe(box);
    document.fonts?.ready?.then(fit).catch(() => {});
    return () => ro?.disconnect();
  }, [html]);
  return <div ref={ref} className="md-math-block" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function MathSpan({ tex, display = false }) {
  const html = renderLatexHtml(tex, display);
  if (!html) {
    return display ? (
      <pre className="md-math-fallback">{tex}</pre>
    ) : (
      <code className="inline">{tex}</code>
    );
  }
  if (display) {
    return <FitDisplayMath html={html} />;
  }
  return (
    <span
      className="md-math-inline"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

/* --------------------------------------------------------------------------
 * Inline Markdown & Math Parser (safe React nodes, code/math precedence)
 * -------------------------------------------------------------------------- */
const INLINE_TOKEN_PATTERN =
  "(`[^`\\n]+`|\\\\\\[[\\s\\S]+?\\\\\\]|\\\\\\([\\s\\S]+?\\\\\\)|\\$\\$[\\s\\S]+?\\$\\$|\\$(?!\\s)(?:\\\\.|[^$\\n])+?(?<!\\s)\\$|\\[\\[(?:\\d+|[^\\]]+)\\]\\]\\(https?:\\/\\/[^)\\s]+\\)|\\[[^\\]]+\\]\\(https?:\\/\\/[^)\\s]+\\)|\\*\\*[^*\\n]+\\*\\*|__[^_\\n]+__|~~[^~\\n]+~~|\\*[^*\\n]+\\*|(?:^|[^\\w])_([^_\\n]+)_(?=[^\\w]|$))";

function renderInlineTokens(text, keyPrefix = "in", depth = 0) {
  const src = String(text || "");
  if (!src) return null;
  if (depth > 4) return src;

  // Handle escaped \$ cleanly via temporary private-use placeholder
  const safeSrc = src.replace(/\\\$/g, "\uE001");
  const out = [];
  let lastIndex = 0;
  let match;
  const re = new RegExp(INLINE_TOKEN_PATTERN, "g");

  while ((match = re.exec(safeSrc)) !== null) {
    if (match[0].length === 0) {
      re.lastIndex += 1;
      continue;
    }
    const tokStart = match.index;
    const tok = match[0];

    // Special handling when `_italic_` regex matched a leading boundary char
    if (match[2] !== undefined && !tok.startsWith("_")) {
      const prefixChar = tok[0];
      if (tokStart > lastIndex) {
        out.push(safeSrc.slice(lastIndex, tokStart).replace(/\uE001/g, "$"));
      }
      out.push(prefixChar);
      out.push(
        <em key={`${keyPrefix}-em-${out.length}`}>
          {renderInlineTokens(match[2].replace(/\uE001/g, "$"), `${keyPrefix}-${out.length}`, depth + 1)}
        </em>
      );
      lastIndex = re.lastIndex;
      continue;
    }

    if (tokStart > lastIndex) {
      out.push(safeSrc.slice(lastIndex, tokStart).replace(/\uE001/g, "$"));
    }

    const restored = tok.replace(/\uE001/g, "$");

    if (restored.startsWith("`") && restored.endsWith("`") && restored.length > 2) {
      out.push(
        <code key={`${keyPrefix}-c-${out.length}`} className="inline">
          {restored.slice(1, -1)}
        </code>
      );
    } else if (
      (restored.startsWith("\\(") && restored.endsWith("\\)")) ||
      (restored.startsWith("\\[") && restored.endsWith("\\]"))
    ) {
      const display = restored.startsWith("\\[");
      out.push(
        <MathSpan
          key={`${keyPrefix}-m-${out.length}`}
          tex={restored.slice(2, -2)}
          display={display}
        />
      );
    } else if (restored.startsWith("$$") && restored.endsWith("$$") && restored.length > 4) {
      out.push(
        <MathSpan
          key={`${keyPrefix}-dm-${out.length}`}
          tex={restored.slice(2, -2)}
          display
        />
      );
    } else if (restored.startsWith("$") && restored.endsWith("$") && restored.length > 2) {
      const inner = restored.slice(1, -1);
      if (isLikelyMathDollar(inner)) {
        out.push(<MathSpan key={`${keyPrefix}-im-${out.length}`} tex={inner} />);
      } else {
        out.push(restored);
      }
    } else if (restored.startsWith("**") && restored.endsWith("**") && restored.length > 4) {
      out.push(
        <strong key={`${keyPrefix}-b-${out.length}`} className="md-strong">
          {renderInlineTokens(restored.slice(2, -2), `${keyPrefix}-b-${out.length}`, depth + 1)}
        </strong>
      );
    } else if (restored.startsWith("__") && restored.endsWith("__") && restored.length > 4) {
      out.push(
        <strong key={`${keyPrefix}-ub-${out.length}`} className="md-strong">
          {renderInlineTokens(restored.slice(2, -2), `${keyPrefix}-ub-${out.length}`, depth + 1)}
        </strong>
      );
    } else if (restored.startsWith("~~") && restored.endsWith("~~") && restored.length > 4) {
      out.push(
        <del key={`${keyPrefix}-del-${out.length}`} className="md-del">
          {renderInlineTokens(restored.slice(2, -2), `${keyPrefix}-del-${out.length}`, depth + 1)}
        </del>
      );
    } else if (restored.startsWith("*") && restored.endsWith("*") && restored.length > 2) {
      out.push(
        <em key={`${keyPrefix}-i-${out.length}`}>
          {renderInlineTokens(restored.slice(1, -1), `${keyPrefix}-i-${out.length}`, depth + 1)}
        </em>
      );
    } else if (restored.startsWith("_") && restored.endsWith("_") && restored.length > 2) {
      out.push(
        <em key={`${keyPrefix}-ui-${out.length}`}>
          {renderInlineTokens(restored.slice(1, -1), `${keyPrefix}-ui-${out.length}`, depth + 1)}
        </em>
      );
    } else {
      const doubleCit = /^\[\[([^\]]+)\]\]\((https?:\/\/[^)\s]+)\)$/.exec(restored);
      const linkMatch = doubleCit || /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(restored);
      if (linkMatch) {
        const label = linkMatch[1].trim();
        const url = linkMatch[2];
        const isCitation = Boolean(doubleCit) || /^\d{1,3}$/.test(label);
        out.push(
          <a
            key={`${keyPrefix}-a-${out.length}`}
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className={isCitation ? "md-citation-pill" : "md-link"}
            title={url}
          >
            <span>{label}</span>
            {!isCitation && <IconExternalLink className="md-link-ext" width={11} height={11} />}
          </a>
        );
      } else {
        out.push(restored);
      }
    }

    lastIndex = re.lastIndex;
  }

  if (lastIndex < safeSrc.length) {
    out.push(safeSrc.slice(lastIndex).replace(/\uE001/g, "$"));
  }

  return out;
}

/* --------------------------------------------------------------------------
 * GFM Table Parser
 * -------------------------------------------------------------------------- */
const TABLE_SEP_RE = /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$/;

function splitTableRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i += 1) {
    if (s[i] === "\\" && s[i + 1] === "|") {
      cur += "|";
      i += 1;
    } else if (s[i] === "|") {
      cells.push(cur.trim());
      cur = "";
    } else {
      cur += s[i];
    }
  }
  cells.push(cur.trim());
  return cells;
}

function parseTableAlignments(sepLine) {
  return splitTableRow(sepLine).map((cell) => {
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    if (left && right) return "center";
    if (right) return "right";
    return "left";
  });
}

/* --------------------------------------------------------------------------
 * Block Prose Segment Renderer (Tables, Math Blocks, Quotes, Nested Lists)
 * -------------------------------------------------------------------------- */
function renderProseSegment(segment, keyPrefix) {
  const lines = String(segment || "").split("\n");
  const blocks = [];
  let para = [];
  let quoteLines = [];
  let listItems = [];
  let listOrdered = false;

  const flushPara = () => {
    if (!para.length) return;
    blocks.push(
      <p key={`${keyPrefix}-p-${blocks.length}`}>
        {renderInlineTokens(para.join("\n"), `${keyPrefix}-pi-${blocks.length}`)}
      </p>
    );
    para = [];
  };

  const flushQuote = () => {
    if (!quoteLines.length) return;
    blocks.push(
      <blockquote key={`${keyPrefix}-q-${blocks.length}`} className="md-quote">
        {renderProseSegment(quoteLines.join("\n"), `${keyPrefix}-qi-${blocks.length}`)}
      </blockquote>
    );
    quoteLines = [];
  };

  const flushList = () => {
    if (!listItems.length) return;
    const Tag = listOrdered ? "ol" : "ul";
    blocks.push(
      <Tag key={`${keyPrefix}-l-${blocks.length}`} className={`md-list ${listOrdered ? "ordered" : "bullet"}`}>
        {listItems.map((it, idx) => {
          const taskMatch = /^\[([xX ])\]\s+([\s\S]+)$/.exec(it.text);
          return (
            <li
              key={idx}
              className={taskMatch ? "md-task-item" : undefined}
              style={it.indent > 0 ? { marginLeft: Math.min(3, it.indent) * 16 } : undefined}
            >
              {taskMatch ? (
                <>
                  <span
                    className={`md-task-box ${taskMatch[1].toLowerCase() === "x" ? "checked" : ""}`}
                    aria-hidden="true"
                  >
                    {taskMatch[1].toLowerCase() === "x" ? "✓" : ""}
                  </span>
                  <span>{renderInlineTokens(taskMatch[2], `${keyPrefix}-li-${idx}`)}</span>
                </>
              ) : (
                renderInlineTokens(it.text, `${keyPrefix}-li-${idx}`)
              )}
            </li>
          );
        })}
      </Tag>
    );
    listItems = [];
  };

  for (let i = 0; i < lines.length; i += 1) {
    const rawLine = lines[i].trimEnd();
    const trimmed = rawLine.trim();

    if (!trimmed) {
      flushPara();
      flushQuote();
      flushList();
      continue;
    }

    // Block math delimiters: $$ ... $$ or \[ ... \]
    if (trimmed.startsWith("$$") || trimmed.startsWith("\\[")) {
      flushPara();
      flushQuote();
      flushList();
      const closeDelim = trimmed.startsWith("$$") ? "$$" : "\\]";
      const openLen = 2;
      const singleLineRest = trimmed.slice(openLen);
      const closeInSame = singleLineRest.indexOf(closeDelim);
      if (closeInSame !== -1) {
        const inner = singleLineRest.slice(0, closeInSame);
        blocks.push(<MathSpan key={`${keyPrefix}-dm-${blocks.length}`} tex={inner} display />);
        const trailing = singleLineRest.slice(closeInSame + closeDelim.length).trim();
        if (trailing) para.push(trailing);
        continue;
      }
      // Consume multiline display block
      const mathBuf = [singleLineRest];
      let foundClose = false;
      while (i + 1 < lines.length) {
        i += 1;
        const nextLine = lines[i];
        const closePos = nextLine.indexOf(closeDelim);
        if (closePos !== -1) {
          mathBuf.push(nextLine.slice(0, closePos));
          foundClose = true;
          break;
        }
        mathBuf.push(nextLine);
      }
      if (foundClose) {
        blocks.push(
          <MathSpan key={`${keyPrefix}-dmb-${blocks.length}`} tex={mathBuf.join("\n")} display />
        );
      } else {
        // Streaming incomplete math block: clean code-style display without raw flash
        blocks.push(
          <pre key={`${keyPrefix}-dmp-${blocks.length}`} className="md-math-fallback">
            {mathBuf.join("\n")}
          </pre>
        );
      }
      continue;
    }

    // GFM Table check: current line has pipes AND next line matches TABLE_SEP_RE
    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      TABLE_SEP_RE.test(lines[i + 1].trim())
    ) {
      flushPara();
      flushQuote();
      flushList();
      const headers = splitTableRow(trimmed);
      const aligns = parseTableAlignments(lines[i + 1].trim());
      i += 1; // consume separator
      const rows = [];
      while (i + 1 < lines.length) {
        const nextTrim = lines[i + 1].trim();
        if (!nextTrim || !nextTrim.includes("|")) break;
        i += 1;
        rows.push(splitTableRow(nextTrim));
      }
      blocks.push(
        <div key={`${keyPrefix}-tbl-${blocks.length}`} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>
                {headers.map((h, ci) => (
                  <th key={ci} style={{ textAlign: aligns[ci] || "left" }}>
                    {renderInlineTokens(h, `${keyPrefix}-th-${ci}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci} style={{ textAlign: aligns[ci] || "left" }}>
                      {renderInlineTokens(row[ci] ?? "", `${keyPrefix}-td-${ri}-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Horizontal rule
    if (/^([-*_])(?:\s*\1){2,}$/.test(trimmed)) {
      flushPara();
      flushQuote();
      flushList();
      blocks.push(<hr key={`${keyPrefix}-hr-${blocks.length}`} className="md-hr" />);
      continue;
    }

    // Headings (# through ###### -> styled h1..h4)
    const hMatch = /^(#{1,6})\s+(.+)$/.exec(trimmed);
    if (hMatch) {
      flushPara();
      flushQuote();
      flushList();
      const lvl = Math.min(4, hMatch[1].length);
      const Tag = `h${lvl}`;
      blocks.push(
        <Tag key={`${keyPrefix}-h-${blocks.length}`} className={`md-h${lvl}`}>
          {renderInlineTokens(hMatch[2], `${keyPrefix}-hi-${blocks.length}`)}
        </Tag>
      );
      continue;
    }

    // Blockquotes (grouped multiline cleanly)
    if (trimmed === ">" || trimmed.startsWith("> ")) {
      flushPara();
      flushList();
      quoteLines.push(trimmed === ">" ? "" : trimmed.slice(2));
      continue;
    } else if (quoteLines.length) {
      flushQuote();
    }

    // Lists (-, *, +, or 1.) with indentation awareness
    const ulMatch = /^(\s*)[-*+]\s+(.+)$/.exec(rawLine);
    if (ulMatch) {
      flushPara();
      if (listItems.length && listOrdered) flushList();
      listOrdered = false;
      listItems.push({
        indent: Math.floor(ulMatch[1].length / 2),
        text: ulMatch[2],
      });
      continue;
    }
    const olMatch = /^(\s*)\d+\.\s+(.+)$/.exec(rawLine);
    if (olMatch) {
      flushPara();
      if (listItems.length && !listOrdered) flushList();
      listOrdered = true;
      listItems.push({
        indent: Math.floor(olMatch[1].length / 2),
        text: olMatch[2],
      });
      continue;
    }

    if (listItems.length) flushList();
    para.push(trimmed);
  }

  flushPara();
  flushQuote();
  flushList();
  return blocks;
}

export default function RichMarkdown({ content, onOpenArtifact, streaming = false, allowHtmlPreview = true }) {
  const raw = String(content || "");
  if (!raw) return null;

  // Extract fenced blocks, bare <svg>...</svg> sigils, AND trailing partial fenced/SVG blocks
  const parts = [];
  const fenceRe = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```|(<svg\b[\s\S]*?<\/svg>)/gi;
  let lastIdx = 0;
  let match;
  while ((match = fenceRe.exec(raw)) !== null) {
    if (match.index > lastIdx) {
      parts.push({ type: "prose", text: raw.slice(lastIdx, match.index) });
    }
    if (match[3]) {
      parts.push({ type: "code", lang: "svg", code: match[3].trim() });
    } else {
      parts.push({ type: "code", lang: match[1] || "text", code: match[2].replace(/\n$/, "") });
    }
    lastIdx = fenceRe.lastIndex;
  }

  if (lastIdx < raw.length) {
    const tail = raw.slice(lastIdx);
    const openFence = /(?:^|\n)```([a-zA-Z0-9_+-]*)\n([\s\S]*)$/.exec(tail);
    const openSvg = !openFence ? /<svg\b[\s\S]*$/i.exec(tail) : null;
    if (openFence) {
      const before = tail.slice(0, openFence.index).trimEnd();
      if (before) parts.push({ type: "prose", text: before });
      parts.push({
        type: "code",
        lang: openFence[1] || "text",
        code: openFence[2],
        streamingBlock: true,
      });
    } else if (openSvg) {
      const before = tail.slice(0, openSvg.index).trimEnd();
      if (before) parts.push({ type: "prose", text: before });
      parts.push({
        type: "code",
        lang: "svg",
        code: openSvg[0],
        streamingBlock: true,
      });
    } else {
      parts.push({ type: "prose", text: tail });
    }
  }

  return (
    <>
      {parts.map((part, idx) =>
        part.type === "code" ? (
          <RichCodeBlock
            key={`cb-${idx}`}
            lang={part.lang}
            code={part.code}
            onOpenArtifact={onOpenArtifact}
            allowHtmlPreview={allowHtmlPreview}
            streamingBlock={Boolean(part.streamingBlock)}
            messageStreaming={Boolean(streaming)}
          />
        ) : (
          <React.Fragment key={`pr-${idx}`}>{renderProseSegment(part.text, `seg-${idx}`)}</React.Fragment>
        )
      )}
    </>
  );
}

import React, { useEffect, useState } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";
import { SvgPreviewImage, downloadSvgAsPng } from "./ArtifactDrawer.jsx";
import { IconCheckSimple, IconCode, IconCopy, IconDownload, IconExternalLink, IconEye } from "./Icons.jsx";
import { downloadSvgFile, extractSvgTitle, sanitizeSvgMarkup } from "../utils/svgSigil.js";

export function StickerAttachmentCard({ sticker, onOpenArtifact }) {
  if (!sticker || !sticker.url) return null;
  const isImage = sticker.kind === "image";
  const defaultTitle = isImage ? "Generated Image" : "Symon Sticker";
  return (
    <div className={`sigil-card ${isImage ? "generated-image-card" : "sticker-card"}`}>
      <div className="code-card-head">
        <div className="sigil-card-head-left">
          <span className="sigil-card-title">{sticker.alt || defaultTitle}</span>
          <span className="asst-mode-tag">{sticker.matte || "PNG"}</span>
        </div>
        <div className="code-card-actions">
          <a
            className="code-card-btn icon-only accent"
            href={sticker.url}
            download={isImage ? "symon-image.png" : "symon-sticker.png"}
            title="Download PNG"
            aria-label="Download PNG"
          >
            <IconDownload />
          </a>
          {onOpenArtifact && (
            <button
              type="button"
              className="code-card-btn icon-only"
              title="Open in Canvas"
              aria-label="Open in Canvas"
              onClick={() =>
                onOpenArtifact({
                  lang: "png",
                  code: sticker.url,
                  title: sticker.alt || defaultTitle,
                })
              }
            >
              <IconEye />
            </button>
          )}
        </div>
      </div>
      <div className={isImage ? "generated-image-frame" : "sigil-inline-frame"}>
        <img src={sticker.url} alt={sticker.alt || defaultTitle} />
      </div>
    </div>
  );
}

export function ThinkingTrace({
  reasoning,
  streaming = false,
  hasAnswer = false,
  effort = "moderate",
  startedAtMs = null,
}) {
  const [expanded, setExpanded] = useState(streaming && !hasAnswer);
  const [elapsedSec, setElapsedSec] = useState("0.0");

  useEffect(() => {
    if (!streaming || hasAnswer) return undefined;
    setExpanded(true);
    const t0 = startedAtMs || Date.now();
    const id = setInterval(() => {
      setElapsedSec(((Date.now() - t0) / 1000).toFixed(1));
    }, 100);
    return () => clearInterval(id);
  }, [streaming, hasAnswer, startedAtMs]);

  useEffect(() => {
    if (hasAnswer && streaming === false) {
      setExpanded(false);
    }
  }, [hasAnswer, streaming]);

  const trimmed = String(reasoning || "").trim();
  if (!trimmed && !(streaming && !hasAnswer)) return null;

  const wordCount = trimmed ? trimmed.split(/\s+/).length : 0;
  const active = streaming && !hasAnswer;
  const effortLabel = effort ? String(effort).toLowerCase() : "";

  return (
    <div className={`thinking-card ${active ? "active" : ""}`}>
      <button
        type="button"
        className="thinking-toggle"
        aria-expanded={String(expanded)}
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="thinking-toggle-left">
          {active ? (
            <span className="thinking-pulse" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
          ) : (
            <span className={`thinking-chevron ${expanded ? "open" : ""}`} aria-hidden="true">
              ›
            </span>
          )}
          <span className="thinking-label">
            {active
              ? (effortLabel ? `Thinking (${effortLabel})` : "Thinking…")
              : "Thought process"}
          </span>
          <span className="thinking-meta-pill">
            {active
              ? `${elapsedSec}s`
              : `${effortLabel ? `${effortLabel} · ` : ""}${wordCount ? `${wordCount}w` : ""}`.replace(/ · $/, "")}
          </span>
        </span>
        <span className="thinking-toggle-hint">
          {expanded ? "Hide" : "Show"}
        </span>
      </button>
      {expanded && trimmed && <div className="thinking-body">{trimmed}</div>}
    </div>
  );
}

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
    return (
      <div
        className="md-math-block"
        dangerouslySetInnerHTML={{ __html: html }}
      />
    );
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
            {!isCitation && <IconExternalLink className="md-link-icon" width={11} height={11} />}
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
 * Pure-React Syntax Highlighter Tokenizer (zero unsafe HTML / instant stream)
 * -------------------------------------------------------------------------- */
const KEYWORDS = new Set([
  "as", "async", "await", "break", "case", "catch", "class", "const", "continue",
  "crate", "def", "default", "del", "delete", "do", "elif", "else", "enum", "except",
  "export", "extends", "finally", "fn", "for", "from", "func", "function", "global",
  "guard", "if", "impl", "import", "in", "interface", "is", "lambda", "let", "loop",
  "match", "mod", "mut", "namespace", "new", "nonlocal", "not", "or", "and", "package",
  "pass", "private", "pub", "public", "raise", "ref", "return", "select", "self", "static",
  "struct", "super", "switch", "this", "throw", "trait", "try", "type", "typeof", "use",
  "using", "var", "void", "where", "while", "with", "yield", "echo", "fi", "then", "done",
  "SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "ON", "GROUP", "ORDER",
  "BY", "LIMIT", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE", "CREATE", "TABLE",
  "PRIMARY", "KEY", "NOT", "NULL", "AND", "OR", "AS", "DISTINCT", "COUNT",
]);

const BUILTINS = new Set([
  "True", "False", "None", "true", "false", "null", "undefined", "NaN", "Infinity",
  "String", "Vec", "Option", "Result", "Ok", "Err", "Some", "Promise", "Array",
  "Object", "Map", "Set", "Error", "React", "JSON", "Math", "Number", "Boolean",
  "dict", "list", "tuple", "set", "str", "int", "float", "bool", "i32", "i64", "u32",
  "u64", "usize", "f64", "char", "uint8_t", "uint32_t", "uint64_t", "size_t",
]);

const CODE_TOKEN_RE =
  /(\/\*[\s\S]*?\*\/|\/\/[^\n]*|<!--[\s\S]*?-->|#[^\n]*|--\s[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"(?=\s*:)|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|#[a-zA-Z_\[][^\n]*|@[a-zA-Z_][a-zA-Z0-9_]*|\b0[xXbBoO][0-9a-fA-F_]+\b|\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b|\b[a-zA-Z_][a-zA-Z0-9_]*(?=\s*\()|\b[A-Z][a-zA-Z0-9_]*\b|\b[a-zA-Z_][a-zA-Z0-9_]*\b)/g;

function highlightCodeLines(code, lang) {
  const src = String(code || "");
  if (!src) return null;
  const cleanLang = String(lang || "").toLowerCase();
  const isHashLang = /^(py|python|sh|bash|zsh|yaml|yml|toml|dockerfile|conf|ruby|rb|r|perl)$/.test(cleanLang) || cleanLang === "";
  const isSql = cleanLang === "sql" || cleanLang === "sqlite";

  const nodes = [];
  let lastIdx = 0;
  let match;
  const codeRe = new RegExp(CODE_TOKEN_RE.source, "g");

  while ((match = codeRe.exec(src)) !== null) {
    if (match[0].length === 0) {
      codeRe.lastIndex += 1;
      continue;
    }
    if (match.index > lastIdx) {
      nodes.push(src.slice(lastIdx, match.index));
    }
    const tok = match[0];
    const nextSlice = src.slice(codeRe.lastIndex);
    let cls = "";

    if (
      tok.startsWith("/*") ||
      tok.startsWith("//") ||
      tok.startsWith("<!--") ||
      (tok.startsWith("--") && isSql) ||
      (tok.startsWith("#") && !tok.startsWith("#[") && (isHashLang || tok.startsWith("# ")))
    ) {
      cls = "tok-cm";
    } else if (tok.startsWith("#[") || tok.startsWith("#include") || tok.startsWith("#define") || tok.startsWith("@")) {
      cls = "tok-dec";
    } else if (tok.startsWith('"') && /^\s*:/.test(nextSlice)) {
      cls = "tok-key";
    } else if (
      tok.startsWith('"') ||
      tok.startsWith("'") ||
      tok.startsWith("`")
    ) {
      cls = "tok-str";
    } else if (/^\d|^0[xXbBoO]/.test(tok)) {
      cls = "tok-num";
    } else if (KEYWORDS.has(tok) || (isSql && KEYWORDS.has(tok.toUpperCase()))) {
      cls = "tok-kw";
    } else if (BUILTINS.has(tok) || /^[A-Z][a-zA-Z0-9_]+$/.test(tok)) {
      cls = "tok-type";
    } else if (/^\s*\(/.test(nextSlice)) {
      cls = "tok-fn";
    }

    if (cls) {
      nodes.push(
        <span key={`t-${match.index}`} className={cls}>
          {tok}
        </span>
      );
    } else {
      nodes.push(tok);
    }
    lastIdx = codeRe.lastIndex;
  }

  if (lastIdx < src.length) {
    nodes.push(src.slice(lastIdx));
  }
  return nodes;
}

function RichCodeBlock({ lang, code, onOpenArtifact, streamingBlock = false, messageStreaming = false }) {
  const [copied, setCopied] = useState(false);
  const [pngSaved, setPngSaved] = useState(false);
  const [showSource, setShowSource] = useState(false);
  const cleanLang = String(lang || "text").trim().toLowerCase() || "text";
  const trimmedCode = String(code || "").trim();
  const isSvg =
    cleanLang === "svg" ||
    cleanLang === "sigil" ||
    trimmedCode.toLowerCase().startsWith("<svg") ||
    (cleanLang === "xml" && trimmedCode.toLowerCase().includes("<svg"));
  const activelyStreaming = Boolean(messageStreaming && streamingBlock);
  const svgInfo = isSvg && !activelyStreaming ? sanitizeSvgMarkup(trimmedCode, { autoClose: true }) : { svg: "", valid: false, autoClosed: false };
  const isHtml = !isSvg && (cleanLang === "html" || /<!doctype html|<html/i.test(code));
  const previewable = !activelyStreaming && ((isSvg && svgInfo.valid) || isHtml || code.length > 180);

  if (isSvg) {
    const sigilTitle = extractSvgTitle(svgInfo.svg || trimmedCode) || "Symon Sigil";
    const copyPayload = svgInfo.valid ? svgInfo.svg : trimmedCode;
    return (
      <div className={`sigil-card ${activelyStreaming ? "is-streaming" : ""}`} data-sigil-state={activelyStreaming ? "streaming" : "ready"}>
        <div className="code-card-head">
          <div className="sigil-card-head-left">
            <span className="sigil-card-title">{activelyStreaming ? "Crafting Sigil…" : sigilTitle}</span>
            {activelyStreaming ? (
              <span className="asst-mode-tag">Live SVG</span>
            ) : svgInfo.autoClosed ? (
              <span className="asst-mode-tag" title="Auto-closed incomplete trailing SVG">Auto-closed</span>
            ) : (
              <span className="asst-mode-tag">Symoji</span>
            )}
          </div>
          <div className="code-card-actions">
            {!activelyStreaming && svgInfo.valid && (
              <>
                <button
                  type="button"
                  className="code-card-btn icon-only accent"
                  title="Download Sticker PNG"
                  aria-label="Download Sticker PNG"
                  onClick={() => {
                    if (downloadSvgAsPng(svgInfo.svg, "symon-sticker.png")) {
                      setPngSaved(true);
                      setTimeout(() => setPngSaved(false), 1400);
                    }
                  }}
                >
                  {pngSaved ? <IconCheckSimple /> : <IconDownload />}
                </button>
                <button
                  type="button"
                  className="code-card-btn"
                  title="Download SVG vector"
                  aria-label="Download SVG vector"
                  onClick={() => downloadSvgFile(svgInfo.svg, "symon-sigil.svg")}
                >
                  SVG
                </button>
              </>
            )}
            {previewable && onOpenArtifact && (
              <button
                type="button"
                className="code-card-btn icon-only"
                title="Open in Canvas"
                aria-label="Open in Canvas"
                onClick={() =>
                  onOpenArtifact({
                    lang: "svg",
                    code: svgInfo.svg,
                    title: sigilTitle,
                  })
                }
              >
                <IconEye />
              </button>
            )}
            {!activelyStreaming && (
              <button
                type="button"
                className="code-card-btn icon-only"
                title={copied ? "Copied SVG" : "Copy SVG"}
                aria-label={copied ? "Copied SVG" : "Copy SVG"}
                onClick={() => {
                  navigator.clipboard?.writeText(copyPayload);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1400);
                }}
              >
                {copied ? <IconCheckSimple /> : <IconCopy />}
              </button>
            )}
            <button
              type="button"
              className="code-card-btn icon-only"
              title={showSource ? "Hide source" : "View source"}
              aria-label={showSource ? "Hide SVG source" : "View SVG source"}
              aria-expanded={String(showSource)}
              onClick={() => setShowSource((v) => !v)}
            >
              <IconCode />
            </button>
          </div>
        </div>
        <div className="sigil-inline-frame">
          {activelyStreaming ? (
            <div className="sigil-draft-placeholder" role="status">
              <div className="sigil-draft-badge">
                <span className="thinking-pulse" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
              </div>
              <span>Rendering Symoji artwork…</span>
            </div>
          ) : svgInfo.valid ? (
            <SvgPreviewImage
              svg={svgInfo.svg}
              alt={sigilTitle}
              onClick={
                onOpenArtifact
                  ? () => onOpenArtifact({ lang: "svg", code: svgInfo.svg, title: sigilTitle })
                  : undefined
              }
            />
          ) : (
            <div className="sigil-draft-placeholder" role="status">
              <span>SVG markup incomplete — open Code to inspect or regenerate.</span>
            </div>
          )}
        </div>
        {showSource && (
          <pre className="code-pre">
            <code>{highlightCodeLines(trimmedCode, "svg")}</code>
          </pre>
        )}
      </div>
    );
  }

  return (
    <div className={`code-card ${previewable ? "is-artifact" : ""}`}>
      <div className="code-card-head">
        <span>{cleanLang}</span>
        <div className="code-card-actions">
          {previewable && onOpenArtifact && (
            <button
              type="button"
              className="code-card-btn icon-only accent"
              title={isHtml ? "Live Preview" : "Open Artifact"}
              aria-label={isHtml ? "Live Preview" : "Open Artifact"}
              onClick={() =>
                onOpenArtifact({
                  lang: cleanLang,
                  code,
                  title: isHtml ? "Live HTML Preview" : `${cleanLang.toUpperCase()} Artifact`,
                })
              }
            >
              <IconEye />
            </button>
          )}
          <button
            type="button"
            className="code-card-btn icon-only"
            title={copied ? "Copied code" : "Copy code"}
            aria-label={copied ? "Copied code" : "Copy code"}
            onClick={() => {
              navigator.clipboard?.writeText(code);
              setCopied(true);
              setTimeout(() => setCopied(false), 1400);
            }}
          >
            {copied ? <IconCheckSimple /> : <IconCopy />}
          </button>
        </div>
      </div>
      <pre className="code-pre">
        <code>{highlightCodeLines(code, cleanLang)}</code>
      </pre>
    </div>
  );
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

export default function RichMarkdown({ content, onOpenArtifact, streaming = false }) {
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

import React, { useState } from "react";
import { SvgPreviewImage, downloadSvgAsPng } from "./ArtifactDrawer.jsx";
import { IconCheckSimple, IconCode, IconCopy, IconDownload, IconEye } from "./Icons.jsx";
import { downloadSvgFile, extractSvgTitle, sanitizeSvgMarkup } from "../utils/svgSigil.js";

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
    } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith("`")) {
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

export default function RichCodeBlock({
  lang,
  code,
  onOpenArtifact,
  streamingBlock = false,
  messageStreaming = false,
  allowHtmlPreview = true,
}) {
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
          {previewable && onOpenArtifact && (allowHtmlPreview || !isHtml) && (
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

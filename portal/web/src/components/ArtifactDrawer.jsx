import React, { useEffect, useMemo, useState } from "react";
import { IconClose } from "./Icons.jsx";

function createSafeSvgUrl(svgText) {
  const raw = String(svgText || "").trim();
  if (!raw.toLowerCase().includes("<svg")) return "";
  // Strip any script tags or inline on* handlers before building Blob image URL
  const cleaned = raw
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(['"]).*?\1/gi, "");
  try {
    const blob = new Blob([cleaned], { type: "image/svg+xml;charset=utf-8" });
    return URL.createObjectURL(blob);
  } catch {
    return "";
  }
}

export function downloadSvgAsPng(svgText, fileName = "symon-sticker.png", size = 512) {
  const url = createSafeSvgUrl(svgText);
  if (!url) return;
  const img = new Image();
  img.onload = () => {
    try {
      const canvas = document.createElement("canvas");
      canvas.width = size;
      canvas.height = size;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.clearRect(0, 0, size, size);
        ctx.drawImage(img, 0, 0, size, size);
        canvas.toBlob((pngBlob) => {
          if (!pngBlob) return;
          const pngUrl = URL.createObjectURL(pngBlob);
          const a = document.createElement("a");
          a.href = pngUrl;
          a.download = fileName;
          a.click();
          setTimeout(() => URL.revokeObjectURL(pngUrl), 500);
        }, "image/png");
      }
    } finally {
      URL.revokeObjectURL(url);
    }
  };
  img.onerror = () => URL.revokeObjectURL(url);
  img.src = url;
}

export function SvgPreviewImage({ svg, alt = "Generated SVG Sigil" }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const nextUrl = createSafeSvgUrl(svg);
    setUrl(nextUrl);
    return () => {
      if (nextUrl) URL.revokeObjectURL(nextUrl);
    };
  }, [svg]);

  if (!url) return null;
  return <img src={url} alt={alt} />;
}

export default function ArtifactDrawer({ artifact, onClose }) {
  const [viewTab, setViewTab] = useState("preview");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (artifact) setViewTab("preview");
  }, [artifact]);

  const lang = String(artifact?.lang || "").toLowerCase();
  const content = String(artifact?.code || "");
  const isPng = lang === "png";
  const isSvg = useMemo(
    () => !isPng && (lang === "svg" || (content.trim().startsWith("<svg") && content.includes("</svg>"))),
    [isPng, lang, content]
  );
  const isHtml = useMemo(
    () => !isPng && !isSvg && (lang === "html" || /<!doctype html|<html/i.test(content)),
    [isPng, isSvg, lang, content]
  );
  const canPreview = isPng || isSvg || isHtml;

  if (!artifact) return null;

  function handleDownload() {
    if (isPng) {
      const a = document.createElement("a");
      a.href = content;
      a.download = "symon-sticker.png";
      a.click();
      return;
    }
    const ext = isSvg ? "svg" : isHtml ? "html" : lang || "txt";
    const mime = isSvg ? "image/svg+xml" : isHtml ? "text/html" : "text/plain";
    const blob = new Blob([content], { type: `${mime};charset=utf-8` });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = `symon-artifact.${ext}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 500);
  }

  return (
    <aside id="sc-artifact-pane" className="artifact-pane" aria-label="Live Artifact and Sigil Canvas">
      <div className="artifact-pane-head">
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 13.5, fontWeight: 700, color: "#fff" }}>
            {artifact.title || (isPng ? "Sticker / Symoji" : isSvg ? "Sigil Sticker" : isHtml ? "Live Preview" : "Artifact")}
          </div>
          <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
            {isPng ? "PNG · Transparent Sticker" : `${(lang || "text").toUpperCase()} · ${content.length.toLocaleString()} chars`}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {canPreview && !isPng && (
            <div className="effort-seg-group" role="tablist">
              <button
                type="button"
                className={`effort-pill-btn ${viewTab === "preview" ? "active" : ""}`}
                onClick={() => setViewTab("preview")}
              >
                Preview
              </button>
              <button
                type="button"
                className={`effort-pill-btn ${viewTab === "code" ? "active" : ""}`}
                onClick={() => setViewTab("code")}
              >
                Code
              </button>
            </div>
          )}
          {!isPng && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                navigator.clipboard?.writeText(content);
                setCopied(true);
                setTimeout(() => setCopied(false), 1200);
              }}
            >
              {copied ? "Copied" : "Copy"}
            </button>
          )}
          {isSvg && (
            <button type="button" className="btn btn-sm" onClick={() => downloadSvgAsPng(content, "symon-sticker.png")}>
              PNG Sticker
            </button>
          )}
          <button type="button" className="btn btn-sm" onClick={handleDownload}>
            Save
          </button>
          <button type="button" className="bar-icon-btn" aria-label="Close Artifact Pane" onClick={onClose}>
            <IconClose />
          </button>
        </div>
      </div>

      <div className="artifact-pane-body">
        {canPreview && viewTab === "preview" ? (
          isPng ? (
            <div
              className="sigil-inline-frame"
              style={{ minHeight: 320, borderRadius: 12, border: "1px solid var(--hairline)" }}
            >
              <img src={content} alt={artifact.title || "Symon Sticker PNG"} />
            </div>
          ) : isSvg ? (
            <div
              className="sigil-inline-frame"
              style={{ minHeight: 320, borderRadius: 12, border: "1px solid var(--hairline)" }}
            >
              <SvgPreviewImage svg={content} alt={artifact.title || "Symon SVG Sigil"} />
            </div>
          ) : (
            <iframe
              className="artifact-frame"
              title={artifact.title || "Symon Live HTML Preview"}
              sandbox="allow-scripts"
              srcDoc={content}
            />
          )
        ) : (
          <div className="code-card" style={{ margin: 0 }}>
            <pre>{content}</pre>
          </div>
        )}
      </div>
    </aside>
  );
}

import React, { useEffect, useMemo, useState } from "react";
import { IconCheckSimple, IconClose, IconCode, IconCopy, IconDownload, IconEye } from "./Icons.jsx";
import { sanitizeSvgMarkup } from "../utils/svgSigil.js";

function createSafeSvgUrl(svgText) {
  const { svg: cleaned, valid } = sanitizeSvgMarkup(svgText, { autoClose: true });
  if (!valid || !cleaned) return "";
  try {
    const blob = new Blob([cleaned], { type: "image/svg+xml;charset=utf-8" });
    return URL.createObjectURL(blob);
  } catch {
    return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(cleaned)}`;
  }
}

export function downloadSvgAsPng(svgText, fileName = "symon-sticker.png", size = 1024) {
  const { svg: cleaned, valid } = sanitizeSvgMarkup(svgText, { autoClose: true });
  const url = valid ? createSafeSvgUrl(cleaned) : "";
  if (!url) return false;
  const img = new Image();
  img.onload = () => {
    try {
      const natW = img.naturalWidth || size;
      const natH = img.naturalHeight || size;
      const scale = Math.min(size / Math.max(natW, 1), size / Math.max(natH, 1));
      const drawW = Math.max(1, Math.round(natW * scale));
      const drawH = Math.max(1, Math.round(natH * scale));
      const offsetX = Math.floor((size - drawW) / 2);
      const offsetY = Math.floor((size - drawH) / 2);

      const canvas = document.createElement("canvas");
      canvas.width = size;
      canvas.height = size;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.clearRect(0, 0, size, size);
        ctx.drawImage(img, offsetX, offsetY, drawW, drawH);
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
      if (url.startsWith("blob:")) URL.revokeObjectURL(url);
    }
  };
  img.onerror = () => {
    if (url.startsWith("blob:")) URL.revokeObjectURL(url);
  };
  img.src = url;
  return true;
}

export function SvgPreviewImage({ svg, alt = "Generated SVG Sigil", onClick = undefined }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const nextUrl = createSafeSvgUrl(svg);
    setUrl(nextUrl);
    return () => {
      if (nextUrl && nextUrl.startsWith("blob:")) URL.revokeObjectURL(nextUrl);
    };
  }, [svg]);

  if (!url) return null;
  return <img src={url} alt={alt} onClick={onClick} />;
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
        <div className="artifact-pane-top">
          <div className="artifact-pane-title-col">
            <div className="artifact-pane-title">
              {artifact.title || (isPng ? "Sticker / Symoji" : isSvg ? "Sigil Sticker" : isHtml ? "Live Preview" : "Artifact")}
            </div>
            <div className="mono artifact-pane-sub">
              {isPng ? "PNG · Transparent Sticker" : `${(lang || "text").toUpperCase()} · ${content.length.toLocaleString()} chars`}
            </div>
          </div>
          <button type="button" className="bar-icon-btn artifact-close-btn" aria-label="Close Artifact Pane" onClick={onClose}>
            <IconClose />
          </button>
        </div>
        <div className="artifact-pane-actions">
          {canPreview && !isPng && (
            <div className="composer-seg-group" role="tablist">
              <button
                type="button"
                className={`composer-pill-btn ${viewTab === "preview" ? "active" : ""}`}
                title="Preview"
                aria-label="Preview"
                onClick={() => setViewTab("preview")}
              >
                <IconEye />
              </button>
              <button
                type="button"
                className={`composer-pill-btn ${viewTab === "code" ? "active" : ""}`}
                title="Source code"
                aria-label="Source code"
                onClick={() => setViewTab("code")}
              >
                <IconCode />
              </button>
            </div>
          )}
          {!isPng && (
            <button
              type="button"
              className="bar-icon-btn"
              title={copied ? "Copied" : "Copy source"}
              aria-label={copied ? "Copied" : "Copy source"}
              onClick={() => {
                navigator.clipboard?.writeText(content);
                setCopied(true);
                setTimeout(() => setCopied(false), 1200);
              }}
            >
              {copied ? <IconCheckSimple /> : <IconCopy />}
            </button>
          )}
          {isSvg && (
            <button
              type="button"
              className="btn btn-sm"
              title="Export Sticker PNG"
              aria-label="Export Sticker PNG"
              onClick={() => downloadSvgAsPng(content, "symon-sticker.png")}
            >
              <IconDownload />
              <span>PNG</span>
            </button>
          )}
          <button
            type="button"
            className="bar-icon-btn"
            title="Download file"
            aria-label="Download file"
            onClick={handleDownload}
          >
            <IconDownload />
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
              srcDoc={
                /<head\b[^>]*>/i.test(content)
                  ? content.replace(
                      /<head\b[^>]*>/i,
                      (m) =>
                        `${m}<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;">`
                    )
                  : `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;"></head><body>${content}</body></html>`
              }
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

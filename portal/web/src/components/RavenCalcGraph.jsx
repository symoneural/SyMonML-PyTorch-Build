import React, { useMemo, useRef, useState } from "react";
import { IconEye, IconRefresh, IconZoomIn, IconZoomOut } from "./Icons.jsx";

const CURVE_COLORS = {
  primary: "#2dbe60",
  derivative: "#6db6ff",
  curve_2: "#e5a03c",
  curve_3: "#f472b6",
  curve_4: "#a78bfa",
};

function computeTicks(minVal, maxVal, count = 4) {
  const span = maxVal - minVal;
  if (!(span > 0) || !Number.isFinite(span)) return [];
  const rawStep = span / count;
  const pow10 = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const norm = rawStep / pow10;
  const niceMult = norm <= 1.2 ? 1 : norm <= 2.4 ? 2 : norm <= 5.5 ? 5 : 10;
  const step = niceMult * pow10;
  const first = Math.ceil(minVal / step) * step;
  const ticks = [];
  for (let v = first; v <= maxVal + step * 1e-6 && ticks.length < 10; v += step) {
    ticks.push(Math.abs(v) < step * 1e-6 ? 0 : Number(v.toPrecision(4)));
  }
  return ticks;
}

function buildPolylineSegments(points, toSvgX, toSvgY) {
  const paths = [];
  let current = [];
  for (const pt of points || []) {
    if (!pt || !Array.isArray(pt) || pt.length < 2) {
      if (current.length >= 2) paths.push(current);
      current = [];
      continue;
    }
    const sx = toSvgX(pt[0]);
    const sy = toSvgY(pt[1]);
    if (Number.isFinite(sx) && Number.isFinite(sy)) {
      current.push(`${sx.toFixed(1)},${sy.toFixed(1)}`);
    }
  }
  if (current.length >= 2) paths.push(current);
  return paths;
}

export default function RavenCalcGraph({
  plot,
  busy = false,
  onDomainChange = null,
  onToggleDerivative = null,
  onOpenArtifact = null,
}) {
  const svgRef = useRef(null);
  const [probePt, setProbePt] = useState(null);

  const W = 560;
  const H = 264;
  const PAD = { top: 14, right: 16, bottom: 26, left: 42 };
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const seriesList = Array.isArray(plot?.series) ? plot.series : [];
  const xMin = Number(plot?.x_min ?? -10);
  const xMax = Number(plot?.x_max ?? 10);
  const yMin = Number(plot?.y_min ?? -10);
  const yMax = Number(plot?.y_max ?? 10);
  const hasDeriv = seriesList.some((s) => s.role === "derivative");

  const toSvgX = (x) => PAD.left + ((x - xMin) / Math.max(xMax - xMin, 1e-9)) * plotW;
  const toSvgY = (y) => PAD.top + (1 - (y - yMin) / Math.max(yMax - yMin, 1e-9)) * plotH;

  const xTicks = useMemo(() => computeTicks(xMin, xMax, 5), [xMin, xMax]);
  const yTicks = useMemo(() => computeTicks(yMin, yMax, 4), [yMin, yMax]);
  const primarySeries = seriesList[0] || null;

  function buildStandaloneSvg() {
    const curveXml = seriesList
      .map((s) => {
        const stroke = CURVE_COLORS[s.role] || "#2dbe60";
        const dash = s.role === "derivative" ? ' stroke-dasharray="5 4"' : "";
        return buildPolylineSegments(s.points, toSvgX, toSvgY)
          .map(
            (pts) =>
              `<polyline fill="none" stroke="${stroke}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"${dash} points="${pts.join(" ")}"/>`
          )
          .join("");
      })
      .join("");
    const x0 = xMin <= 0 && xMax >= 0 ? toSvgX(0).toFixed(1) : null;
    const y0 = yMin <= 0 && yMax >= 0 ? toSvgY(0).toFixed(1) : null;
    return [
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">`,
      `<rect width="${W}" height="${H}" rx="12" fill="#121210"/>`,
      x0 ? `<line x1="${x0}" y1="${PAD.top}" x2="${x0}" y2="${H - PAD.bottom}" stroke="rgba(236,234,228,0.28)" stroke-width="1"/>` : "",
      y0 ? `<line x1="${PAD.left}" y1="${y0}" x2="${W - PAD.right}" y2="${y0}" stroke="rgba(236,234,228,0.28)" stroke-width="1"/>` : "",
      curveXml,
      `</svg>`,
    ].join("");
  }

  function handlePointer(clientX) {
    if (!svgRef.current || !primarySeries?.points?.length) return;
    const rect = svgRef.current.getBoundingClientRect();
    if (!rect.width) return;
    const normX = ((clientX - rect.left) / rect.width) * W;
    const targetX = xMin + ((normX - PAD.left) / plotW) * (xMax - xMin);
    let best = null;
    let bestDist = Infinity;
    for (const pt of primarySeries.points) {
      if (!pt) continue;
      const d = Math.abs(pt[0] - targetX);
      if (d < bestDist) {
        bestDist = d;
        best = pt;
      }
    }
    setProbePt(best);
  }

  function scaleDomain(factor) {
    if (!onDomainChange || busy) return;
    const mid = (xMin + xMax) / 2;
    const half = ((xMax - xMin) / 2) * factor;
    if (half < 0.05 || half > 50000) return;
    onDomainChange(Number((mid - half).toPrecision(4)), Number((mid + half).toPrecision(4)));
  }

  if (!seriesList.length) return null;

  const axisX = xMin <= 0 && xMax >= 0 ? toSvgX(0) : null;
  const axisY = yMin <= 0 && yMax >= 0 ? toSvgY(0) : null;

  return (
    <div className="rc-graph-wrap">
      <div className="rc-graph-bar">
        <div className="rc-graph-legend">
          {seriesList.map((s, idx) => (
            <span key={`${s.label}-${idx}`} className="rc-legend-chip">
              <span
                className="rc-legend-dot"
                style={{ background: CURVE_COLORS[s.role] || "#2dbe60" }}
              />
              <span className="mono">{s.label}</span>
            </span>
          ))}
          {probePt && (
            <span className="rc-probe-readout mono">
              ({probePt[0]}, {probePt[1]})
            </span>
          )}
        </div>
        <div className="rc-graph-tools">
          {onToggleDerivative && (
            <button
              type="button"
              className={`code-card-btn${hasDeriv ? " accent" : ""}`}
              disabled={busy}
              title="Overlay derivative curve f'(x)"
              onClick={() => onToggleDerivative(!hasDeriv)}
            >
              f&#39;(x)
            </button>
          )}
          {onDomainChange && (
            <>
              <button
                type="button"
                className="code-card-btn icon-only"
                disabled={busy}
                aria-label="Zoom out domain"
                title="Zoom out"
                onClick={() => scaleDomain(1.6)}
              >
                <IconZoomOut />
              </button>
              <button
                type="button"
                className="code-card-btn icon-only"
                disabled={busy}
                aria-label="Zoom in domain"
                title="Zoom in"
                onClick={() => scaleDomain(0.625)}
              >
                <IconZoomIn />
              </button>
              <button
                type="button"
                className="code-card-btn icon-only"
                disabled={busy}
                aria-label="Reset domain"
                title="Reset [-10, 10]"
                onClick={() => onDomainChange(-10, 10)}
              >
                <IconRefresh width={14} height={14} />
              </button>
            </>
          )}
          {onOpenArtifact && (
            <button
              type="button"
              className="code-card-btn icon-only"
              aria-label="Open Graph in Canvas"
              title="Open in Canvas"
              onClick={() =>
                onOpenArtifact({
                  lang: "svg",
                  code: buildStandaloneSvg(),
                  title: `RavenCalc Graph (${primarySeries?.expression || "f(x)"})`,
                })
              }
            >
              <IconEye />
            </button>
          )}
        </div>
      </div>

      <svg
        ref={svgRef}
        className="rc-graph-svg"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`RavenCalc coordinate graph for ${primarySeries?.expression || "expression"}`}
        onPointerMove={(e) => handlePointer(e.clientX)}
        onPointerLeave={() => setProbePt(null)}
        onTouchMove={(e) => {
          if (e.touches?.[0]) handlePointer(e.touches[0].clientX);
        }}
      >
        <defs>
          <clipPath id="rc-plot-clip">
            <rect x={PAD.left} y={PAD.top} width={plotW} height={plotH} rx="4" />
          </clipPath>
        </defs>

        {/* Gridlines & Axis ticks */}
        {xTicks.map((t) => {
          const sx = toSvgX(t);
          return (
            <g key={`xt-${t}`}>
              <line x1={sx} y1={PAD.top} x2={sx} y2={H - PAD.bottom} stroke="rgba(236,234,228,0.07)" strokeWidth="1" />
              <text x={sx} y={H - 8} textAnchor="middle" fill="#8b8980" fontSize="10" fontFamily="var(--font-mono)">
                {t}
              </text>
            </g>
          );
        })}
        {yTicks.map((t) => {
          const sy = toSvgY(t);
          return (
            <g key={`yt-${t}`}>
              <line x1={PAD.left} y1={sy} x2={W - PAD.right} y2={sy} stroke="rgba(236,234,228,0.07)" strokeWidth="1" />
              <text x={PAD.left - 6} y={sy + 3} textAnchor="end" fill="#8b8980" fontSize="10" fontFamily="var(--font-mono)">
                {t}
              </text>
            </g>
          );
        })}

        {axisX !== null && (
          <line x1={axisX} y1={PAD.top} x2={axisX} y2={H - PAD.bottom} stroke="rgba(236,234,228,0.28)" strokeWidth="1.1" />
        )}
        {axisY !== null && (
          <line x1={PAD.left} y1={axisY} x2={W - PAD.right} y2={axisY} stroke="rgba(236,234,228,0.28)" strokeWidth="1.1" />
        )}

        <g clipPath="url(#rc-plot-clip)">
          {seriesList.map((s, si) => {
            const color = CURVE_COLORS[s.role] || "#2dbe60";
            return buildPolylineSegments(s.points, toSvgX, toSvgY).map((pts, pi) => (
              <polyline
                key={`curve-${si}-${pi}`}
                fill="none"
                stroke={color}
                strokeWidth={s.role === "primary" ? "2.4" : "1.8"}
                strokeDasharray={s.role === "derivative" ? "5 4" : undefined}
                strokeLinecap="round"
                strokeLinejoin="round"
                points={pts.join(" ")}
              />
            ));
          })}
          {probePt && (
            <g>
              <line
                x1={toSvgX(probePt[0])}
                y1={PAD.top}
                x2={toSvgX(probePt[0])}
                y2={H - PAD.bottom}
                stroke="rgba(236,234,228,0.25)"
                strokeDasharray="3 3"
              />
              <circle
                cx={toSvgX(probePt[0])}
                cy={toSvgY(probePt[1])}
                r="4.5"
                fill="#2dbe60"
                stroke="#f5f3ed"
                strokeWidth="1.5"
              />
            </g>
          )}
        </g>
      </svg>

      {primarySeries && (
        <div className="rc-plot-stats mono">
          <span>
            {plot.variable} ∈ [{xMin}, {xMax}]
          </span>
          {primarySeries.y_intercept !== null && primarySeries.y_intercept !== undefined && (
            <span>y(0) = {primarySeries.y_intercept}</span>
          )}
          {Array.isArray(primarySeries.approx_zeros) && primarySeries.approx_zeros.length > 0 && (
            <span>zeros ≈ {primarySeries.approx_zeros.join(", ")}</span>
          )}
        </div>
      )}
    </div>
  );
}

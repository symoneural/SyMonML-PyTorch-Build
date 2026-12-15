import React, { useEffect, useState } from "react";
import { handleLinkClick } from "../nav/destinations.js";
import {
  IconCalculator,
  IconChartLine,
  IconCheckSimple,
  IconCopy,
  IconExternalLink,
  IconPencil,
} from "./Icons.jsx";
import RavenCalcGraph from "./RavenCalcGraph.jsx";
import { MathSpan } from "./RichMessageRenderer.jsx";

export const RAVENCALC_OPERATIONS = [
  { id: "simplify", label: "Simplify" },
  { id: "differentiate", label: "Differentiate" },
  { id: "integrate", label: "Integrate" },
  { id: "solve", label: "Solve Equation" },
  { id: "evaluate", label: "Evaluate" },
  { id: "limit", label: "Limit" },
  { id: "series", label: "Taylor Series" },
  { id: "factor", label: "Factor" },
  { id: "expand", label: "Expand" },
  { id: "plot", label: "Plot Graph" },
];

function parseBindingsText(raw) {
  const out = {};
  const parts = String(raw || "")
    .split(/[,;\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  for (const part of parts) {
    const eq = part.indexOf("=");
    if (eq > 0) {
      const k = part.slice(0, eq).trim();
      const v = part.slice(eq + 1).trim();
      if (k && v) out[k] = v;
    }
  }
  return out;
}

function formatBindingsText(atObj) {
  if (!atObj || typeof atObj !== "object") return "x=2";
  const entries = Object.entries(atObj).map(([k, v]) => `${k}=${v}`);
  return entries.length ? entries.join(", ") : "x=2";
}

function extractApiError(data, status) {
  const detail = data?.detail;
  if (detail && Array.isArray(detail.messages) && detail.messages.length) {
    return detail.messages.join("; ");
  }
  if (typeof detail === "string" && detail) return detail;
  if (typeof data?.error === "string" && data.error) return data.error;
  return `Request failed (HTTP ${status})`;
}

export default function RavenCalcWidget({
  card = null,
  standalone = false,
  onAskSymon = null,
  onBalanceUpdate = null,
  onOpenArtifact = null,
  onRequireAuth = null,
  onRequireCredits = null,
  onCardUpdate = null,
}) {
  const initialOp =
    card?.kind === "plot"
      ? "plot"
      : card?.request?.operation || (card?.kind === "interactive" ? "differentiate" : "simplify");
  const initialExpr =
    card?.plot?.series?.[0]?.expression ||
    card?.request?.expression ||
    card?.input?.text ||
    "x**3 * sin(x)";

  const [computeDoc, setComputeDoc] = useState(card?.kind === "compute" ? card : null);
  const [plotDoc, setPlotDoc] = useState(card?.kind === "plot" ? card.plot : card?.plot || null);
  const [editing, setEditing] = useState(Boolean(standalone || card?.kind === "interactive"));
  const [operation, setOperation] = useState(initialOp);
  const [expression, setExpression] = useState(initialExpr);
  const [variable, setVariable] = useState(card?.request?.variable || card?.plot?.variable || "x");
  const [lower, setLower] = useState(card?.request?.lower || "");
  const [upper, setUpper] = useState(card?.request?.upper || "");
  const [point, setPoint] = useState(card?.request?.point || "0");
  const [direction, setDirection] = useState(card?.request?.direction || "+-");
  const [order, setOrder] = useState(Number(card?.request?.order || 1));
  const [atText, setAtText] = useState(formatBindingsText(card?.request?.at));
  const [digits, setDigits] = useState(Number(card?.request?.digits || 0));
  const [xMin, setXMin] = useState(Number(card?.plot?.x_min ?? -10));
  const [xMax, setXMax] = useState(Number(card?.plot?.x_max ?? 10));
  const [includeDeriv, setIncludeDeriv] = useState(
    Boolean(card?.plot?.series?.some((s) => s.role === "derivative"))
  );
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState("");
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!card) return;
    if (card.kind === "compute" && card.result) setComputeDoc(card);
    if (card.plot) setPlotDoc(card.plot);
  }, [card]);

  async function runCompute(overrideOp = null, overrideExpr = null) {
    const op = overrideOp || operation;
    const expr = String(overrideExpr ?? expression).trim();
    if (!expr || busy) return;

    if (op === "plot") {
      return runPlot(expr, xMin, xMax, includeDeriv);
    }

    setBusy(true);
    setErrMsg("");
    setNeedsSignIn(false);
    try {
      const payload = {
        operation: op,
        expression: expr,
        steps: op === "differentiate",
      };
      if (["differentiate", "integrate", "limit", "series", "solve"].includes(op)) {
        payload.variable = variable.trim() || "x";
      }
      if (["differentiate", "series"].includes(op) && order > 1) {
        payload.order = Math.max(1, Math.min(12, Number(order) || 1));
      }
      if (["limit", "series"].includes(op)) {
        payload.point = point.trim() || "0";
      }
      if (op === "limit") {
        payload.direction = direction || "+-";
      }
      if (op === "integrate" && lower.trim() && upper.trim()) {
        payload.lower = lower.trim();
        payload.upper = upper.trim();
      }
      if (op === "evaluate") {
        payload.at = parseBindingsText(atText);
        if (digits > 0) payload.digits = Math.min(200, Math.max(0, Number(digits) || 0));
      }

      const res = await fetch("/api/ravencalc/compute", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        setNeedsSignIn(true);
        setErrMsg("Sign in to run symbolic calculations.");
        onRequireAuth?.();
        return;
      }
      if (res.status === 402) {
        setErrMsg(extractApiError(data, res.status));
        onRequireCredits?.();
        return;
      }
      if (!res.ok) {
        setErrMsg(extractApiError(data, res.status));
        return;
      }
      if (data.usage?.remaining_tokens !== undefined) {
        onBalanceUpdate?.(data.usage.remaining_tokens);
      }
      const nextCard = {
        app_id: "ravencalc",
        kind: "compute",
        title: `RavenCalc · ${op.charAt(0).toUpperCase()}${op.slice(1)}`,
        standalone_href: "/calculate/",
        ...data,
      };
      setComputeDoc(nextCard);
      onCardUpdate?.(nextCard);
    } catch (exc) {
      setErrMsg(exc?.message || "Network error contacting RavenCalc.");
    } finally {
      setBusy(false);
    }
  }

  async function runPlot(exprOverride = null, nextMin = xMin, nextMax = xMax, deriv = includeDeriv) {
    const expr = String(exprOverride ?? expression).trim();
    if (!expr || busy) return;
    setBusy(true);
    setErrMsg("");
    setNeedsSignIn(false);
    try {
      const res = await fetch("/api/ravencalc/plot", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expression: expr,
          variable: variable.trim() || "x",
          x_min: Number(nextMin),
          x_max: Number(nextMax),
          samples: 160,
          include_derivative: Boolean(deriv),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        setNeedsSignIn(true);
        setErrMsg("Sign in to generate RavenCalc plots.");
        onRequireAuth?.();
        return;
      }
      if (res.status === 402) {
        setErrMsg(extractApiError(data, res.status));
        onRequireCredits?.();
        return;
      }
      if (!res.ok) {
        setErrMsg(extractApiError(data, res.status));
        return;
      }
      if (data.usage?.remaining_tokens !== undefined) {
        onBalanceUpdate?.(data.usage.remaining_tokens);
      }
      // A result for a different expression must not sit above this graph as if it belonged to it.
      const squash = (t) => String(t || "").replace(/\s+/g, "");
      const keptCompute = computeDoc && squash(computeDoc.request?.expression) === squash(expr) ? computeDoc : null;
      if (!keptCompute && computeDoc) setComputeDoc(null);
      setPlotDoc(data);
      setXMin(data.x_min);
      setXMax(data.x_max);
      setIncludeDeriv(Boolean(deriv));
      onCardUpdate?.({
        app_id: "ravencalc",
        kind: keptCompute ? "compute" : "plot",
        title: `RavenCalc · ${expr}`,
        standalone_href: "/calculate/",
        ...(keptCompute || {}),
        plot: data,
      });
    } catch (exc) {
      setErrMsg(exc?.message || "Network error plotting expression.");
    } finally {
      setBusy(false);
    }
  }

  const activeOpLabel = computeDoc?.request?.operation
    ? computeDoc.request.operation
    : plotDoc
    ? "plot"
    : operation;
  const derivRounds = Array.isArray(computeDoc?.derivation?.rounds) ? computeDoc.derivation.rounds : [];
  const verifiedPass = computeDoc?.check?.performed && computeDoc?.check?.passed === true;
  const copyValue = computeDoc?.result?.text || plotDoc?.series?.[0]?.expression || expression;

  return (
    <section
      className={`rc-card ${standalone ? "is-standalone" : ""}`}
      data-app-id="ravencalc"
      aria-label="RavenCalc Mathematical Workbench"
    >
      <header className="code-card-head">
        <div className="sigil-card-head-left">
          <span className="rc-brand-icon" aria-hidden="true">
            <IconCalculator />
          </span>
          <span className="sigil-card-title">RavenCalc</span>
          <span className="asst-mode-tag mono">{activeOpLabel}</span>
          {verifiedPass && (
            <span className="badge up" title={computeDoc.check.how || "Verified symbolically"}>
              Verified
            </span>
          )}
        </div>
        <div className="code-card-actions">
          {!standalone && (
            <button
              type="button"
              className={`code-card-btn icon-only${editing ? " accent" : ""}`}
              aria-label={editing ? "Hide calculator inputs" : "Edit calculation"}
              title={editing ? "Hide inputs" : "Edit / Compute"}
              onClick={() => setEditing((v) => !v)}
            >
              <IconPencil />
            </button>
          )}
          <button
            type="button"
            className={`code-card-btn icon-only${plotDoc ? " accent" : ""}`}
            aria-label="Plot graph"
            title="Plot expression"
            disabled={busy}
            onClick={() => runPlot(expression, xMin, xMax, includeDeriv)}
          >
            <IconChartLine />
          </button>
          <button
            type="button"
            className={`code-card-btn icon-only${copied ? " accent" : ""}`}
            aria-label={copied ? "Copied result" : "Copy result"}
            title={copied ? "Copied" : "Copy SymPy result"}
            onClick={() => {
              navigator.clipboard?.writeText(String(copyValue || ""));
              setCopied(true);
              setTimeout(() => setCopied(false), 1200);
            }}
          >
            {copied ? <IconCheckSimple /> : <IconCopy />}
          </button>
          {!standalone && (
            <a
              className="code-card-btn icon-only"
              href="/calculate/"
              aria-label="Open standalone RavenCalc"
              title="Open standalone RavenCalc"
              onClick={(e) => handleLinkClick(e, "/calculate/", true)}
            >
              <IconExternalLink />
            </a>
          )}
        </div>
      </header>

      {editing && (
        <form
          className="rc-form"
          onSubmit={(e) => {
            e.preventDefault();
            runCompute();
          }}
        >
          <div className="rc-form-row">
            <label className="rc-field rc-field-op">
              <span>Operation</span>
              <select
                className="select-field"
                aria-label="RavenCalc Operation"
                value={operation}
                onChange={(e) => setOperation(e.target.value)}
              >
                {RAVENCALC_OPERATIONS.map((op) => (
                  <option key={op.id} value={op.id}>
                    {op.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="rc-field rc-field-expr">
              <span>Expression</span>
              <input
                type="text"
                className="mono rc-expr-input"
                aria-label="Mathematical expression"
                placeholder="e.g. x**3 * sin(x)"
                value={expression}
                onChange={(e) => setExpression(e.target.value)}
              />
            </label>
          </div>

          <div className="rc-form-params">
            {["differentiate", "integrate", "limit", "series", "solve", "plot"].includes(operation) && (
              <label className="rc-field rc-field-sm">
                <span>Var</span>
                <input
                  type="text"
                  className="mono"
                  value={variable}
                  onChange={(e) => setVariable(e.target.value)}
                />
              </label>
            )}
            {["differentiate", "series"].includes(operation) && (
              <label className="rc-field rc-field-sm">
                <span>Order</span>
                <input
                  type="number"
                  min={1}
                  max={12}
                  value={order}
                  onChange={(e) => setOrder(Number(e.target.value) || 1)}
                />
              </label>
            )}
            {["limit", "series"].includes(operation) && (
              <label className="rc-field rc-field-sm">
                <span>Point</span>
                <input
                  type="text"
                  className="mono"
                  value={point}
                  onChange={(e) => setPoint(e.target.value)}
                />
              </label>
            )}
            {operation === "limit" && (
              <label className="rc-field rc-field-sm">
                <span>Dir</span>
                <select className="select-field" value={direction} onChange={(e) => setDirection(e.target.value)}>
                  <option value="+-">±</option>
                  <option value="+">+</option>
                  <option value="-">-</option>
                </select>
              </label>
            )}
            {operation === "integrate" && (
              <>
                <label className="rc-field rc-field-sm">
                  <span>Lower</span>
                  <input
                    type="text"
                    className="mono"
                    placeholder="optional"
                    value={lower}
                    onChange={(e) => setLower(e.target.value)}
                  />
                </label>
                <label className="rc-field rc-field-sm">
                  <span>Upper</span>
                  <input
                    type="text"
                    className="mono"
                    placeholder="optional"
                    value={upper}
                    onChange={(e) => setUpper(e.target.value)}
                  />
                </label>
              </>
            )}
            {operation === "evaluate" && (
              <>
                <label className="rc-field">
                  <span>At (e.g. x=-3)</span>
                  <input
                    type="text"
                    className="mono"
                    value={atText}
                    onChange={(e) => setAtText(e.target.value)}
                  />
                </label>
                <label className="rc-field rc-field-sm">
                  <span>Digits</span>
                  <input
                    type="number"
                    min={0}
                    max={200}
                    value={digits}
                    onChange={(e) => setDigits(Number(e.target.value) || 0)}
                  />
                </label>
              </>
            )}
            {operation === "plot" && (
              <>
                <label className="rc-field rc-field-sm">
                  <span>x min</span>
                  <input
                    type="number"
                    step="any"
                    value={xMin}
                    onChange={(e) => setXMin(Number(e.target.value))}
                  />
                </label>
                <label className="rc-field rc-field-sm">
                  <span>x max</span>
                  <input
                    type="number"
                    step="any"
                    value={xMax}
                    onChange={(e) => setXMax(Number(e.target.value))}
                  />
                </label>
              </>
            )}
            <div className="rc-run-wrap">
              <button
                type="submit"
                className="btn btn-primary btn-sm rc-run-btn"
                disabled={busy}
              >
                {busy ? "Computing..." : operation === "plot" ? "Plot" : "Compute"}
              </button>
            </div>
          </div>
        </form>
      )}

      {errMsg && (
        <div className="notice err rc-notice" role="alert">
          <span>{errMsg}</span>
          {needsSignIn && (
            <a
              className="btn btn-sm btn-primary"
              href={`/symonchat/?auth=signin&next=${encodeURIComponent(window.location.pathname || "/calculate/")}`}
              onClick={(e) =>
                handleLinkClick(
                  e,
                  `/symonchat/?auth=signin&next=${encodeURIComponent(window.location.pathname || "/calculate/")}`,
                  true
                )
              }
            >
              Sign in
            </a>
          )}
        </div>
      )}

      {computeDoc?.result && (
        <div className="rc-result-box">
          {computeDoc.input?.latex && (
            <div className="rc-expr-katex">
              <span className="rc-katex-label">Input</span>
              <MathSpan tex={computeDoc.input.latex} display />
            </div>
          )}
          <div className="rc-answer-katex">
            <span className="rc-katex-label">Result</span>
            <MathSpan tex={computeDoc.result.latex || computeDoc.result.text} display />
          </div>
          <div className="rc-plain-row">
            <code className="rc-plain-code">{computeDoc.result.text}</code>
            {computeDoc.exact && <span className="badge up">Exact</span>}
          </div>
          {computeDoc.approx && (
            <div className="rc-plain-row">
              <code className="rc-plain-code rc-approx" title="Decimal approximation (15 significant digits)">≈ {computeDoc.approx}</code>
            </div>
          )}
          {computeDoc.note && <div className="rc-note">{computeDoc.note}</div>}
          {derivRounds.length > 0 && (
            <details className="rc-steps" open={!standalone && derivRounds[0]?.steps?.length <= 6}>
              <summary>
                Derivation steps ({derivRounds.reduce((n, r) => n + (r.steps?.length || 0), 0)} rules)
              </summary>
              <div className="rc-steps-list">
                {derivRounds.map((round) => (
                  <div key={`r-${round.order}`} className="rc-round">
                    {derivRounds.length > 1 && (
                      <div className="rc-round-head mono">
                        d^{round.order}/d{computeDoc.derivation?.variable || variable} ({round.of}) = {round.result}
                      </div>
                    )}
                    {(round.steps || []).map((st, si) => (
                      <div key={`st-${si}`} className="rc-step-row">
                        <div className="rc-step-rule">{st.rule}</div>
                        <div className="rc-step-math mono">
                          {st.at} → <strong>{st.gives}</strong>
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}

      {plotDoc && (
        <RavenCalcGraph
          plot={plotDoc}
          busy={busy}
          onDomainChange={(nextMin, nextMax) => runPlot(expression, nextMin, nextMax, includeDeriv)}
          onToggleDerivative={(nextDeriv) => runPlot(expression, xMin, xMax, nextDeriv)}
          onOpenArtifact={onOpenArtifact}
        />
      )}

      {onAskSymon && (computeDoc?.result || plotDoc) && (
        <div className="rc-card-foot">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              const summaryExpr = computeDoc
                ? `${computeDoc.request?.operation || operation} of ${computeDoc.input?.text || expression} equals ${computeDoc.result?.text || ""}`
                : `graph of ${plotDoc?.series?.[0]?.expression || expression} on [${xMin}, ${xMax}]`;
              onAskSymon(`Explain the RavenCalc result: ${summaryExpr}`);
            }}
          >
            Ask Symon to explain
          </button>
        </div>
      )}
    </section>
  );
}

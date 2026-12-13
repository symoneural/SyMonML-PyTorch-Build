"""Safe numerical sampling & SVG-ready coordinate generation built on RavenCalc's parser."""
from __future__ import annotations

import math
from typing import Any

if __package__:
    from . import symbolic
    from .ravencalc import _IDENT, RavenCalcError, make_symbols, parse
else:
    import symbolic  # type: ignore[no-redef]
    from ravencalc import _IDENT, RavenCalcError, make_symbols, parse  # type: ignore[no-redef]

PLOT_SCHEMA_ID = "ravencalc/plot/v1"
MAX_CURVES = 4
MIN_SAMPLES = 20
MAX_SAMPLES = 300
MAX_ABS_BOUND = 1_000_000.0


def _to_real_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, complex):
        if abs(val.imag) <= 1e-7 and math.isfinite(val.real):
            return float(val.real)
        return None
    try:
        c = complex(val)
        if abs(c.imag) <= 1e-7 and math.isfinite(c.real):
            return float(c.real)
    except Exception:
        return None
    return None


def _sample_curve(
    expr: Any,
    var_sym: Any,
    label: str,
    role: str,
    x_min: float,
    x_max: float,
    samples: int,
) -> dict[str, Any]:
    fn, _ = symbolic.compile_numeric_fn(expr, var_sym)
    step = (x_max - x_min) / max(samples - 1, 1)
    raw_ys: list[float | None] = []
    xs: list[float] = []
    for i in range(samples):
        x = x_min + i * step
        xs.append(x)
        try:
            y_raw = fn(x)
            y = _to_real_float(y_raw)
        except Exception:
            y = None
        if y is not None and abs(y) > 1e6:
            y = None
        raw_ys.append(y)

    finite_vals = sorted(y for y in raw_ys if y is not None)
    if not finite_vals:
        raise RavenCalcError(
            "expression produces no real finite values over the plot domain",
            [f"domain: [{x_min:g}, {x_max:g}]", f"expression: {symbolic.sstr(expr)}"],
            PLOT_SCHEMA_ID,
        )

    # Robust quartile clip so vertical asymptotes (e.g. 1/x, tan(x)) do not squash the plot
    n = len(finite_vals)
    q05 = finite_vals[max(0, int(0.03 * (n - 1)))]
    q95 = finite_vals[min(n - 1, int(0.97 * (n - 1)))]
    robust_span = max(q95 - q05, 1.0)
    pole_cap = max(abs(q05), abs(q95), 10.0) + robust_span * 6.0

    pts: list[list[float] | None] = []
    prev_y: float | None = None
    crossings: list[float] = []
    y_at_zero: float | None = None
    if x_min <= 0.0 <= x_max:
        try:
            y0 = _to_real_float(fn(0.0))
            if y0 is not None and abs(y0) <= pole_cap:
                y_at_zero = round(y0, 6)
        except Exception:
            pass

    for x, y in zip(xs, raw_ys):
        if y is None or abs(y) > pole_cap:
            if pts and pts[-1] is not None:
                pts.append(None)
            prev_y = None
            continue
        if prev_y is not None and abs(y - prev_y) > robust_span * 5.0 and (y * prev_y < 0):
            # Discontinuity jump across asymptote: break polyline cleanly
            pts.append(None)
        elif prev_y is not None and (y == 0 or (prev_y * y < 0)):
            if len(crossings) < 8:
                # Linear interpolation zero estimate
                denom = abs(y - prev_y)
                if denom > 1e-12:
                    frac = abs(prev_y) / denom
                    crossings.append(round((x - step) + frac * step, 4))
        pts.append([round(x, 6), round(y, 6)])
        prev_y = y

    return {
        "label": label,
        "role": role,
        "expression": symbolic.sstr(expr),
        "latex": symbolic.latex(expr),
        "points": pts,
        "y_intercept": y_at_zero,
        "approx_zeros": crossings,
    }


def run_plot(doc: Any) -> dict[str, Any]:
    """Validate and evaluate 1-4 symbolic expressions over [x_min, x_max] for SVG graphing."""
    if not isinstance(doc, dict):
        raise RavenCalcError("plot request must be a JSON object", [], PLOT_SCHEMA_ID)

    raw_exprs: list[str] = []
    if isinstance(doc.get("expressions"), list) and doc["expressions"]:
        raw_exprs = [str(e or "").strip() for e in doc["expressions"] if str(e or "").strip()]
    elif doc.get("expression"):
        raw_exprs = [str(doc["expression"]).strip()]
    if not raw_exprs:
        raise RavenCalcError("expression is required for plotting", [], PLOT_SCHEMA_ID)
    if len(raw_exprs) > MAX_CURVES:
        raise RavenCalcError(f"at most {MAX_CURVES} expressions can be plotted together", [], PLOT_SCHEMA_ID)

    variable = str(doc.get("variable") or "x").strip() or "x"
    if not _IDENT.match(variable):
        raise RavenCalcError("variable must be a plain identifier", [f"got: {variable!r}"], PLOT_SCHEMA_ID)

    try:
        x_min = float(doc.get("x_min", -10.0))
        x_max = float(doc.get("x_max", 10.0))
    except (TypeError, ValueError) as exc:
        raise RavenCalcError("x_min and x_max must be finite numbers", [str(exc)], PLOT_SCHEMA_ID) from exc
    if not (math.isfinite(x_min) and math.isfinite(x_max)) or abs(x_min) > MAX_ABS_BOUND or abs(x_max) > MAX_ABS_BOUND:
        raise RavenCalcError("plot domain bounds out of range [-1e6, 1e6]", [], PLOT_SCHEMA_ID)
    if x_min >= x_max:
        raise RavenCalcError("x_min must be strictly less than x_max", [f"got [{x_min}, {x_max}]"], PLOT_SCHEMA_ID)

    raw_samples = doc.get("samples", 160)
    if isinstance(raw_samples, bool):
        raise RavenCalcError("samples must be an integer", [], PLOT_SCHEMA_ID)
    try:
        samples = max(MIN_SAMPLES, min(MAX_SAMPLES, int(raw_samples)))
    except (TypeError, ValueError) as exc:
        raise RavenCalcError("samples must be an integer", [str(exc)], PLOT_SCHEMA_ID) from exc

    include_derivative = bool(doc.get("include_derivative", False))
    symbols = make_symbols(doc.get("assume"))
    var_sym = symbols.get(variable) or symbolic.Symbol(variable)

    parsed_exprs: list[tuple[str, Any]] = []
    for raw in raw_exprs:
        # Support optional 'y = ...' or 'f(x) = ...' RHS convenience safely
        clean = raw
        if "=" in clean:
            lhs, rhs = clean.split("=", 1)
            if lhs.strip().lower() in {"y", f"f({variable})", "f"} and rhs.strip():
                clean = rhs.strip()
        expr = parse(clean, symbols)
        if isinstance(expr, symbolic.Eq):
            expr = expr.lhs - expr.rhs
        if isinstance(expr, symbolic.Boolean):
            raise RavenCalcError("cannot plot boolean expression", [f"input: {raw}"], PLOT_SCHEMA_ID)
        parsed_exprs.append((clean, expr))

    series_list: list[dict[str, Any]] = []
    for idx, (_raw_txt, expr) in enumerate(parsed_exprs):
        if len(series_list) >= MAX_CURVES:
            break
        role = "primary" if idx == 0 else f"curve_{idx + 1}"
        lbl = f"f({variable})" if idx == 0 else f"g{idx}({variable})"
        series_list.append(_sample_curve(expr, var_sym, lbl, role, x_min, x_max, samples))
        if include_derivative and idx == 0 and len(series_list) < MAX_CURVES:
            d_expr = symbolic.diff(expr, var_sym, 1)
            series_list.append(_sample_curve(d_expr, var_sym, f"f'({variable})", "derivative", x_min, x_max, samples))

    all_ys = [pt[1] for s in series_list for pt in s["points"] if pt is not None]
    y_min = min(all_ys)
    y_max = max(all_ys)
    if abs(y_max - y_min) < 1e-6:
        y_min -= 1.0
        y_max += 1.0
    else:
        pad = (y_max - y_min) * 0.1
        y_min -= pad
        y_max += pad

    return {
        "schema": PLOT_SCHEMA_ID,
        "ok": True,
        "variable": variable,
        "x_min": round(x_min, 6),
        "x_max": round(x_max, 6),
        "y_min": round(y_min, 6),
        "y_max": round(y_max, 6),
        "samples": samples,
        "series": series_list,
        "engine": f"RavenCalc (symbolic core {symbolic.version()})",
    }

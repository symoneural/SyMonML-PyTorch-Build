"""First-party SyMoNeuRaL application integration registry & executor.

Provides a reusable contract so native SyMoNeuRaL apps (`RavenCalc`, and future
first-party capabilities) plug into SymonChat's unified orchestrator with:
  - Dynamic CPU intent filtering (0 schema bloat on unrelated chat)
  - Strictly deterministic local execution (zero external network egress)
  - Structured UI card payloads (`app_cards`) streamed alongside `tool_executions`
  - Grounded evidence passed back into Symon 27B for explanation & context
"""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from engine.app.ravencalc import OPERATIONS as RAVENCALC_OPERATIONS
from engine.app.ravencalc import RavenCalcError, run_plot, run_request


@dataclass(frozen=True)
class FirstPartyAppSpec:
    app_id: str
    server_id: str
    display_name: str
    tagline: str
    standalone_route: str
    network_egress: str = "none"
    tools: tuple[dict[str, Any], ...] = ()


_DATE_OR_RESOLUTION_RE = re.compile(r"^\s*(?:\d{4}-\d{2}-\d{2}|\d{2,4}x\d{2,4}|24/7)\s*$")
_MATH_INTENT_RE = re.compile(
    r"(?:"
    r"\b(?:differentiate|derivative|antiderivative|integrate|integral|limit|lim|taylor|maclaurin|"
    r"series|simplify|factor|factorize|expand|solve|quadratic|polynomial|roots?\s+of|"
    r"evaluate|factorial|calculate|compute|algebra|calculus|equation|ravencalc|calc|calculator|"
    r"graph(?:\s+(?:of|the))?|plot(?:\s+(?:of|the))?|parabola|asymptote|crit(?:ical)?\s+points?)\b"
    r"|d/d[a-z]"
    r"|\b(?:sin|cos|tan|sec|csc|cot|asin|acos|atan|sinh|cosh|tanh|sqrt|cbrt|log|ln|exp|abs)\s*\("
    r"|(?:[a-zA-Z]\s*(?:\*\*|\^)\s*\d|\d\s*[\+\*/^×÷]\s*\d)"
    r")",
    re.IGNORECASE,
)
_EXPLICIT_CODE_OR_IMAGE_RE = re.compile(
    r"\b(?:sticker|symoji|sigil|portrait|wallpaper|painting|generate\s+an?\s+image|"
    r"react\s+component|typescript|svg\s+logo)\b",
    re.IGNORECASE,
)

_RAVEN_OP_ALIASES: dict[str, str] = {
    "diff": "differentiate",
    "deriv": "differentiate",
    "derivative": "differentiate",
    "int": "integrate",
    "integral": "integrate",
    "antiderivative": "integrate",
    "eval": "evaluate",
    "roots": "solve",
    "factorize": "factor",
}
_MATH_RESERVED_IDENTS = frozenset(
    {
        "sin", "cos", "tan", "sec", "csc", "cot",
        "asin", "acos", "atan", "sinh", "cosh", "tanh",
        "sqrt", "cbrt", "log", "ln", "exp", "abs",
        "factorial", "gamma", "floor", "ceiling",
        "pi", "oo", "zoo", "nan", "e", "i",
    }
)


def _normalize_math_expr(raw: str) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    replacements = (
        ("−", "-"),
        ("–", "-"),
        ("×", "*"),
        ("÷", "/"),
        ("^", "**"),
        ("²", "**2"),
        ("³", "**3"),
        ("π", "pi"),
        ("∞", "oo"),
        ("ln(", "log("),
        ("√(", "sqrt("),
    )
    for src, dst in replacements:
        txt = txt.replace(src, dst)
    # Remove enclosing `$...$` if LLM slipped TeX delimiters into expression field
    if len(txt) >= 2 and txt.startswith("$") and txt.endswith("$"):
        txt = txt.strip("$").strip()
    return txt


def _infer_variable(expr: str, explicit_var: str | None) -> str:
    if explicit_var and re.match(r"^[A-Za-z][A-Za-z0-9_]*$", explicit_var.strip()):
        return explicit_var.strip()
    tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9_]*\b", expr)
    for tok in tokens:
        if tok.lower() not in _MATH_RESERVED_IDENTS:
            return tok
    return "x"


# Requested vs inferred (Garrett, 2026-12-15): naming the calculator, or asking for a graph of an actual
# expression, is a request and is honoured in every privacy mode. Text that merely looks like math is an
# inference: the calculator is offered for the user to confirm, never run on its own, and never offered
# under "offline".
_CALCULATOR_NAMED_RE = re.compile(r"\b(?:ravencalc|calculator|calc|workbench)\b", re.IGNORECASE)
_PLOT_ASK_RE = re.compile(r"\b(?:plot|graph)\b", re.IGNORECASE)
_EXPRESSION_EVIDENCE_RE = re.compile(
    r"(?:[A-Za-z0-9)]\s*(?:\*\*|\^)\s*[A-Za-z0-9(]"
    r"|\b(?:sin|cos|tan|sec|csc|cot|asin|acos|atan|sinh|cosh|tanh|sqrt|cbrt|log|ln|exp|abs)\s*\("
    r"|\b[a-z]\s*\(\s*[a-z]\s*\)\s*="
    r"|\by\s*="
    r"|\d\s*[\+\-\*/×÷]\s*[\dA-Za-z(]"
    r"|[A-Za-z)]\s*[\+\*/×÷]\s*\d)",
    re.IGNORECASE,
)
_MATH_RUN_RE = re.compile(
    r"(?:\b[A-Za-z]{1,6}\s*\()?[\w.()√π]+(?:\s*(?:\*\*|[-+*/^×÷=])\s*(?:\b[A-Za-z]{1,6}\s*\()?[\w.()√π]+)+"
)
_FUNCTION_CALL_RE = re.compile(
    r"\b(?:sin|cos|tan|sec|csc|cot|asin|acos|atan|sinh|cosh|tanh|sqrt|cbrt|log|ln|exp|abs)\s*\([^()]*\)",
    re.IGNORECASE,
)
_MATH_VERB_RE = re.compile(
    r"\b(?:calculate|compute|evaluate|differentiate|derivative|antiderivative|integrate|integral|limit|series|"
    r"taylor|solve|roots?|simplify|factor|factorize|expand)\b|d/d[a-z]",
    re.IGNORECASE,
)
_OFFER_OPERATION_WORDS = (
    ("differentiate", "differentiate"), ("derivative", "differentiate"), ("d/d", "differentiate"),
    ("antiderivative", "integrate"), ("integral", "integrate"), ("integrate", "integrate"),
    ("limit", "limit"), ("series", "series"), ("taylor", "series"), ("solve", "solve"), ("roots", "solve"),
    ("factor", "factor"), ("expand", "expand"),
)


def ravencalc_intent(txt: str) -> str | None:
    """`"requested"` when the user asks for the calculator, `"inferred"` when the text only looks like math."""
    if not _matches_ravencalc_intent(txt):
        return None
    cleaned = re.sub(r"https?://\S+", " ", txt or "")
    if _CALCULATOR_NAMED_RE.search(cleaned):
        return "requested"
    if _PLOT_ASK_RE.search(cleaned) and _EXPRESSION_EVIDENCE_RE.search(cleaned):
        return "requested"
    return "inferred"


def _extract_offer_expression(txt: str) -> str:
    cleaned = re.sub(r"https?://\S+", " ", txt or "")
    runs = [m.group(0).strip(" .,;:?!") for m in _MATH_RUN_RE.finditer(cleaned)]
    runs = [r for r in runs if re.search(r"[\d(]|\*\*|\^", r)]
    if runs:
        return _normalize_math_expr(max(runs, key=len))
    call = _FUNCTION_CALL_RE.search(cleaned)
    return _normalize_math_expr(call.group(0)) if call else ""


def ravencalc_offer(user_text: str, *, privacy_mode: str = "standard") -> dict[str, Any] | None:
    """An offer to open the RavenCalc Workbench for an inferred math turn; nothing runs until the user confirms.

    Never made under "offline" (that mode does not offer the Workbench unprompted) and never for a turn
    that already requested the calculator (that turn got the calculator itself).
    """
    if str(privacy_mode or "").strip().lower() == "offline" or ravencalc_intent(user_text) != "inferred":
        return None
    low = (user_text or "").lower()
    expression = _extract_offer_expression(user_text)
    if not expression:
        return None  # nothing to put in the calculator: no offer (no clutter on "explain graph databases")
    asked_for_math = bool(_MATH_VERB_RE.search(low))
    mostly_math = len(re.sub(r"\s", "", expression)) >= 0.4 * len(re.sub(r"[\s?.!,]", "", user_text or ""))
    if not (asked_for_math or mostly_math):
        return None  # "I rated it 5/10" is not a math question
    operation = next((op for word, op in _OFFER_OPERATION_WORDS if word in low), "simplify")
    request: dict[str, Any] = {"operation": operation, "expression": expression}
    if operation in {"differentiate", "integrate", "limit", "series", "solve"}:
        request["variable"] = _infer_variable(expression, None) if expression else "x"
    return {
        "app_id": "ravencalc",
        "kind": "offer",
        "intent": "inferred",
        "title": "RavenCalc Workbench",
        "standalone_href": "/calculate/",
        "request": request,
    }


def _matches_ravencalc_intent(txt: str) -> bool:
    s = (txt or "").strip()
    if not s or _DATE_OR_RESOLUTION_RE.match(s):
        return False
    if _EXPLICIT_CODE_OR_IMAGE_RE.search(s) and not re.search(
        r"\b(?:derivative|integral|solve|simplify|evaluate|factor|expand|ravencalc|plot|graph)\b",
        s,
        re.IGNORECASE,
    ):
        return False
    # Ignore URLs and git SHAs cleanly unless explicit math query exists
    cleaned = re.sub(r"https?://\S+", " ", s)
    return bool(_MATH_INTENT_RE.search(cleaned))


def _exec_ravencalc_compute(args: dict[str, Any]) -> dict[str, Any]:
    raw_op = str(args.get("operation") or args.get("op") or "simplify").strip().lower()
    operation = _RAVEN_OP_ALIASES.get(raw_op, raw_op)
    expr_raw = str(args.get("expression") or args.get("expr") or args.get("content") or "").strip()
    expression = _normalize_math_expr(expr_raw)
    if not expression:
        raise RavenCalcError("expression is required for RavenCalc", [], "ravencalc/request/v1")

    raw_at = args.get("at") if isinstance(args.get("at"), dict) else args.get("subs")
    at_map: dict[str, str] = {}
    if isinstance(raw_at, dict):
        at_map = {str(k).strip(): _normalize_math_expr(str(v)) for k, v in raw_at.items() if str(k).strip()}

    # If evaluate was requested with constant numeric arithmetic and no variable bindings,
    # run exact simplification so numerical constants compute cleanly without validation errors.
    if operation == "evaluate" and not at_map:
        operation = "simplify"
    if operation not in RAVENCALC_OPERATIONS:
        raise RavenCalcError(
            f"unsupported operation {operation!r}",
            ["supported: " + ", ".join(sorted(RAVENCALC_OPERATIONS))],
            "ravencalc/request/v1",
        )

    payload: dict[str, Any] = {
        "schema": "ravencalc/request/v1",
        "operation": operation,
        "expression": expression,
    }
    needed = RAVENCALC_OPERATIONS[operation]
    if "variable" in needed or args.get("variable"):
        payload["variable"] = _infer_variable(expression, str(args.get("variable") or args.get("var") or ""))
    if operation == "differentiate":
        payload["steps"] = bool(args.get("steps", True))
    if operation in {"differentiate", "series"} and args.get("order") is not None:
        try:
            payload["order"] = max(1, min(12, int(args["order"])))
        except (TypeError, ValueError):
            pass
    if operation in {"limit", "series"}:
        payload["point"] = _normalize_math_expr(str(args.get("point", "0")))
    if operation == "limit" and args.get("direction") in {"+", "-", "+-"}:
        payload["direction"] = str(args["direction"])
    if operation in {"integrate", "solve"} and args.get("lower") is not None and args.get("upper") is not None:
        low_s = _normalize_math_expr(str(args["lower"]))
        up_s = _normalize_math_expr(str(args["upper"]))
        if low_s and up_s:
            payload["lower"] = low_s
            payload["upper"] = up_s
    if operation == "evaluate":
        payload["at"] = at_map
        if args.get("digits") is not None:
            try:
                payload["digits"] = max(0, min(200, int(args["digits"])))
            except (TypeError, ValueError):
                pass
    if isinstance(args.get("assume"), dict) and args["assume"]:
        payload["assume"] = args["assume"]

    res = run_request(payload)
    deriv = res.get("derivation")
    ev_lines = [
        f"operation: {res['request']['operation']}",
        f"input_sympy: {res['input']['text']}",
        f"input_latex: {res['input']['latex']}",
        f"result_sympy: {res['result']['text']}",
        f"result_latex: {res['result']['latex']}",
        f"exact: {bool(res.get('exact', True))}",
    ]
    if res.get("approx"):
        ev_lines.append(f"approx_decimal: {res['approx']}")
    chk = res.get("check") or {}
    if chk.get("performed"):
        ev_lines.append(f"verified: {chk.get('passed')} ({chk.get('how', '')})")
    if res.get("note"):
        ev_lines.append(f"note: {res['note']}")
    if isinstance(deriv, dict) and deriv.get("rounds"):
        steps_preview = []
        for r in deriv["rounds"][:3]:
            for st in (r.get("steps") or [])[:12]:
                steps_preview.append(f"Round {r.get('order')}: {st.get('rule')} | {st.get('at')} -> {st.get('gives')}")
        if steps_preview:
            ev_lines.append("derivation_steps:\n" + "\n".join(steps_preview))

    card = {
        "app_id": "ravencalc",
        "kind": "compute",
        "title": f"RavenCalc · {res['request']['operation'].capitalize()}",
        "standalone_href": "/calculate/",
        "request": res["request"],
        "input": res["input"],
        "result": res["result"],
        "exact": bool(res.get("exact", True)),
        "check": chk,
        "note": res.get("note") or "",
        "approx": res.get("approx") or "",
        "assumed": res.get("assumed") or {},
        "derivation": deriv,
        "engine": res.get("engine") or "RavenCalc",
    }
    return {"text": "\n".join(ev_lines), "app_card": card}


def _exec_ravencalc_plot(args: dict[str, Any]) -> dict[str, Any]:
    raw_list: list[str] = []
    if isinstance(args.get("expressions"), list):
        raw_list = [_normalize_math_expr(str(x)) for x in args["expressions"] if str(x or "").strip()]
    elif args.get("expression") or args.get("expr"):
        raw_list = [_normalize_math_expr(str(args.get("expression") or args.get("expr")))]
    if not raw_list:
        raise RavenCalcError("expression is required for RavenCalc plot", [], "ravencalc/plot/v1")

    var_name = _infer_variable(raw_list[0], str(args.get("variable") or args.get("var") or "x"))
    try:
        x_min = float(args.get("x_min", -10.0))
    except (TypeError, ValueError):
        x_min = -10.0
    try:
        x_max = float(args.get("x_max", 10.0))
    except (TypeError, ValueError):
        x_max = 10.0
    if x_min >= x_max:
        x_min, x_max = -10.0, 10.0

    plot_doc = run_plot(
        {
            "schema": "ravencalc/plot/v1",
            "expressions": raw_list,
            "variable": var_name,
            "x_min": x_min,
            "x_max": x_max,
            "samples": 160,
            "include_derivative": bool(args.get("include_derivative", False)),
            **({"assume": args["assume"]} if isinstance(args.get("assume"), dict) and args["assume"] else {}),
        }
    )
    ev_lines = [
        f"plotted_variable: {plot_doc['variable']}",
        f"domain: [{plot_doc['x_min']}, {plot_doc['x_max']}]",
        f"range: [{round(plot_doc['y_min'], 4)}, {round(plot_doc['y_max'], 4)}]",
    ]
    for s in plot_doc.get("series") or []:
        ev_lines.append(
            f"curve {s['label']}: sympy={s['expression']} | latex={s['latex']} "
            f"| y_intercept={s.get('y_intercept')} | approx_zeros={s.get('approx_zeros')}"
        )
    primary = (plot_doc.get("series") or [{}])[0]
    card = {
        "app_id": "ravencalc",
        "kind": "plot",
        "title": f"RavenCalc Graph · {primary.get('expression') or raw_list[0]}",
        "standalone_href": "/calculate/",
        "plot": plot_doc,
        "engine": plot_doc.get("engine") or "RavenCalc",
    }
    return {"text": "\n".join(ev_lines), "app_card": card}


_FIRST_PARTY_APPS: dict[str, FirstPartyAppSpec] = {
    "ravencalc": FirstPartyAppSpec(
        app_id="ravencalc",
        server_id="symon_app_ravencalc",
        display_name="RavenCalc",
        tagline="Exact symbolic math, algebra, calculus steps, and interactive graphing",
        standalone_route="/calculate/",
        network_egress="none",
        tools=(
            {
                "server_id": "symon_app_ravencalc",
                "app_id": "ravencalc",
                "first_party_app": True,
                "network_egress": "none",
                "tool_name": "ravencalc_compute",
                "categories": ["chat", "code"],
                "desc": (
                    "Exact symbolic & deterministic mathematics via RavenCalc (SymPy): "
                    "differentiate (with step-by-step rules), integrate (indefinite/definite), "
                    "solve equations, limit, series, simplify, factor, expand, and evaluate."
                ),
                "args_hint": {
                    "operation": "simplify|evaluate|solve|differentiate|integrate|limit|series|factor|expand",
                    "expression": "SymPy syntax expression e.g. x**3 * sin(x) or x**2 - 5*x + 6",
                    "variable": "x (required for differentiate/integrate/limit/series/solve)",
                    "lower": "optional lower bound for a definite integral e.g. '0' or '-oo'; for solve, the search interval start when no exact method exists",
                    "upper": "optional upper bound e.g. 'pi' or 'oo'; for solve, the search interval end",
                    "point": "optional point for limit/series e.g. '0'",
                    "at": {"x": "optional bindings dict for evaluate"},
                    "steps": True,
                },
            },
            {
                "server_id": "symon_app_ravencalc",
                "app_id": "ravencalc",
                "first_party_app": True,
                "network_egress": "none",
                "tool_name": "ravencalc_plot",
                "categories": ["chat", "code"],
                "desc": (
                    "Compute verified coordinates to render an interactive graph of 1-4 mathematical "
                    "functions f(x) directly inside SymonChat (supports domain [x_min, x_max] and f'(x) derivative curve)."
                ),
                "args_hint": {
                    "expression": "e.g. x**3 - 3*x",
                    "expressions": ["optional array of up to 4 expressions"],
                    "variable": "x",
                    "x_min": -10,
                    "x_max": 10,
                    "include_derivative": False,
                },
            },
        ),
    )
}

_SERVER_TO_EXECUTOR: dict[tuple[str, str], Callable[[dict[str, Any]], dict[str, Any]]] = {
    ("symon_app_ravencalc", "ravencalc_compute"): _exec_ravencalc_compute,
    ("symon_app_ravencalc", "ravencalc_plot"): _exec_ravencalc_plot,
}


def is_first_party_server(server_id: str) -> bool:
    sid = str(server_id or "").strip()
    return any(spec.server_id == sid for spec in _FIRST_PARTY_APPS.values())


def list_first_party_apps() -> list[dict[str, Any]]:
    return [
        {
            "app_id": spec.app_id,
            "server_id": spec.server_id,
            "name": spec.display_name,
            "tagline": spec.tagline,
            "standalone_route": spec.standalone_route,
            "network_egress": spec.network_egress,
            "tools": [
                {"name": t["tool_name"], "description": t["desc"], "args": t["args_hint"]}
                for t in spec.tools
            ],
        }
        for spec in _FIRST_PARTY_APPS.values()
    ]


def select_first_party_tools(
    user_text: str,
    *,
    category: str = "chat",
    privacy_mode: str = "standard",
    force_check: bool = False,
) -> list[dict[str, Any]]:
    """Select native SyMoNeuRaL application tools for this turn.

    A *request* for the calculator selects its tools in every privacy mode, "offline" included. An
    *inferred* math turn selects nothing: `ravencalc_offer` lets the user confirm instead. `force_check`
    is a caller's explicit ask and is honoured outside "offline".
    """
    if ravencalc_intent(user_text) == "requested":
        return list(_FIRST_PARTY_APPS["ravencalc"].tools)
    if str(privacy_mode or "").strip().lower() == "offline":
        return []
    return list(_FIRST_PARTY_APPS["ravencalc"].tools) if force_check else []


def execute_first_party_tool(
    server_id: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a registered first-party app tool deterministically on CPU."""
    sid = str(server_id or "").strip()
    tname = str(tool_name or "").strip()
    handler = _SERVER_TO_EXECUTOR.get((sid, tname))
    if handler is None:
        raise KeyError(f"Unknown first-party app tool: {sid}::{tname}")

    t0 = time.perf_counter()
    now_utc = datetime.now(timezone.utc).isoformat()
    exec_id = f"app_{uuid.uuid4().hex[:12]}"
    try:
        out = handler(dict(arguments or {}))
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        record = {
            "execution_id": exec_id,
            "connector_id": sid,
            "connector_label": "RavenCalc",
            "connector_state": "connected",
            "tool_name": tname,
            "transport": "local_internal",
            "network_egress": "none",
            "read_only": True,
            "verified": True,
            "status": "ok",
            "cache_hit": False,
            "latency_ms": latency_ms,
            "executed_at_utc": now_utc,
        }
        return {
            "ok": True,
            "server_id": sid,
            "tool_name": tname,
            "text": out["text"],
            "app_card": out.get("app_card"),
            "tool_record": record,
            "latency_ms": latency_ms,
            "retrieved_at_utc": now_utc,
        }
    except RavenCalcError as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        detail = "; ".join(exc.detail) if getattr(exc, "detail", None) else str(exc)
        err_msg = f"{exc.message}: {detail}" if detail and detail != exc.message else exc.message
        record = {
            "execution_id": exec_id,
            "connector_id": sid,
            "connector_label": "RavenCalc",
            "connector_state": "connected",
            "tool_name": tname,
            "transport": "local_internal",
            "network_egress": "none",
            "read_only": True,
            "verified": True,
            "status": "error",
            "cache_hit": False,
            "latency_ms": latency_ms,
            "executed_at_utc": now_utc,
        }
        return {
            "ok": False,
            "server_id": sid,
            "tool_name": tname,
            "error": err_msg,
            "text": f"RavenCalc error: {err_msg}",
            "app_card": None,
            "tool_record": record,
            "latency_ms": latency_ms,
            "retrieved_at_utc": now_utc,
        }


def format_first_party_evidence(results: list[dict[str, Any]]) -> str:
    """Format verified first-party app outputs for Symon 27B Phase-2 synthesis."""
    blocks = []
    for r in results:
        sid = r.get("server_id", "")
        tname = r.get("tool_name", "")
        status = "ok" if r.get("ok") else "error"
        body = str(r.get("text") or r.get("error") or "").strip()
        blocks.append(
            f'<first_party_app_evidence app="{r.get("app_id") or "ravencalc"}" server="{sid}" tool="{tname}" status="{status}">\n'
            f"{body}\n"
            f"</first_party_app_evidence>"
        )
    return "\n\n".join(blocks)

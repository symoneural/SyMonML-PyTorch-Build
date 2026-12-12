"""
bridges/mcp-inputs/symon-public-intel/providers_code.py
=========================================================
Coding & engineering keyless public adapters + deterministic CPU offload tools:
  - GitHub public repository & README intelligence
  - Stack Overflow / Stack Exchange public Q&A search
  - PyPI, npm, crates.io, Go module proxy package lookups
  - MDN Web Docs, Debian manpages, PyTorch & NVIDIA CUDA doc index searches
  - OSV & NIST NVD CVE vulnerability databases
  - CPU-offloaded deterministic Python AST syntax/math verifier & JSON validator
"""

from __future__ import annotations

import ast
import json
import math
import operator
import urllib.parse
import urllib.request
from typing import Any

from common import (
    USER_AGENT,
    html_to_clean_text,
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_text,
    utc_now_iso,
)


def github_public_lookup(repo: str = "", query: str = "", include_readme: bool = True) -> dict[str, Any]:
    citations: list[str] = []
    out: dict[str, Any] = {"retrieved_at_utc": utc_now_iso(), "citations": citations}
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    r = (repo or "").strip().strip("/")
    if r and "/" in r:
        owner, name = r.split("/", 1)
        api_u = f"https://api.github.com/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}"
        meta, html_src = safe_fetch_json(api_u, timeout=10.0, headers=headers)
        html_u = str(meta.get("html_url") or f"https://github.com/{owner}/{name}")
        citations.append(html_u)
        out["repository"] = {
            "full_name": meta.get("full_name"),
            "description": sanitize_text(str(meta.get("description") or ""), 300),
            "stars": meta.get("stargazers_count"),
            "forks": meta.get("forks_count"),
            "language": meta.get("language"),
            "license": (meta.get("license") or {}).get("spdx_id"),
            "default_branch": meta.get("default_branch"),
            "pushed_at": meta.get("pushed_at"),
            "url": html_u,
        }
        if include_readme:
            try:
                raw_b, _ct, ru = safe_fetch_bytes(
                    f"https://raw.githubusercontent.com/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}/{urllib.parse.quote(str(meta.get('default_branch') or 'main'))}/README.md",
                    timeout=8.0,
                    max_bytes=200_000,
                )
                out["readme_excerpt"] = sanitize_text(raw_b.decode("utf-8", errors="replace"), 2000)
                citations.append(ru)
            except Exception:
                pass
    elif query.strip():
        su = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
            {"q": query.strip(), "sort": "stars", "per_page": 5}
        )
        data, _ = safe_fetch_json(su, timeout=10.0, headers=headers)
        items = []
        for it in (data.get("items") or [])[:5]:
            hu = str(it.get("html_url") or "")
            items.append(
                {
                    "full_name": it.get("full_name"),
                    "stars": it.get("stargazers_count"),
                    "language": it.get("language"),
                    "license": (it.get("license") or {}).get("spdx_id"),
                    "description": sanitize_text(str(it.get("description") or ""), 240),
                    "url": hu,
                }
            )
            if hu:
                citations.append(hu)
        out["search_results"] = items
    else:
        raise ValueError("Provide repo (owner/name) or query")
    return out


def stackoverflow_search(query: str, tagged: str = "", limit: int = 5) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 5), 10))
    params: dict[str, Any] = {
        "order": "desc",
        "sort": "relevance",
        "q": q,
        "site": "stackoverflow",
        "pagesize": lim,
    }
    if tagged.strip():
        params["tagged"] = tagged.strip()
    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)
    data, _ = safe_fetch_json(url, timeout=10.0)
    questions = []
    citations = []
    for item in (data.get("items") or [])[:lim]:
        link = str(item.get("link") or "")
        questions.append(
            {
                "title": sanitize_text(str(item.get("title") or ""), 200),
                "score": item.get("score"),
                "is_answered": item.get("is_answered"),
                "answer_count": item.get("answer_count"),
                "tags": (item.get("tags") or [])[:6],
                "url": link,
            }
        )
        if link:
            citations.append(link)
    return {
        "source": "StackExchange Public API v2.3 (CC BY-SA 4.0)",
        "query": q,
        "retrieved_at_utc": utc_now_iso(),
        "quota_remaining": data.get("quota_remaining"),
        "results": questions,
        "citations": citations,
    }


def package_registry_lookup(ecosystem: str, package_name: str) -> dict[str, Any]:
    eco = (ecosystem or "pypi").strip().lower()
    pkg = (package_name or "").strip()
    if not pkg:
        raise ValueError("package_name is required")
    if eco == "pypi":
        u = f"https://pypi.org/pypi/{urllib.parse.quote(pkg)}/json"
        data, final_u = safe_fetch_json(u, timeout=10.0)
        info = data.get("info") or {}
        return {
            "ecosystem": "pypi",
            "name": info.get("name"),
            "version": info.get("version"),
            "license": sanitize_text(str(info.get("license") or info.get("license_expression") or ""), 120),
            "requires_python": info.get("requires_python"),
            "summary": sanitize_text(str(info.get("summary") or ""), 300),
            "requires_dist": (info.get("requires_dist") or [])[:12],
            "home_page": info.get("home_page") or (info.get("project_urls") or {}).get("Homepage"),
            "url": info.get("package_url") or final_u,
            "citations": [info.get("package_url") or final_u],
            "retrieved_at_utc": utc_now_iso(),
        }
    if eco == "npm":
        u = f"https://registry.npmjs.org/{urllib.parse.quote(pkg, safe='@/')}/latest"
        data, final_u = safe_fetch_json(u, timeout=10.0)
        return {
            "ecosystem": "npm",
            "name": data.get("name"),
            "version": data.get("version"),
            "license": sanitize_text(str(data.get("license") or ""), 120),
            "description": sanitize_text(str(data.get("description") or ""), 300),
            "dependencies": list((data.get("dependencies") or {}).keys())[:15],
            "url": f"https://www.npmjs.com/package/{pkg}",
            "citations": [f"https://www.npmjs.com/package/{pkg}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }
    if eco in ("crates", "crates.io", "rust"):
        u = f"https://crates.io/api/v1/crates/{urllib.parse.quote(pkg)}"
        data, final_u = safe_fetch_json(u, timeout=10.0)
        cr = data.get("crate") or {}
        return {
            "ecosystem": "crates.io",
            "name": cr.get("name"),
            "newest_version": cr.get("newest_version") or cr.get("max_stable_version"),
            "downloads": cr.get("downloads"),
            "recent_downloads": cr.get("recent_downloads"),
            "description": sanitize_text(str(cr.get("description") or ""), 300),
            "documentation": cr.get("documentation"),
            "repository": cr.get("repository"),
            "url": f"https://crates.io/crates/{cr.get('id') or pkg}",
            "citations": [f"https://crates.io/crates/{cr.get('id') or pkg}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }
    if eco in ("go", "golang"):
        u = f"https://proxy.golang.org/{urllib.parse.quote(pkg, safe='/')}/@latest"
        try:
            data, final_u = safe_fetch_json(u, timeout=10.0)
        except Exception:
            list_u = f"https://proxy.golang.org/{urllib.parse.quote(pkg, safe='/')}/@v/list"
            raw, _ct, final_u = safe_fetch_bytes(list_u, timeout=10.0)
            versions = [ln.strip() for ln in raw.decode("utf-8", errors="replace").splitlines() if ln.strip()]
            data = {"Version": versions[-1] if versions else "", "VersionsSample": versions[-8:]}
        return {
            "ecosystem": "go",
            "module": pkg,
            **data,
            "url": f"https://pkg.go.dev/{pkg}",
            "citations": [f"https://pkg.go.dev/{pkg}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }
    raise ValueError(f"Unsupported ecosystem: {ecosystem!r}. Use pypi, npm, crates.io, or go.")


def docs_engineering_search(query: str, target: str = "mdn") -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    tgt = (target or "mdn").strip().lower()

    if tgt == "mdn":
        u = "https://developer.mozilla.org/api/v1/search?" + urllib.parse.urlencode({"q": q, "locale": "en-US"})
        data, _ = safe_fetch_json(u, timeout=10.0)
        docs = []
        citations = []
        for d in (data.get("documents") or [])[:5]:
            du = f"https://developer.mozilla.org{d.get('mdn_url') or ''}"
            docs.append(
                {
                    "title": d.get("title"),
                    "summary": sanitize_text(str(d.get("summary") or ""), 280),
                    "url": du,
                }
            )
            citations.append(du)
        return {"target": "MDN Web Docs", "results": docs, "citations": citations, "retrieved_at_utc": utc_now_iso()}

    if tgt in ("debian", "linux"):
        u = f"https://manpages.debian.org/jump?q={urllib.parse.quote(q)}"
        raw, _ct, final_u = safe_fetch_bytes(u, timeout=12.0, max_bytes=400_000)
        title, text = html_to_clean_text(raw.decode("utf-8", errors="replace"), 2400)
        return {
            "target": "Debian / Linux Manpages",
            "title": title,
            "text": text,
            "citations": [final_u],
            "retrieved_at_utc": utc_now_iso(),
        }

    if tgt in ("cuda", "nvidia", "pytorch"):
        base_u = (
            "https://docs.nvidia.com/cuda/"
            if tgt in ("cuda", "nvidia")
            else "https://pytorch.org/docs/stable/"
        )
        raw, _ct, final_u = safe_fetch_bytes(base_u, timeout=12.0, max_bytes=500_000)
        title, text = html_to_clean_text(raw.decode("utf-8", errors="replace"), 2400)
        return {
            "target": "NVIDIA CUDA Docs" if tgt in ("cuda", "nvidia") else "PyTorch Stable Docs",
            "title": title,
            "query": q,
            "text": text,
            "citations": [final_u],
            "retrieved_at_utc": utc_now_iso(),
        }

    raise ValueError("target must be one of: mdn, debian, linux, cuda, pytorch")


def cve_security_lookup(cve_or_package: str, ecosystem: str = "") -> dict[str, Any]:
    val = (cve_or_package or "").strip()
    if not val:
        raise ValueError("cve_or_package is required")

    if val.upper().startswith("CVE-"):
        u = "https://services.nvd.nist.gov/rest/json/cves/2.0?" + urllib.parse.urlencode({"cveId": val.upper()})
        data, final_u = safe_fetch_json(u, timeout=12.0)
        vulns = []
        for v in (data.get("vulnerabilities") or [])[:3]:
            cve = v.get("cve") or {}
            descs = [d.get("value") for d in (cve.get("descriptions") or []) if d.get("lang") == "en"]
            vulns.append(
                {
                    "id": cve.get("id"),
                    "published": cve.get("published"),
                    "vulnStatus": cve.get("vulnStatus"),
                    "description": sanitize_text(str(descs[0] if descs else ""), 700),
                }
            )
        return {
            "source": "NIST NVD CVE API v2.0",
            "vulnerabilities": vulns,
            "citations": [f"https://nvd.nist.gov/vuln/detail/{urllib.parse.quote(val.upper())}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }

    if val.upper().startswith("GHSA-"):
        u = f"https://api.osv.dev/v1/vulns/{urllib.parse.quote(val.upper())}"
        data, final_u = safe_fetch_json(u, timeout=10.0)
        return {
            "source": "OSV.dev Vulnerability Database (Apache-2.0 / CC BY 4.0)",
            "id": data.get("id"),
            "summary": sanitize_text(str(data.get("summary") or ""), 300),
            "details": sanitize_text(str(data.get("details") or ""), 900),
            "aliases": data.get("aliases") or [],
            "citations": [f"https://osv.dev/vulnerability/{urllib.parse.quote(val.upper())}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }

    # Query OSV by package name
    eco_map = {"pypi": "PyPI", "npm": "npm", "crates": "crates.io", "crates.io": "crates.io", "go": "Go"}
    eco = eco_map.get((ecosystem or "pypi").strip().lower(), ecosystem or "PyPI")
    body = json.dumps({"package": {"name": val, "ecosystem": eco}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.osv.dev/v1/query",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12.0) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    vulns = [
        {
            "id": v.get("id"),
            "summary": sanitize_text(str(v.get("summary") or ""), 240),
            "modified": v.get("modified"),
        }
        for v in (data.get("vulns") or [])[:8]
    ]
    return {
        "source": "OSV.dev",
        "package": val,
        "ecosystem": eco,
        "vuln_count": len(data.get("vulns") or []),
        "vulns": vulns,
        "citations": [f"https://osv.dev/list?q={urllib.parse.quote(val)}"],
        "retrieved_at_utc": utc_now_iso(),
    }


_MATH_OPS: dict[Any, Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_SAFE_FUNCS: dict[str, Any] = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": lambda x, n=0: round(x, int(n)),
    "min": min,
    "max": max,
    "sin": math.sin,
    "cos": math.cos,
    "floor": math.floor,
    "ceil": math.ceil,
}


def _eval_math_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_math_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in {"pi": math.pi, "e": math.e}:
        return {"pi": math.pi, "e": math.e}[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _MATH_OPS:
        if isinstance(node.op, ast.Pow):
            exp = _eval_math_node(node.right)
            if abs(exp) > 100:
                raise ValueError("Exponent too large")
        return float(_MATH_OPS[type(node.op)](_eval_math_node(node.left), _eval_math_node(node.right)))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _MATH_OPS:
        return float(_MATH_OPS[type(node.op)](_eval_math_node(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_math_node(a) for a in node.args]
        return float(_SAFE_FUNCS[node.func.id](*args))
    raise ValueError(f"Disallowed AST expression: {type(node).__name__}")


def cpu_code_eval_sandbox(mode: str, content: str) -> dict[str, Any]:
    """Deterministic CPU-offloaded syntax validator, AST math evaluator, or JSON/OpenAPI checker."""
    m = (mode or "math").strip().lower()
    raw = str(content or "").strip()
    if not raw:
        raise ValueError("content is required")
    if m == "math":
        tree = ast.parse(raw, mode="eval")
        val = _eval_math_node(tree)
        if val.is_integer() and abs(val) < 1e15:
            out_val: Any = int(val)
        else:
            out_val = round(val, 10)
        return {"mode": "math_ast", "expression": raw, "result": out_val, "cpu_offloaded": True}
    if m == "python_ast":
        try:
            tree = ast.parse(raw, mode="exec")
            funcs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
            classes = [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
            return {
                "mode": "python_ast",
                "valid": True,
                "lines": len(raw.splitlines()),
                "functions": funcs[:20],
                "classes": classes[:20],
                "cpu_offloaded": True,
            }
        except SyntaxError as exc:
            return {
                "mode": "python_ast",
                "valid": False,
                "error": str(exc),
                "lineno": exc.lineno,
                "offset": exc.offset,
                "cpu_offloaded": True,
            }
    if m == "json_validate":
        obj = json.loads(raw)
        is_openapi = isinstance(obj, dict) and ("openapi" in obj or "swagger" in obj)
        paths_cnt = len(obj.get("paths") or {}) if is_openapi and isinstance(obj.get("paths"), dict) else None
        return {
            "mode": "json_validate",
            "valid": True,
            "type": type(obj).__name__,
            "openapi": is_openapi,
            "openapi_paths_count": paths_cnt,
            "cpu_offloaded": True,
        }
    raise ValueError("mode must be one of: math, python_ast, json_validate")

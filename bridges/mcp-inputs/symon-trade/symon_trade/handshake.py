"""The handshake / contract layer — the reason this project exists.

Kalshi's endpoints are *beta and change without notice*; their docs say plainly
that tracking changes is the developer's job. We use the data strategically, so
silently receiving "data B" when our code expects "data A" is the worst failure
mode. This module makes that failure LOUD.

How it works
------------
* A *contract* (``contract.json``) pins, per endpoint: method, path, tag, whether
  auth is required, whether it is a write, and a compact snapshot of its success
  response schema (top-level property names + types + a short hash).
* ``pin_from_spec`` builds a contract from a live OpenAPI document.
* ``diff_contracts`` / ``verify`` compare the pinned contract to the live spec and
  return a structured drift report: endpoints **added**, **removed**, or **changed**
  (auth flipped, write flipped, or response-schema hash changed).
* ``response_problems`` does a cheap *runtime* check: it compares the top-level
  keys of an actual API response against the pinned snapshot, so a renamed or
  dropped field is caught at call time, not after a bad trade.

Workflow: ``pin`` once (review the output) → ``verify`` on every startup / in CI →
when Kalshi changes something, the diff tells you exactly what, you review it, and
re-``pin`` to accept. Nothing is ever silently trusted.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional

CONTRACT_SCHEMA_VERSION = 1
WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


# --- OpenAPI parsing -----------------------------------------------------

def _resolve(schema: Any, spec: dict, depth: int = 0) -> Any:
    """Resolve one layer of ``$ref`` against components/schemas (bounded depth)."""
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema and depth < 4:
        name = str(schema["$ref"]).split("/")[-1]
        target = spec.get("components", {}).get("schemas", {}).get(name)
        if isinstance(target, dict):
            resolved = _resolve(target, spec, depth + 1)
            if isinstance(resolved, dict):
                return {**resolved, "__ref__": name}
    return schema


def _response_snapshot(operation: dict, spec: dict) -> dict:
    """Compact snapshot of the first 2xx JSON response schema."""
    responses = operation.get("responses", {}) or {}
    chosen = None
    for code in sorted(responses):
        if code == "default" or str(code).startswith("2"):
            chosen = responses[code]
            break
    schema = {}
    if isinstance(chosen, dict):
        content = chosen.get("content", {}) or {}
        js = content.get("application/json", {}) or {}
        schema = js.get("schema", {}) or {}
    resolved = _resolve(schema, spec)
    props: dict[str, Optional[str]] = {}
    ref = None
    typ = None
    if isinstance(resolved, dict):
        typ = resolved.get("type")
        ref = resolved.get("__ref__")
        p = resolved.get("properties")
        if isinstance(p, dict):
            props = {
                k: (v.get("type") if isinstance(v, dict) else None)
                for k, v in sorted(p.items())
            }
    sha = hashlib.sha256(
        json.dumps({"type": typ, "props": props}, sort_keys=True).encode()
    ).hexdigest()[:16]
    return {"type": typ, "ref": ref, "properties": props, "sha256": sha}


def _auth_required(operation: dict, spec: dict) -> bool:
    if "security" in operation:
        sec = operation.get("security") or []
        return any(bool(req) for req in sec)
    top = spec.get("security")
    return bool(top) and any(bool(req) for req in top)


def pin_from_spec(spec: dict, *, source_url: str = "") -> dict:
    """Parse a full OpenAPI document into a symon-trade contract dict."""
    endpoints: dict[str, dict] = {}
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method, operation in item.items():
            m = method.upper()
            if m not in {"GET", "POST", "PUT", "DELETE", "PATCH"} or not isinstance(operation, dict):
                continue
            params = operation.get("parameters", []) or []
            query = sorted(
                p.get("name") for p in params
                if isinstance(p, dict) and p.get("in") == "query" and p.get("name")
            )
            path_p = sorted(
                p.get("name") for p in params
                if isinstance(p, dict) and p.get("in") == "path" and p.get("name")
            )
            key = f"{m} {path}"
            endpoints[key] = {
                "operation_id": operation.get("operationId"),
                "tag": (operation.get("tags") or [None])[0],
                "summary": operation.get("summary") or "",
                "auth": _auth_required(operation, spec),
                "write": m in WRITE_METHODS,
                "deprecated": bool(operation.get("deprecated")),
                "query_params": query,
                "path_params": path_p,
                "request_body": "requestBody" in operation,
                "response": _response_snapshot(operation, spec),
            }
    info = spec.get("info", {}) or {}
    servers = [s.get("url") for s in (spec.get("servers") or []) if isinstance(s, dict)]
    schemes = sorted((spec.get("components", {}) or {}).get("securitySchemes", {}).keys())
    spec_sha = hashlib.sha256(
        json.dumps(spec, sort_keys=True, default=str).encode()
    ).hexdigest()
    return {
        "contract_schema_version": CONTRACT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_url": source_url,
        "spec_version": info.get("version"),
        "spec_title": info.get("title"),
        "spec_sha256": spec_sha,
        "servers": servers,
        "security_schemes": schemes,
        "endpoint_count": len(endpoints),
        "endpoints": endpoints,
    }


# --- Diffing / verification ---------------------------------------------

def diff_contracts(pinned: dict, live: dict) -> dict:
    """Compare a pinned contract against a freshly-pinned ``live`` one."""
    old = pinned.get("endpoints", {}) or {}
    new = live.get("endpoints", {}) or {}
    old_keys, new_keys = set(old), set(new)

    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)
    changed: list[dict] = []
    for key in sorted(old_keys & new_keys):
        o, n = old[key], new[key]
        reasons = []
        if o.get("auth") != n.get("auth"):
            reasons.append(f"auth {o.get('auth')}->{n.get('auth')}")
        if o.get("write") != n.get("write"):
            reasons.append(f"write {o.get('write')}->{n.get('write')}")
        o_sha = (o.get("response") or {}).get("sha256")
        n_sha = (n.get("response") or {}).get("sha256")
        if o_sha and n_sha and o_sha != n_sha:
            o_props = set((o.get("response") or {}).get("properties", {}))
            n_props = set((n.get("response") or {}).get("properties", {}))
            reasons.append(
                "response schema changed"
                + (f" +{sorted(n_props - o_props)}" if n_props - o_props else "")
                + (f" -{sorted(o_props - n_props)}" if o_props - n_props else "")
            )
        if set(o.get("query_params", [])) != set(n.get("query_params", [])):
            reasons.append("query params changed")
        if reasons:
            changed.append({"endpoint": key, "reasons": reasons})

    spec_changed = pinned.get("spec_version") != live.get("spec_version")
    ok = not (added or removed or changed or spec_changed)
    return {
        "ok": ok,
        "pinned_spec_version": pinned.get("spec_version"),
        "live_spec_version": live.get("spec_version"),
        "spec_version_changed": spec_changed,
        "added": added,
        "removed": removed,
        "changed": changed,
        "summary": (
            "contract matches live spec"
            if ok else
            f"DRIFT: +{len(added)} -{len(removed)} ~{len(changed)}"
            + (" spec-version changed" if spec_changed else "")
        ),
    }


def verify(pinned: dict, spec: dict, *, source_url: str = "") -> dict:
    """Pin the live ``spec`` and diff it against the ``pinned`` contract."""
    return diff_contracts(pinned, pin_from_spec(spec, source_url=source_url))


# --- Runtime response validation ----------------------------------------

def response_problems(contract: dict, method: str, path_template: str, payload: Any) -> list[str]:
    """Cheap per-call drift check: compare a live response's top-level keys to the pin.

    Returns a list of human-readable problems (empty == consistent). Only runs when
    the endpoint is pinned WITH a response snapshot that has properties.
    """
    entry = (contract.get("endpoints", {}) or {}).get(f"{method.upper()} {path_template}")
    if not entry:
        return []
    snap = entry.get("response") or {}
    expected = snap.get("properties") or {}
    if not expected:
        return []
    if not isinstance(payload, dict):
        # Many Kalshi responses are objects; a bare list/scalar where an object was
        # pinned is itself a drift signal.
        if snap.get("type") in (None, "object"):
            return [f"expected an object with keys {sorted(expected)}, got {type(payload).__name__}"]
        return []
    got = set(payload)
    exp = set(expected)
    problems = []
    missing = exp - got
    unexpected = got - exp
    if missing:
        problems.append(f"pinned fields missing from response: {sorted(missing)}")
    if unexpected:
        problems.append(f"unpinned fields present in response (possible rename/new): {sorted(unexpected)}")
    return problems


# --- IO ------------------------------------------------------------------

def load_contract(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_contract(path: str, contract: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(contract, fh, indent=2, sort_keys=False)
        fh.write("\n")

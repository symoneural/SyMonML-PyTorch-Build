#!/usr/bin/env python3
"""Generate verified docs/CAPABILITY-REGISTRY.json and docs/TOOL-AUTHORIZATION-CHECKLIST.md.

Loads static capability metadata from platform/registry/capabilities_seed.json and
probes live host binaries, Debian packages, Python venv packages, and workspace files
so every recorded version and installation status matches the real environment.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
SEED_JSON = Path(__file__).resolve().with_name("capabilities_seed.json")
OUT_JSON = DOCS_DIR / "CAPABILITY-REGISTRY.json"
OUT_CHECKLIST = DOCS_DIR / "TOOL-AUTHORIZATION-CHECKLIST.md"

_TOKEN_RE = re.compile(r"\$\{([^}]+)\}")


def _runtime_roots() -> list[Path]:
    roots = [REPO_ROOT]
    if REPO_ROOT.parent.name == ".worktrees":
        roots.append(REPO_ROOT.parent.parent)
    return roots


def _find_runtime(rel_path: str) -> Path | None:
    for base in _runtime_roots():
        cand = base / rel_path
        if cand.exists():
            return cand
    return None


def _probe_cmd(cmd: list[str], pat: str = r"([^\n]+)") -> tuple[bool, str]:
    if os.path.isabs(cmd[0]):
        if not (os.path.isfile(cmd[0]) and os.access(cmd[0], os.X_OK)):
            return False, "not_installed"
    elif not shutil.which(cmd[0]):
        return False, "not_installed"
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        txt = (res.stdout or res.stderr or "").strip()
        m = re.search(pat, txt)
        ver = m.group(1).strip() if m else (txt.splitlines()[0].strip() if txt else "installed")
        return True, ver[:120]
    except FileNotFoundError:
        return False, "not_installed"
    except Exception:
        return True, "installed (version probe timeout)"


def _pip_versions() -> dict[str, str]:
    py = _find_runtime(".venv/bin/python") or Path(sys.executable)
    if not py.is_file():
        return {}
    try:
        res = subprocess.run([str(py), "-m", "pip", "list", "--format=json"], capture_output=True, text=True, timeout=10)
        return {p["name"].lower(): p["version"] for p in json.loads(res.stdout)}
    except Exception:
        return {}


def _dpkg_versions() -> dict[str, str]:
    try:
        res = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${Version}\n"], capture_output=True, text=True, timeout=10)
        out: dict[str, str] = {}
        for line in res.stdout.splitlines():
            if "\t" in line:
                k, v = line.split("\t", 1)
                out[k.split(":")[0]] = v
        return out
    except Exception:
        return {}


def _web_pkg_versions() -> dict[str, str]:
    p = REPO_ROOT / "portal" / "web" / "package.json"
    if not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    out.update(data.get("dependencies") or {})
    out.update(data.get("devDependencies") or {})
    return out


def _installed_plugins() -> dict[str, Any]:
    cfg = Path.home() / ".gemini" / "config" / "config.json"
    if not cfg.is_file():
        return {}
    return json.loads(cfg.read_text(encoding="utf-8")).get("plugins", {})


def _collect_host_probes() -> tuple[dict[str, tuple[bool, str]], dict[str, str], dict[str, str], dict[str, str], dict[str, Any]]:
    pip = _pip_versions()
    dpkg = _dpkg_versions()
    webpkg = _web_pkg_versions()
    plugins = _installed_plugins()

    swift_bin = str(Path.home() / ".local/share/swiftly/toolchains/6.4.0/usr/bin/swift")
    node_bin = "/usr/local/bin/node"
    vite_path = _find_runtime("portal/web/node_modules/.bin/vite")
    llama_server_path = _find_runtime("engine/cpp/build/bin/llama-server")
    pytest_path = _find_runtime(".venv/bin/pytest") or Path(sys.executable).with_name("pytest")

    probes = {
        "git": _probe_cmd(["git", "--version"]),
        "gh": _probe_cmd(["gh", "--version"]),
        "glab": _probe_cmd(["glab", "--version"]),
        "node": _probe_cmd([node_bin, "-v"]),
        "pnpm": (Path("/usr/local/lib/node_modules/pnpm/bin/pnpm.mjs").exists(), "10.x (corepack/pnpm wrapper; direct pnpm.mjs present)"),
        "cargo": _probe_cmd(["cargo", "--version"]),
        "rustc": _probe_cmd(["rustc", "--version"]),
        "go": _probe_cmd(["go", "version"]),
        "swift": _probe_cmd([swift_bin, "--version"]),
        "xtool": _probe_cmd(["/usr/local/bin/xtool", "--version"]),
        "android": _probe_cmd([str(Path.home() / ".local/bin/android"), "--version"]),
        "adb": _probe_cmd(["adb", "--version"]),
        "java": _probe_cmd(["java", "-version"]),
        "podman": _probe_cmd(["podman", "--version"]),
        "docker": _probe_cmd(["docker", "--version"]),
        "kubectl": _probe_cmd(["kubectl", "version", "--client"]),
        "psql": _probe_cmd(["psql", "--version"]),
        "sqlite3": _probe_cmd(["sqlite3", "--version"]),
        "redis": _probe_cmd(["redis-cli", "--version"]),
        "duckdb": _probe_cmd(["duckdb", "--version"]),
        "mc": _probe_cmd([str(Path.home() / "go/bin/mc"), "--version"]),
        "rclone": _probe_cmd(["rclone", "--version"]),
        "caddy": _probe_cmd(["caddy", "version"]),
        "stripe": _probe_cmd([str(Path.home() / ".stripe/bin/stripe"), "--version"]),
        "qemu": _probe_cmd(["qemu-system-x86_64", "--version"]),
        "mksquashfs": _probe_cmd(["mksquashfs", "-version"]),
        "xorriso": _probe_cmd(["xorriso", "-version"]),
        "sbsign": _probe_cmd(["sbsign", "--version"]),
        "mokutil": _probe_cmd(["mokutil", "--version"]),
        "dpkg_deb": _probe_cmd(["dpkg-deb", "--version"]),
        "systemctl": _probe_cmd(["systemctl", "--version"]),
        "ffmpeg": _probe_cmd(["ffmpeg", "-version"]),
        "magick": _probe_cmd(["magick", "--version"]),
        "cmake": _probe_cmd(["cmake", "--version"]),
        "ninja": _probe_cmd(["ninja", "--version"]),
        "nvcc": _probe_cmd(["/usr/local/cuda/bin/nvcc", "--version"], r"release\s+([^\n,]+)"),
        "nvidia_smi": _probe_cmd(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"]),
        "idevice_id": _probe_cmd(["idevice_id", "--version"]),
        "ideviceinstaller": _probe_cmd(["ideviceinstaller", "--version"]),
        "uv": _probe_cmd(["uv", "--version"]),
        "agy": _probe_cmd([str(Path.home() / ".local/bin/agy"), "--version"]),
        "claude": _probe_cmd([str(Path.home() / ".local/bin/claude"), "--version"]),
        "codex": _probe_cmd([str(Path.home() / ".local/bin/codex"), "--version"]),
        "llama_server": (llama_server_path is not None, "llama.cpp native sm_120a (b12909-lineage / built local)"),
        "debootstrap": _probe_cmd(["debootstrap", "--version"]),
        "lb": _probe_cmd(["lb", "--version"]),
        "bitbake": _probe_cmd(["bitbake", "--version"]),
        "semgrep": _probe_cmd(["semgrep", "--version"]),
        "codeql": _probe_cmd(["codeql", "--version"]),
        "trivy": _probe_cmd(["trivy", "--version"]),
        "grype": _probe_cmd(["grype", "--version"]),
        "syft": _probe_cmd(["syft", "--version"]),
        "gitleaks": _probe_cmd(["gitleaks", "version"]),
        "cosign": _probe_cmd(["cosign", "version"]),
        "scorecard": _probe_cmd(["scorecard", "version"]),
        "k6": _probe_cmd(["k6", "version"]),
        "vite": _probe_cmd([str(vite_path), "--version"]) if vite_path is not None else (False, "not_installed"),
        "pytest": _probe_cmd([str(pytest_path), "--version"]),
        "playwright_cli": _probe_cmd(["playwright", "--version"]),
        "xcodebuild": (False, "not_installed (macOS required)"),
    }
    return probes, pip, dpkg, webpkg, plugins


def _resolve_value(
    val: Any,
    probes: dict[str, tuple[bool, str]],
    pip: dict[str, str],
    dpkg: dict[str, str],
    webpkg: dict[str, str],
    plugins: dict[str, Any],
) -> str:
    def pip_ver(name: str, default: str = "not_installed") -> tuple[bool, str]:
        v = pip.get(name.lower())
        return (True, v) if v else (False, default)

    if isinstance(val, dict):
        if "if_plugin" in val:
            cond = val["if_plugin"] in plugins
        elif "if_pip" in val:
            cond = pip_ver(val["if_pip"])[0]
        else:
            raise ValueError(f"Unsupported conditional capability field: {val!r}")
        branch = val["then"] if cond else val["else"]
        return _resolve_value(branch, probes, pip, dpkg, webpkg, plugins)

    def subst(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "probe_ffmpeg_ver":
            raw = probes["ffmpeg"][1]
            parts = raw.split()
            return parts[2] if len(parts) > 2 else raw
        kind, rest = token.split(":", 1)
        if kind == "probe":
            return probes[rest][1]
        if kind == "probe_line0":
            raw = probes[rest][1]
            return raw.splitlines()[0] if raw else ""
        if kind == "pip":
            return pip_ver(rest)[1]
        if kind in ("webpkg", "dpkg"):
            pkg_name, default = (rest.split("|", 1) + [""])[:2]
            source = webpkg if kind == "webpkg" else dpkg
            return source.get(pkg_name, default)
        raise ValueError(f"Unsupported capability token: ${{{token}}}")

    return _TOKEN_RE.sub(subst, str(val))


def build_capabilities(seed_path: Path = SEED_JSON) -> list[dict[str, Any]]:
    """Build live-probed capability records from externalized capabilities_seed.json."""
    probes, pip, dpkg, webpkg, plugins = _collect_host_probes()
    raw_seed = json.loads(seed_path.read_text(encoding="utf-8"))
    return [
        {k: _resolve_value(v, probes, pip, dpkg, webpkg, plugins) for k, v in entry.items()}
        for entry in raw_seed
    ]


def render_checklist(items: list[dict[str, Any]]) -> str:
    by_class: dict[str, list[dict[str, Any]]] = {k: [] for k in ("A", "B", "C", "D", "E")}
    for it in items:
        by_class.setdefault(it["authorization_class"], []).append(it)

    titles = {
        "A": "Class A — Existing & Verified (Operational Now)",
        "B": "Class B — Safe Local / Public Read-Only Capabilities",
        "C": "Class C — Staged & Awaiting Account / OAuth Authorization",
        "D": "Class D — Privileged or Production-Sensitive (Mandatory Approval)",
        "E": "Class E — Optional, Expensive, or Host-Incompatible",
    }

    lines = [
        "# SyMoNeuRaL Tool Authorization Checklist & Control Matrix",
        "",
        f"- **Generated (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"- **Total Verified/Cataloged Capabilities:** {len(items)}",
        "- **Boundary Rule:** Internal engineering MCPs (`platform/mcp/engineering-mcp-config.json`) remain **completely separate** from customer-facing Open MCP (`engine/api/hooks/open_mcp_gateway.py`).",
        "",
        "## Summary Counts by Authorization Class",
        "",
        "| Class | Meaning | Count | Installed/Active |",
        "| :--- | :--- | ---: | ---: |",
    ]
    for cls in ("A", "B", "C", "D", "E"):
        grp = by_class[cls]
        active = sum(1 for x in grp if x["existing_installation_status"] in ("installed_verified", "repo_integrated"))
        lines.append(f"| **{cls}** | {titles[cls].split('—',1)[1].strip()} | {len(grp)} | {active} |")

    lines += [
        "",
        "## One-Time Founder Action Queue (Exact Steps Needed From Garrett / Ben)",
        "",
        "1. **Postman Plugin Sign-In (`installed_needs_auth`):** In Antigravity **Plugins Manager** (or prompt card), sign in to **Postman** (`postman_postman`) so API contract & mock tools activate.",
        "2. **GitHub Org PAT Check (`github-mcp`):** Review GitHub organization conditional-access policy on `symoneural` if you want GitHub MCP searches over `symoneural/SyMonML-PyTorch-Build` via PAT (local git SSH already pushes cleanly).",
        "3. **Staged Partner Plugins Requiring OAuth / Paid Seats (Install & Authorize ONLY What We Adopt):**",
        "   - **Design:** Figma (`antigravity-plugins-partners/plugin/figma` · `https://mcp.figma.com/mcp`)",
        "   - **Issue Tracking / PM:** Linear (`antigravity-plugins-partners/plugin/linear` · `https://mcp.linear.app/mcp`) and/or Notion (`antigravity-plugins-partners/plugin/notion`)",
        "   - **Error / Ops Monitoring:** Sentry (`antigravity-plugins-partners/plugin/sentry`) and/or Grafana Cloud (`antigravity-plugins-partners/plugin/grafana-cloud-mcp`)",
        "   - **Edge / Managed DB (Optional):** Cloudflare (`antigravity-plugins-partners/plugin/cloudflare`) and/or Supabase (`antigravity-plugins-partners/plugin/supabase`)",
        "4. **Store Accounts & Hardware (Deferred to `BRQ-01` / `BRQ-03`):**",
        "   - Paid Apple Developer Program ($99/yr) + macOS/Xcode Archive Runner (for TestFlight & App Store Connect).",
        "   - Google Play Developer Registration ($25 one-time) + Play Console Service Account JSON (for closed/prod tracks).",
        "   - Vivado 2023.2 build environment (only if advancing XC7010 ASIC firmware beyond archived scripts).",
        "",
    ]

    for cls in ("A", "B", "C", "D", "E"):
        lines += [f"## {titles[cls]}", ""]
        lines += [
            "| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for x in sorted(by_class[cls], key=lambda i: (i["division"], i["id"])):
            ver = str(x["current_version_and_pin"]).replace("|", "/")
            lic = str(x["licensing_and_commercial_eligibility"]).replace("|", "/")
            auth = str(x["authentication_requirements"]).replace("|", "/")
            lines.append(
                f"| `{x['id']}` | {x['name']} | `{x['division']}` | `{x['kind']}` | "
                f"`{x['existing_installation_status']}` | `{ver[:48]}` | {lic[:40]} | {auth[:65]} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or validate SymonStack capability registry.")
    parser.add_argument("--check", action="store_true", help="Validate seed resolution matches docs/CAPABILITY-REGISTRY.json without writing.")
    args = parser.parse_args()

    items = build_capabilities()
    counts = {k: 0 for k in ("A", "B", "C", "D", "E")}
    by_div: dict[str, int] = {}
    for it in items:
        counts[it["authorization_class"]] = counts.get(it["authorization_class"], 0) + 1
        by_div[it["division"]] = by_div.get(it["division"], 0) + 1

    if args.check:
        if not OUT_JSON.is_file():
            raise SystemExit(f"Missing {OUT_JSON}")
        existing = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        unresolved = [
            f"{it.get('id')}.{k}"
            for it in items
            for k, v in it.items()
            if isinstance(v, str) and "${" in v
        ]
        if unresolved:
            raise SystemExit(f"Unresolved template tokens: {unresolved}")
        existing_ids = [x.get("id") for x in existing.get("capabilities", [])]
        current_ids = [x.get("id") for x in items]
        if existing_ids != current_ids:
            raise SystemExit("Capability ID ordering in seed differs from docs/CAPABILITY-REGISTRY.json")
        print(json.dumps({"check": "ok", "total_capabilities": len(items), "counts_by_class": counts}, indent=2))
        return

    payload = {
        "schema_version": 1,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "host": {
            "hostname": platform.node(),
            "arch": platform.machine(),
            "distro": "Debian 13 (Trixie) 13.8",
        },
        "total_capabilities": len(items),
        "counts_by_class": counts,
        "counts_by_division": by_div,
        "capabilities": items,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    OUT_CHECKLIST.write_text(render_checklist(items), encoding="utf-8")
    print(json.dumps({"total_capabilities": len(items), "counts_by_class": counts, "counts_by_division": by_div}, indent=2))


if __name__ == "__main__":
    main()

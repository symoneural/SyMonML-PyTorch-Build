#!/usr/bin/env python3
"""Non-destructive SymonStack Engineering Platform preflight verification tool.

Checks capabilities, JSON/YAML agent & skill validity, SymonCloud threshold & catalog health,
signed mobile packaging, GPU/runtime status, and Open MCP separation without mutating production.
Optionally writes live verified output to docs/ENGINEERING-PREFLIGHT.md (--write-doc).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
VALID_AGENT_TOOLS = {"read_file", "edit_file", "write_file", "run_command", "search_web"}
SECRET_PLACEHOLDER_PAT = re.compile(r"(github_pat_|sk_live_|sk_test_|rk_live_|BEGIN RSA PRIVATE KEY|BEGIN EC PRIVATE KEY)")


def _parse_frontmatter(md_path: Path) -> tuple[dict[str, Any], list[str]]:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, ["missing YAML frontmatter delimiter"]
    try:
        end = lines.index("---", 1)
    except ValueError:
        return {}, ["unterminated YAML frontmatter"]
    fm_lines = lines[1:end]
    data: dict[str, Any] = {}
    cur_list_key: str | None = None
    for raw in fm_lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if raw.startswith("  - ") or raw.startswith("- "):
            if cur_list_key is not None:
                data.setdefault(cur_list_key, []).append(s.lstrip("- ").strip())
            continue
        if ":" in raw:
            k, v = raw.split(":", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if v in ("", ">-"):
                data[k] = "" if v == ">-" else []
                cur_list_key = k if v == "" else None
            else:
                cur_list_key = None
                if v == "true":
                    data[k] = True
                elif v == "false":
                    data[k] = False
                else:
                    data[k] = v
    return data, []


def run_preflight(quick: bool = False) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, detail: str, category: str = "platform", warning: bool = False) -> None:
        checks.append({
            "id": cid,
            "category": category,
            "status": "pass" if ok else ("warn" if warning else "fail"),
            "detail": detail,
        })

    # 1. Core JSON artifacts valid & complete
    cap_path = REPO_ROOT / "docs" / "CAPABILITY-REGISTRY.json"
    cap_data: dict[str, Any] = {}
    if cap_path.is_file():
        cap_data = json.loads(cap_path.read_text(encoding="utf-8"))
        n_caps = len(cap_data.get("capabilities", []))
        add("capability_registry", n_caps >= 100, f"{n_caps} capabilities across {len(cap_data.get('counts_by_division', {}))} divisions")
    else:
        add("capability_registry", False, "docs/CAPABILITY-REGISTRY.json missing")

    for rel in (
        "platform/mcp/engineering-mcp-config.json",
        "platform/factory/component-registry.json",
        "platform/factory/archetypes.json",
        "platform/factory/pilot-benchmarks.json",
        "platform/mobile/apple-appstore-checklist.json",
        "platform/mobile/google-play-checklist.json",
    ):
        p = REPO_ROOT / rel
        if p.is_file():
            raw = p.read_text(encoding="utf-8")
            json.loads(raw)
            has_secret = bool(SECRET_PLACEHOLDER_PAT.search(raw))
            add(f"json_{p.stem}", not has_secret, f"{rel} valid JSON, secret_leak={has_secret}")
        else:
            add(f"json_{p.stem}", False, f"Missing {rel}")

    # 2. Validate 23 custom agents
    agent_dir = REPO_ROOT / "platform" / "agents"
    agent_files = sorted(agent_dir.glob("*.md")) if agent_dir.is_dir() else []
    bad_agents: list[str] = []
    for af in agent_files:
        fm, errs = _parse_frontmatter(af)
        tools = set(fm.get("tools") or []) if isinstance(fm.get("tools"), list) else set()
        if errs or not fm.get("name") or fm.get("subagent") is not True or not tools.issubset(VALID_AGENT_TOOLS) or not tools:
            bad_agents.append(f"{af.name}({errs or 'invalid tools/subagent'})")
    add("custom_agents", len(agent_files) >= 23 and not bad_agents, f"{len(agent_files)} agents validated; invalid={bad_agents}")

    # 3. Validate 20+ lifecycle skills
    skill_dir = REPO_ROOT / "platform" / "skills"
    skill_files = sorted(skill_dir.glob("*/SKILL.md")) if skill_dir.is_dir() else []
    bad_skills = [sf.parent.name for sf in skill_files if not _parse_frontmatter(sf)[0].get("name")]
    add("lifecycle_skills", len(skill_files) >= 20 and not bad_skills, f"{len(skill_files)} skills validated; invalid={bad_skills}")

    # 4. Internal vs Customer MCP strict separation
    eng_mcp = json.loads((REPO_ROOT / "platform" / "mcp" / "engineering-mcp-config.json").read_text(encoding="utf-8"))
    add(
        "mcp_separation",
        "symon_public_intel" not in (eng_mcp.get("mcpServers") or {}) and (REPO_ROOT / "engine" / "api" / "hooks" / "open_mcp_gateway.py").is_file(),
        "Internal platform/mcp/ strictly separated from customer engine/api/hooks/open_mcp_gateway.py",
    )

    # 5. SymonCloud disk threshold guard + catalog
    guard = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "symoncloud_storage.sh"), "guard"],
        capture_output=True, text=True,
    )
    add("symoncloud_disk_guard", guard.returncode == 0, (guard.stdout or guard.stderr).strip().splitlines()[-1] if (guard.stdout or guard.stderr) else f"rc={guard.returncode}")

    cat_cache = Path("/home/google/SymonBuilds/.symoncloud-catalog.json")
    if cat_cache.is_file():
        cd = json.loads(cat_cache.read_text(encoding="utf-8"))
        add("symoncloud_catalog", len(cd.get("artifacts", [])) >= 5, f"{len(cd.get('artifacts', []))} cataloged artifacts (updated={cd.get('updated_utc','')})")
    else:
        add("symoncloud_catalog", False, "SymonBuilds/.symoncloud-catalog.json not found", warning=True)

    # 6. Toolchains & runtimes (worktree-aware for gitignored .venv / C++ binary)
    runtime_roots = [REPO_ROOT]
    if REPO_ROOT.parent.name == ".worktrees":
        runtime_roots.append(REPO_ROOT.parent.parent)
    runtime_roots.append(Path("/home/google/SymonStack"))

    def _find_runtime(rel_path: str) -> str | None:
        for base in runtime_roots:
            cand = base / rel_path
            if cand.exists():
                return str(cand)
        return None

    swift_bin = shutil.which("swift", path=f"{Path.home()}/.local/share/swiftly/toolchains/6.4.0/usr/bin:{os.environ.get('PATH','')}")
    toolchains = {
        "git": shutil.which("git"),
        "python_venv": _find_runtime(".venv/bin/python"),
        "node": shutil.which("node"),
        "cargo": shutil.which("cargo"),
        "swift_6_4": swift_bin,
        "xtool": shutil.which("xtool", path="/usr/local/bin"),
        "android": shutil.which("android", path=f"{Path.home()}/.local/bin"),
        "podman": shutil.which("podman"),
        "qemu": shutil.which("qemu-system-x86_64"),
        "rclone": shutil.which("rclone"),
        "nvcc": "/usr/local/cuda/bin/nvcc" if Path("/usr/local/cuda/bin/nvcc").exists() else None,
        "llama_server": _find_runtime("engine/cpp/build/bin/llama-server"),
    }
    missing_tc = [k for k, v in toolchains.items() if not v]
    add("core_toolchains", not missing_tc, f"All 12 core toolchains present" if not missing_tc else f"Missing: {missing_tc}")

    # 7. GPU & Live Health (read-only)
    if not quick:
        try:
            nvsmi = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,temperature.gpu", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5,
            )
            add("gpu_hardware", nvsmi.returncode == 0, nvsmi.stdout.strip())
        except Exception as exc:
            add("gpu_hardware", False, str(exc), warning=True)

        try:
            with urllib.request.urlopen("https://symoneural.com/health", timeout=5) as r:
                h = json.loads(r.read().decode("utf-8"))
                add("live_prod_health", h.get("status") == "ok" and h.get("inference_ready") is True,
                    f"status={h.get('status')} inference_ready={h.get('inference_ready')} ctx={h.get('context_window')}")
        except Exception as exc:
            add("live_prod_health", False, f"https://symoneural.com/health unreachable: {exc}", warning=True)

        # Signed iOS portfolio artifacts
        signed = sorted(p.name for p in Path("/home/google/SymonBuilds/signed").glob("*.ipa")) if Path("/home/google/SymonBuilds/signed").is_dir() else []
        add("signed_ios_ipas", len(signed) >= 3, f"Staged: {signed}")

    failed = [c for c in checks if c["status"] == "fail"]
    return {
        "ok": len(failed) == 0,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["status"] == "pass"),
        "warnings": sum(1 for c in checks if c["status"] == "warn"),
        "failed": len(failed),
        "checks": checks,
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = [
        "# SymonStack Engineering Platform Preflight Report",
        "",
        f"- **Generated (UTC):** {res['generated_utc']}",
        f"- **Command:** `.venv/bin/python scripts/engineering_preflight.py` (`make eng-preflight`)",
        f"- **Overall Result:** `{'PASS' if res['ok'] else 'FAIL'}` ({res['passed']} passed · {res['warnings']} warnings · {res['failed']} failed)",
        "",
        "| Check ID | Status | Verified Output |",
        "| :--- | :--- | :--- |",
    ]
    for c in res["checks"]:
        lines.append(f"| `{c['id']}` | **{c['status'].upper()}** | {str(c['detail']).replace('|', '/')} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="SymonStack non-destructive engineering preflight")
    ap.add_argument("--json", action="store_true", help="Output JSON report")
    ap.add_argument("--quick", action="store_true", help="Skip live HTTP/GPU subprocess checks")
    ap.add_argument("--write-doc", action="store_true", help="Write docs/ENGINEERING-PREFLIGHT.md")
    args = ap.parse_args()

    res = run_preflight(quick=args.quick)
    if args.write_doc:
        (REPO_ROOT / "docs" / "ENGINEERING-PREFLIGHT.md").write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(render_markdown(res))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

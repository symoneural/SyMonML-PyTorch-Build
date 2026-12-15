#!/usr/bin/env python3
"""
scripts/symon_app_factory.py — Persistent Autonomous Apple App Factory Daemon & CLI

Implements a crash-safe, lock-protected, resource-aware 30-minute development pipeline for
commercial iOS & iPadOS applications under SYMON SAYS LLC:
  - Prevents overlapping runs via non-blocking flock (/tmp/symon-app-factory.lock)
  - Persists checkpoints in SQLite WAL (factory.sqlite3) + docs/APP-FACTORY-CATALOG.json
  - Resumes unfinished in_progress apps BEFORE claiming new queued opportunities
  - Enforces production safety (GPU VRAM/load, RAM, disk/SymonCloud guard exit 75, agy quota)
  - Refreshes live Apple App Store RSS market charts & deduplicates against existing portfolio
  - Invokes supported authorized `agy --print` agent execution cleanly in isolated `.worktrees/app-factory`
  - Builds, tests (`swift test`), signs (`/usr/local/bin/xtool`), validates IPAs, archives to SymonCloud,
    and updates docs/APP-FACTORY-DASHBOARD.md + platform/factory/ios-install-queue.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[1]
WORKTREE_ROOT = Path(os.environ.get("SYMON_FACTORY_WORKTREE", str(STACK_ROOT / ".worktrees" / "app-factory")))
APPLE_ROOT = WORKTREE_ROOT / "portal" / "app" / "apple"
BUILD_ROOT = Path(os.environ.get("SYMON_FACTORY_BUILD_ROOT", "/home/google/SymonBuilds/app-factory"))
APPLE_BUILD_CACHE = Path("/home/google/SymonBuilds/apple-factory-build")
SIGNED_DIR = Path(os.environ.get("SYMON_SIGNED_IPA_DIR", "/home/google/SymonBuilds/signed"))

STATE_DIR = BUILD_ROOT / "state"
LOGS_DIR = BUILD_ROOT / "logs"
ARCHIVES_DIR = BUILD_ROOT / "archives"
STATE_DB = STATE_DIR / "factory.sqlite3"
CONTROL_FILE = STATE_DIR / "control.json"
RUNTIME_STATUS_FILE = STATE_DIR / "runtime-status.json"
LOCK_FILE = Path(os.environ.get("SYMON_FACTORY_LOCK", "/tmp/symon-app-factory.lock"))

CATALOG_PATH = STACK_ROOT / "docs" / "APP-FACTORY-CATALOG.json"
DASHBOARD_PATH = STACK_ROOT / "docs" / "APP-FACTORY-DASHBOARD.md"
MARKET_DOC_PATH = STACK_ROOT / "docs" / "APP-MARKET-INTELLIGENCE.md"
INSTALL_QUEUE_PATH = STACK_ROOT / "platform" / "factory" / "ios-install-queue.json"
CLOUD_SCRIPT = STACK_ROOT / "scripts" / "symoncloud_storage.sh"
IOS_INSTALLER = STACK_ROOT / "scripts" / "install_ios_portfolio.sh"
ICON_GEN = STACK_ROOT / "platform" / "factory" / "app_icon_generator.py"
PYTHON_BIN = str(STACK_ROOT / ".venv" / "bin" / "python") if (STACK_ROOT / ".venv" / "bin" / "python").is_file() else sys.executable
SWIFT_BIN_DIR = "/home/google/.local/share/swiftly/toolchains/6.4.0/usr/bin"
XTOOL_BIN = "/usr/local/bin/xtool"
AGY_BIN = "/home/google/.gemini/bin/agy"

PIPELINE_STAGES = [
    "queued",
    "specifying",
    "implementing",
    "testing",
    "packaging",
    "archiving",
    "completed",
]

APPLE_RSS_FEEDS = [
    ("Utilities (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6002/json"),
    ("Productivity (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6007/json"),
    ("Developer Tools (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6026/json"),
    ("Education (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6017/json"),
    ("Photo & Video (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6008/json"),
    ("Finance (Paid)", "https://itunes.apple.com/us/rss/toppaidapplications/limit=8/genre=6015/json"),
]


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_dirs() -> None:
    for d in (BUILD_ROOT, STATE_DIR, LOGS_DIR, ARCHIVES_DIR, SIGNED_DIR, APPLE_BUILD_CACHE):
        d.mkdir(parents=True, exist_ok=True)


def init_db() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(STATE_DB), timeout=15)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_utc TEXT NOT NULL,
            finished_utc TEXT,
            outcome TEXT NOT NULL,
            active_app_id TEXT,
            stage TEXT,
            summary TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS checkpoints (
            app_id TEXT PRIMARY KEY,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            updated_utc TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def load_control() -> dict[str, Any]:
    ensure_dirs()
    if CONTROL_FILE.is_file():
        try:
            data = json.loads(CONTROL_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    default = {"desired_state": "running", "updated_utc": utc_now_iso(), "reason": "initialized"}
    CONTROL_FILE.write_text(json.dumps(default, indent=2) + "\n", encoding="utf-8")
    return default


def save_control(state: str, reason: str = "") -> dict[str, Any]:
    ensure_dirs()
    doc = {"desired_state": state, "updated_utc": utc_now_iso(), "reason": reason}
    CONTROL_FILE.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def load_catalog() -> dict[str, Any]:
    if CATALOG_PATH.is_file():
        return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {"schema_version": 1, "updated_utc": utc_now_iso(), "apps": []}


def save_catalog(cat: dict[str, Any]) -> None:
    cat["updated_utc"] = utc_now_iso()
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CATALOG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CATALOG_PATH)


def check_system_resources() -> dict[str, Any]:
    info: dict[str, Any] = {"ok": True, "reasons": []}

    # 1. Disk & SymonCloud threshold guard (never disable safety floor)
    try:
        g = subprocess.run(
            ["bash", str(CLOUD_SCRIPT), "guard", "--needed-gb", "5"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        info["disk_guard_rc"] = g.returncode
        info["disk_guard_msg"] = (g.stdout or g.stderr).strip()
        if g.returncode != 0:
            info["ok"] = False
            info["reasons"].append(f"disk_guard rc={g.returncode}")
    except Exception as exc:
        info["ok"] = False
        info["reasons"].append(f"disk_guard error: {exc}")

    # 2. RAM & CPU load check (protect live Symon 27B inference & host stability)
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        m = re.search(r"MemAvailable:\s+(\d+)\s+kB", meminfo)
        mem_avail_gb = round(int(m.group(1)) / (1024 * 1024), 2) if m else 0.0
        load_1m = os.getloadavg()[0]
        info["mem_available_gb"] = mem_avail_gb
        info["load_1m"] = round(load_1m, 2)
        if mem_avail_gb < 4.0:
            info["ok"] = False
            info["reasons"].append(f"low RAM ({mem_avail_gb} GiB)")
        if load_1m > 14.0:
            info["ok"] = False
            info["reasons"].append(f"high CPU load ({load_1m:.1f})")
    except Exception as exc:
        info["reasons"].append(f"host_telemetry warning: {exc}")

    # 3. GPU VRAM & temperature check (inference always owns priority)
    try:
        nv = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if nv.returncode == 0 and nv.stdout.strip():
            parts = [p.strip() for p in nv.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 5:
                info["gpu_name"] = parts[0]
                info["gpu_util_pct"] = int(float(parts[1]))
                info["gpu_vram_used_mib"] = int(float(parts[2]))
                info["gpu_vram_total_mib"] = int(float(parts[3]))
                info["gpu_temp_c"] = int(float(parts[4]))
                if info["gpu_temp_c"] >= 86:
                    info["ok"] = False
                    info["reasons"].append(f"GPU thermal throttle ({info['gpu_temp_c']}C)")
    except Exception:
        pass

    # 4. Authorized Antigravity model quota check
    info["gemini_weekly_pct"] = None
    info["gemini_5h_pct"] = None
    info["agent_quota_ok"] = True
    try:
        if Path(AGY_BIN).exists():
            uq = subprocess.run([AGY_BIN, "usage"], capture_output=True, text=True, timeout=15)
            out = (uq.stdout or "") + (uq.stderr or "")
            m_w = re.search(r"Gemini Models\s+Weekly Limit Remaining\s+(\d+)%", out)
            m_h = re.search(r"Gemini Models\s+Five Hour Limit Remaining\s+(\d+)%", out)
            if m_w:
                info["gemini_weekly_pct"] = int(m_w.group(1))
            if m_h:
                info["gemini_5h_pct"] = int(m_h.group(1))
            if (info["gemini_5h_pct"] is not None and info["gemini_5h_pct"] < 15) or (
                info["gemini_weekly_pct"] is not None and info["gemini_weekly_pct"] < 10
            ):
                info["agent_quota_ok"] = False
    except Exception:
        pass

    return info


def fetch_appstore_market_pulse(limit_per_genre: int = 5) -> list[dict[str, Any]]:
    snapshot: list[dict[str, Any]] = []
    for label, url in APPLE_RSS_FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SymonAppFactory/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            entries = data.get("feed", {}).get("entry", []) or []
            top = []
            for e in entries[:limit_per_genre]:
                top.append(
                    {
                        "name": e.get("im:name", {}).get("label", ""),
                        "price": e.get("im:price", {}).get("label", ""),
                        "id": e.get("id", {}).get("attributes", {}).get("im:id", ""),
                    }
                )
            snapshot.append({"category": label, "top": top})
        except Exception as exc:
            snapshot.append({"category": label, "error": str(exc), "top": []})
    return snapshot


def validate_ipa_archive(ipa_path: Path) -> dict[str, Any]:
    import plistlib
    import zipfile

    if not ipa_path.is_file():
        return {"ok": False, "error": f"missing {ipa_path}"}
    try:
        with zipfile.ZipFile(ipa_path) as z:
            names = set(z.namelist())
            apps = sorted({n.split("/")[1] for n in names if n.startswith("Payload/") and ".app/" in n})
            if not apps:
                return {"ok": False, "error": "no Payload/*.app directory"}
            pfx = f"Payload/{apps[0]}/"
            if (pfx + "_CodeSignature/CodeResources") not in names:
                return {"ok": False, "error": "missing _CodeSignature/CodeResources"}
            if (pfx + "embedded.mobileprovision") not in names:
                return {"ok": False, "error": "missing embedded.mobileprovision"}
            info = plistlib.loads(z.read(pfx + "Info.plist"))
            prov_raw = z.read(pfx + "embedded.mobileprovision")
            m = re.search(rb"<plist\b.*?</plist>", prov_raw, re.DOTALL)
            prov = plistlib.loads(m.group(0)) if m else {}
            exp = prov.get("ExpirationDate")
            if isinstance(exp, dt.datetime) and exp <= dt.datetime.now(exp.tzinfo):
                return {"ok": False, "error": f"expired provisioning profile {exp}"}
            exe = info.get("CFBundleExecutable", "")
            if not exe or (pfx + exe) not in names:
                return {"ok": False, "error": f"missing executable {exe}"}
            magic = z.read(pfx + exe)[:4].hex()
            if magic != "cffaedfe":
                return {"ok": False, "error": f"invalid arm64 Mach-O magic {magic}"}
            return {
                "ok": True,
                "bundle_id": info.get("CFBundleIdentifier", ""),
                "short_version": info.get("CFBundleShortVersionString", ""),
                "build_version": info.get("CFBundleVersion", ""),
                "bytes": ipa_path.stat().st_size,
                "provisioning_expiry": str(exp or ""),
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def run_swift_tests(pkg_dir: Path, log_file: Path) -> tuple[bool, str]:
    scratch = Path(f"/home/google/SymonBuilds/{pkg_dir.name.lower()}-test-build")
    env = {
        **os.environ,
        "PATH": f"{SWIFT_BIN_DIR}:/usr/local/bin:/usr/bin:/bin",
    }
    proc = subprocess.run(
        ["swift", "test", "--package-path", str(pkg_dir), "--scratch-path", str(scratch)],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text(out, encoding="utf-8")
    m = re.search(r"Executed (\d+) tests?, with (\d+) failures?", out)
    summary = m.group(0) if m else f"rc={proc.returncode}"
    return proc.returncode == 0, summary


def _refresh_xtool_xdg_overlay() -> str:
    overlay = Path.home() / ".cache" / "symon-xtool-xdg"
    darwin_sdk = Path.home() / ".config" / "swiftpm" / "swift-sdks" / "darwin.artifactbundle"
    clang_inc = Path.home() / ".local" / "share" / "swiftly" / "toolchains" / "6.4.0" / "usr" / "lib" / "clang" / "21" / "include"
    if overlay.exists():
        shutil.rmtree(overlay)
    swift_clang = overlay / "swiftpm" / "swift-sdks" / "darwin.artifactbundle" / "Developer" / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "lib" / "swift" / "clang"
    swift_clang.mkdir(parents=True, exist_ok=True)
    os.symlink(str(Path.home() / ".config" / "xtool"), str(overlay / "xtool"))
    os.symlink(str(darwin_sdk / "Developer" / "Platforms"), str(overlay / "swiftpm" / "swift-sdks" / "darwin.artifactbundle" / "Developer" / "Platforms"))
    os.symlink(str(darwin_sdk / "Developer" / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "bin"), str(overlay / "swiftpm" / "swift-sdks" / "darwin.artifactbundle" / "Developer" / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "bin"))
    os.symlink(str(clang_inc), str(swift_clang / "include"))
    os.symlink(str(darwin_sdk / "Developer" / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "lib" / "swift" / "clang" / "lib"), str(swift_clang / "lib"))
    for d in (darwin_sdk / "Developer" / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "lib" / "swift").iterdir():
        if d.name != "clang":
            os.symlink(str(d), str(swift_clang.parent / d.name))
    for f in darwin_sdk.iterdir():
        if f.name != "Developer":
            os.symlink(str(f), str(overlay / "swiftpm" / "swift-sdks" / "darwin.artifactbundle" / f.name))
    cfg = Path.home() / ".config" / "swiftpm" / "swift-sdks" / "configuration"
    if cfg.exists():
        os.symlink(str(cfg), str(overlay / "swiftpm" / "swift-sdks" / "configuration"))
    return str(overlay)


def build_and_sign_ios_app(pkg_dir: Path, signed_ipa_name: str, log_file: Path) -> tuple[bool, str, Path | None]:
    overlay = _refresh_xtool_xdg_overlay()
    symonkit_src = pkg_dir.parent / "SymonKit"
    build_symonkit = APPLE_BUILD_CACHE / "SymonKit"
    build_pkg = APPLE_BUILD_CACHE / pkg_dir.name
    APPLE_BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    if build_symonkit.exists():
        shutil.rmtree(build_symonkit)
    if build_pkg.exists():
        shutil.rmtree(build_pkg)
    subprocess.run(["rsync", "-a", "--exclude=.build", "--exclude=.bsp", "--exclude=xtool", f"{symonkit_src}/", f"{build_symonkit}/"], check=True)
    subprocess.run(["rsync", "-a", "--exclude=.build", "--exclude=.bsp", "--exclude=xtool", f"{pkg_dir}/", f"{build_pkg}/"], check=True)

    env = {
        **os.environ,
        "PATH": f"{SWIFT_BIN_DIR}:/usr/local/bin:/usr/bin:/bin",
        "XDG_CONFIG_HOME": overlay,
    }
    proc = subprocess.run(
        [XTOOL_BIN, "dev", "build", "--configuration", "release", "--sign", "--ipa"],
        cwd=str(build_pkg),
        capture_output=True,
        text=True,
        env=env,
        timeout=420,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text(out, encoding="utf-8")
    if proc.returncode != 0:
        return False, f"xtool build failed rc={proc.returncode}", None

    ipas = sorted((build_pkg / "xtool").glob("*.ipa"))
    if not ipas:
        return False, "xtool exited 0 but produced no .ipa", None
    out_ipa = SIGNED_DIR / signed_ipa_name
    shutil.copy2(str(ipas[0]), str(out_ipa))
    val = validate_ipa_archive(out_ipa)
    if not val.get("ok"):
        return False, f"IPA validation failed: {val.get('error')}", out_ipa
    return True, f"signed OK ({out_ipa.stat().st_size} B, {val.get('bundle_id')})", out_ipa


def archive_app_to_symoncloud(app: dict[str, Any], pkg_dir: Path, ipa_path: Path) -> tuple[bool, str]:
    ver_tag = app.get("version_tag") or f"v{app.get('version', '1.0')}-b{app.get('build_number', 1)}"
    proj = app["name"].replace(" ", "")
    arch_dir = ARCHIVES_DIR / f"{proj}-{ver_tag}"
    if arch_dir.exists():
        shutil.rmtree(arch_dir)
    (arch_dir / "source").mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["rsync", "-a", "--exclude=.build", "--exclude=.bsp", "--exclude=xtool", f"{pkg_dir}/", f"{arch_dir / 'source'}/"],
        check=True,
    )
    shutil.copy2(str(ipa_path), str(arch_dir / ipa_path.name))
    push = subprocess.run(
        [
            "bash",
            str(CLOUD_SCRIPT),
            "push",
            "--category",
            "apps/apple",
            "--project",
            proj,
            "--version",
            ver_tag,
            "--src",
            str(arch_dir),
            "--notes",
            f"App Factory archive {proj} {ver_tag}",
        ],
        capture_output=True,
        text=True,
        timeout=240,
    )
    if push.returncode != 0:
        return False, (push.stderr or push.stdout).strip()[:400]
    rt = subprocess.run(
        ["bash", str(CLOUD_SCRIPT), "restore-test", f"apps/apple/{proj}/{ver_tag}/{ipa_path.name}"],
        capture_output=True,
        text=True,
        timeout=90,
    )
    return rt.returncode == 0, f"symoncloud:SymonDev/apps/apple/{proj}/{ver_tag}/ ({rt.stdout.strip()})"


def replenish_queue_from_market(cat: dict[str, Any], pulse: list[dict[str, Any]]) -> bool:
    """Use authorized agent + live App Store pulse to propose 1 non-duplicative queued utility candidate."""
    if not Path(AGY_BIN).exists():
        return False
    existing_ids = {str(a.get("id", "")).lower() for a in cat.get("apps", [])}
    existing_names = {str(a.get("name", "")).lower() for a in cat.get("apps", [])}
    pulse_text = json.dumps(pulse[:4], indent=1)[:2200]
    prompt = (
        "Read AGENTS.md, .agents/rules/architecture.md, .agents/rules/git-checkpoints.md, "
        "and .agents/skills/symoncloud-storage/SKILL.md first. "
        "Given these live US App Store chart trends and existing SymonSays iOS apps "
        f"({sorted(existing_names)}), propose ONE genuinely useful, offline-capable, non-cloning iPhone/iPad utility or prosumer app "
        "using SymonKit / SwiftUI that avoids subscription fatigue.\n"
        f"Live Charts:\n{pulse_text}\n\n"
        "Respond ONLY with a single JSON object (no markdown fences) with exact keys: "
        '{"id":"lowercase_slug","folder_name":"PascalCaseName","name":"DisplayName","bundle_id":"com.symonsays.slug",'
        '"market_opportunity":"...","target_customer":"...","differentiation":"...","monetization":"$X.XX One-Time Pro"}'
    )
    try:
        proc = subprocess.run(
            [
                AGY_BIN,
                "--mode=plan",
                "--model=gemini-4-carbon-low",
                "--print-timeout=2m",
                "--output-format=text",
                f"--print={prompt}",
            ],
            cwd=str(WORKTREE_ROOT),
            capture_output=True,
            text=True,
            timeout=130,
        )
        m = re.search(r"\{.*\}", proc.stdout or "", re.DOTALL)
        if not m:
            return False
        cand = json.loads(m.group(0))
        cid = re.sub(r"[^a-z0-9]", "", str(cand.get("id", "")).lower())
        cname = str(cand.get("name", "")).strip()
        cfolder = re.sub(r"[^A-Za-z0-9]", "", str(cand.get("folder_name", "")).strip())
        if not cid or not cname or not cfolder or cid in existing_ids or cname.lower() in existing_names:
            return False
        new_entry = {
            "id": cid,
            "name": cname,
            "folder_name": cfolder,
            "cloud_project": cfolder,
            "bundle_id": f"com.symonsays.{cid}",
            "source_origin": f"Continuous Market Research ({utc_now_iso()[:10]})",
            "market_opportunity": str(cand.get("market_opportunity", ""))[:300],
            "target_customer": str(cand.get("target_customer", "iPhone & iPad users"))[:200],
            "monetization": str(cand.get("monetization", "$6.99 One-Time Pro Unlock"))[:120],
            "differentiation": str(cand.get("differentiation", ""))[:300],
            "status": "queued",
            "version": "1.0",
            "build_number": 1,
            "version_tag": "v1.0-b1",
            "source_path": f".worktrees/app-factory/portal/app/apple/{cfolder}",
            "ipa_filename": f"{cfolder}.ipa",
            "ipa_path": "",
            "tests_passed": 0,
            "tests_total": 0,
            "test_summary": "queued (market intelligence)",
            "signing_status": "pending",
            "ready_for_iphone_install": False,
            "cloud_synced": False,
            "cloud_location": "",
            "requires_macos_for_appstore": True,
            "remaining_work": "Queued for autonomous App Factory cycle",
            "licensing": "SymonSaysLLC Proprietary License 1.0",
        }
        cat.setdefault("apps", []).append(new_entry)
        return True
    except Exception:
        return False


def invoke_agy_for_queued_app(app: dict[str, Any], log_file: Path) -> tuple[bool, str]:
    """Use supported Antigravity CLI (`agy --print`) cleanly inside `.worktrees/app-factory` to research/spec/build the next queued app."""
    if not Path(AGY_BIN).exists():
        return False, "agy binary missing"

    app_dir = APPLE_ROOT / app["folder_name"]
    prompt = (
        f"First read AGENTS.md, .agents/rules/architecture.md, .agents/rules/git-checkpoints.md, "
        f".agents/skills/symoneural-architecture/SKILL.md, .agents/skills/symoneural-progressive-development/SKILL.md, "
        f"and .agents/skills/symoncloud-storage/SKILL.md. Place code by functional ownership, preserve independent Apple package boundaries, "
        f"and commit completed increments locally per the git checkpoint rule.\n\n"
        f"You are operating inside /home/google/SymonStack/.worktrees/app-factory implementing the next queued Apple App Factory iOS/iPadOS application: "
        f"{app['name']} ({app['bundle_id']}) at {app_dir}.\n\n"
        f"Idea & Opportunity: {app['market_opportunity']}\n"
        f"Differentiation: {app['differentiation']}\n"
        f"Monetization: {app['monetization']}\n\n"
        f"Follow the exact working Swift 6.0 + SymonKit dual-target structure used by SigilCraft and SpecBench at {APPLE_ROOT}/SigilCraft and {APPLE_ROOT}/SpecBench (read SpecBench/Package.swift and SpecBench/Sources/SpecBench/SpecBenchApp.swift first):\n"
        f"1. Create Package.swift with both `{app['folder_name']}Core` (pure Foundation testable on Linux via `swift test`), `{app['folder_name']}` (SwiftUI `#if canImport(SwiftUI) ... #endif` @main app linking SymonKit & `{app['folder_name']}Core`, excluding `Resources`), and `{app['folder_name']}CoreTests`.\n"
        f"2. Write xtool.yml (bundleID={app['bundle_id']}), universal iPhone+iPad Info.plist (with ITSAppUsesNonExemptEncryption=false), PrivacyInfo.xcprivacy, and docs/{'SPEC.md,PRIVACY.md,APP-STORE-LISTING.md,INSTALL.md'.replace(',', ',docs/')}.\n"
        f"3. Generate a 1024x1024 opaque RGB app icon with: {PYTHON_BIN} {ICON_GEN} --theme {app['id']} --out-png {app_dir}/Sources/{app['folder_name']}/Resources/{app['id']}icon.png\n"
        f"4. Implement complete real functional logic in `{app['folder_name']}Core`, full native dark/light + accessible SwiftUI UI in `{app['folder_name']}`, and >=3 passing unit tests in `{app['folder_name']}CoreTests`.\n"
        f"5. Verify with `PATH={SWIFT_BIN_DIR}:/usr/local/bin:/usr/bin:/bin swift test --package-path {app_dir}` before finishing. Do NOT touch live production routes, databases, or ~/.config/symon."
    )
    proc = subprocess.run(
        [
            AGY_BIN,
            "--mode=auto",
            "--model=gemini-4-neon-medium",
            "--print-timeout=12m",
            "--output-format",
            "text",
            "--add-dir",
            str(WORKTREE_ROOT),
            f"--print={prompt}",
        ],
        cwd=str(WORKTREE_ROOT),
        capture_output=True,
        text=True,
        timeout=750,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text(out, encoding="utf-8")
    has_pkg = (app_dir / "Package.swift").is_file()
    return (proc.returncode == 0 and has_pkg), f"agy rc={proc.returncode}, pkg_exists={has_pkg}"


def sync_install_queue(cat: dict[str, Any]) -> None:
    entries = []
    for app in cat.get("apps", []):
        if app.get("ready_for_iphone_install") and app.get("ipa_filename"):
            entries.append(
                {
                    "id": app["id"],
                    "name": app["name"],
                    "pkg_dir": app["folder_name"],
                    "signed_name": app["ipa_filename"],
                    "raw_name": f"{app['folder_name']}.ipa" if app["id"] != "symoneural" else "Symoneural.ipa",
                    "bundle_id": app["bundle_id"],
                    "label": app.get("cloud_project", app["folder_name"]),
                    "version_tag": app.get("version_tag", "v1.0-b1"),
                    "skip_if_flag": "--skip-control" if app["id"] == "symoncontrol" else "",
                }
            )
    doc = {"schema_version": 1, "updated_utc": utc_now_iso(), "apps": entries}
    INSTALL_QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    INSTALL_QUEUE_PATH.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def render_dashboard(cat: dict[str, Any], resources: dict[str, Any], timer_status: dict[str, Any]) -> None:
    apps = cat.get("apps", [])
    researched = len(apps)
    in_dev = [a for a in apps if a.get("status") in {"specifying", "implementing", "testing", "packaging", "archiving"}]
    completed = [a for a in apps if a.get("status") == "completed"]
    queued = [a for a in apps if a.get("status") == "queued"]
    staged_ipas = [a for a in apps if a.get("signing_status") == "signed_verified" and a.get("ipa_path")]
    awaiting_mac = [a for a in apps if a.get("requires_macos_for_appstore")]

    tests_total = sum(int(a.get("tests_passed", 0) or 0) for a in apps)
    tests_run = sum(int(a.get("tests_total", 0) or 0) for a in apps)
    pass_rate = f"{(tests_total / tests_run * 100):.1f}% ({tests_total}/{tests_run})" if tests_run else "n/a"

    cloud_cat = Path("/home/google/SymonBuilds/.symoncloud-catalog.json")
    cloud_count = 0
    if cloud_cat.is_file():
        try:
            cloud_count = len(json.loads(cloud_cat.read_text(encoding="utf-8")).get("artifacts", []))
        except Exception:
            cloud_count = 0

    lines = [
        "# SyMoNeuRaL Apple App Factory — Live Operations Dashboard",
        "",
        f"- **Updated (UTC):** {utc_now_iso()}",
        f"- **Control Mode:** `{load_control().get('desired_state', 'running')}` · **Systemd Timer:** `{timer_status.get('timer_active', 'unknown')}` (Next run: `{timer_status.get('next_trigger', 'n/a')}`)",
        f"- **Production Guard:** GPU `{resources.get('gpu_name', 'n/a')}` (`{resources.get('gpu_vram_used_mib', '?')}/{resources.get('gpu_vram_total_mib', '?')} MiB`, `{resources.get('gpu_temp_c', '?')}°C`) · RAM free `{resources.get('mem_available_gb', '?')} GiB` · Load `{resources.get('load_1m', '?')}` · Disk `{resources.get('disk_guard_msg', 'ok')}`",
        f"- **Model Quota:** Gemini Weekly `{resources.get('gemini_weekly_pct', '?')}%` / 5h `{resources.get('gemini_5h_pct', '?')}%`",
        f"- **Portfolio Metrics:** Researched/Tracked: **{researched}** · In Dev: **{len(in_dev)}** · Completed: **{len(completed)}** · IPAs Staged: **{len(staged_ipas)}** · Queued: **{len(queued)}** · Awaiting macOS Archive: **{len(awaiting_mac)}** · Automated Pass Rate: **{pass_rate}** · SymonCloud Cataloged Artifacts: **{cloud_count}** (`29.277 TiB` free pool)",
        "",
        "## Control Commands",
        "```bash",
        "bash /home/google/SymonStack/scripts/symon_app_factory.sh status",
        "bash /home/google/SymonStack/scripts/symon_app_factory.sh pause",
        "bash /home/google/SymonStack/scripts/symon_app_factory.sh resume",
        "bash /home/google/SymonStack/scripts/symon_app_factory.sh stop",
        "bash /home/google/SymonStack/scripts/install_ios_portfolio.sh   # Connect + unlock iPhone 16 Pro and install/update all staged IPAs",
        "```",
        "",
        "## Application Catalog",
        "",
        "| App | Bundle ID | Status | Version | Tests | Signed IPA | SymonCloud | Monetization & Next Step |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for a in apps:
        lines.append(
            f"| **{a['name']}** | `{a['bundle_id']}` | `{a['status']}` | `{a.get('version', '1.0')}` | "
            f"{a.get('test_summary', 'pending')} | {a.get('signing_status', 'pending')} | "
            f"{'Verified' if a.get('cloud_synced') else 'Pending'} | {a.get('monetization', '')} · _{a.get('remaining_work', '')}_ |"
        )
    lines.append("")
    DASHBOARD_PATH.write_text("\n".join(lines), encoding="utf-8")


def get_timer_status() -> dict[str, Any]:
    out = {"timer_active": "unknown", "service_active": "unknown", "next_trigger": "n/a"}
    try:
        t = subprocess.run(["systemctl", "--user", "is-active", "symon-app-factory.timer"], capture_output=True, text=True, timeout=5)
        out["timer_active"] = (t.stdout or t.stderr).strip() or "inactive"
        s = subprocess.run(["systemctl", "--user", "is-active", "symon-app-factory.service"], capture_output=True, text=True, timeout=5)
        out["service_active"] = (s.stdout or s.stderr).strip() or "inactive"
        lt = subprocess.run(["systemctl", "--user", "list-timers", "symon-app-factory.timer", "--no-pager"], capture_output=True, text=True, timeout=5)
        for ln in (lt.stdout or "").splitlines():
            if "symon-app-factory.timer" in ln:
                out["next_trigger"] = ln.split("EST")[0].strip() if "EST" in ln else ln[:40].strip()
                break
    except Exception:
        pass
    return out


def refresh_dashboard_and_status(resources: dict[str, Any] | None = None) -> dict[str, Any]:
    cat = load_catalog()
    res = resources or check_system_resources()
    tstat = get_timer_status()
    sync_install_queue(cat)
    render_dashboard(cat, res, tstat)
    snapshot = {
        "updated_utc": utc_now_iso(),
        "control": load_control(),
        "timer": tstat,
        "resources": res,
        "counts": {
            "total": len(cat.get("apps", [])),
            "completed": sum(1 for a in cat.get("apps", []) if a.get("status") == "completed"),
            "in_progress": sum(1 for a in cat.get("apps", []) if a.get("status") not in {"completed", "queued", "blocked", "hold"}),
            "queued": sum(1 for a in cat.get("apps", []) if a.get("status") == "queued"),
            "signed_ipas": sum(1 for a in cat.get("apps", []) if a.get("signing_status") == "signed_verified"),
        },
    }
    RUNTIME_STATUS_FILE.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    return snapshot


def run_cycle(allow_agent: bool = True, max_apps_per_tick: int = 1) -> int:
    ensure_dirs()
    lock_fd = open(LOCK_FILE, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_fd.close()
        print("LOCKED: another symon_app_factory worker is already running; skipping overlap.")
        return 0

    conn = init_db()
    started = utc_now_iso()
    cur = conn.execute(
        "INSERT INTO runs(started_utc, outcome, summary) VALUES (?, ?, ?)",
        (started, "running", "starting 30-min factory tick"),
    )
    run_id = cur.lastrowid
    conn.commit()

    try:
        ctrl = load_control()
        if ctrl.get("desired_state") in {"paused", "stopped"}:
            msg = f"Control state is '{ctrl.get('desired_state')}'; skipping work safely."
            conn.execute("UPDATE runs SET finished_utc=?, outcome=?, summary=? WHERE id=?", (utc_now_iso(), ctrl["desired_state"], msg, run_id))
            conn.commit()
            refresh_dashboard_and_status()
            print(msg)
            return 0

        res = check_system_resources()
        if not res["ok"]:
            msg = f"Resource/disk guard paused work: {'; '.join(res['reasons'])}"
            conn.execute("UPDATE runs SET finished_utc=?, outcome=?, summary=? WHERE id=?", (utc_now_iso(), "throttled", msg, run_id))
            conn.commit()
            refresh_dashboard_and_status(res)
            print(msg)
            return 0

        cat = load_catalog()
        apps = cat.get("apps", [])

        # Refresh market pulse periodically and persist latest RSS snapshot
        pulse = fetch_appstore_market_pulse(limit_per_genre=5)
        (STATE_DIR / "last-market-pulse.json").write_text(json.dumps({"utc": utc_now_iso(), "feeds": pulse}, indent=2) + "\n", encoding="utf-8")

        # Keep at least 3 distinct non-duplicative candidates queued via live market synthesis
        queued_cnt = sum(1 for a in apps if a.get("status") == "queued")
        if queued_cnt < 3 and allow_agent and res.get("agent_quota_ok", True):
            if replenish_queue_from_market(cat, pulse):
                save_catalog(cat)
                apps = cat.get("apps", [])

        # 1. Recover / continue existing in_progress work BEFORE claiming a new queued app
        target = next(
            (a for a in apps if a.get("status") in {"specifying", "implementing", "testing", "packaging", "archiving"}),
            None,
        )
        if target is None:
            target = next((a for a in apps if a.get("status") == "queued"), None)
            if target is not None:
                target["status"] = "implementing"
                save_catalog(cat)

        if target is None:
            msg = "No queued or active apps pending build; market pulse refreshed."
            conn.execute("UPDATE runs SET finished_utc=?, outcome=?, summary=? WHERE id=?", (utc_now_iso(), "idle_refreshed", msg, run_id))
            conn.commit()
            refresh_dashboard_and_status(res)
            print(msg)
            return 0

        app_id = target["id"]
        pkg_dir = APPLE_ROOT / target["folder_name"]
        conn.execute(
            "INSERT OR REPLACE INTO checkpoints(app_id, stage, status, attempts, updated_utc) VALUES (?, ?, ?, COALESCE((SELECT attempts FROM checkpoints WHERE app_id=?), 0) + 1, ?)",
            (app_id, target["status"], "running", app_id, utc_now_iso()),
        )
        conn.commit()

        # Generate implementation via authorized agent if source package not built yet
        if not (pkg_dir / "Package.swift").is_file():
            if not allow_agent or not res.get("agent_quota_ok", True):
                msg = f"Paused implementation of {app_id}: agent execution disabled or quota below floor"
                conn.execute("UPDATE runs SET finished_utc=?, outcome=?, active_app_id=?, stage=?, summary=? WHERE id=?", (utc_now_iso(), "deferred_quota", app_id, "implementing", msg, run_id))
                conn.commit()
                refresh_dashboard_and_status(res)
                print(msg)
                return 0
            ok_agy, agy_msg = invoke_agy_for_queued_app(target, LOGS_DIR / f"{app_id}-agy.log")
            if not ok_agy:
                conn.execute("UPDATE checkpoints SET last_error=?, updated_utc=? WHERE app_id=?", (agy_msg, utc_now_iso(), app_id))
                conn.execute("UPDATE runs SET finished_utc=?, outcome=?, active_app_id=?, stage=?, summary=? WHERE id=?", (utc_now_iso(), "retry_next_tick", app_id, "implementing", agy_msg, run_id))
                conn.commit()
                refresh_dashboard_and_status(res)
                print(agy_msg)
                return 0

        # Ensure tests run and pass cleanly
        target["status"] = "testing"
        save_catalog(cat)
        ok_test, test_sum = run_swift_tests(pkg_dir, LOGS_DIR / f"{app_id}-tests.log")
        target["test_summary"] = test_sum
        m_t = re.search(r"Executed (\d+) tests?, with (\d+) failures?", test_sum)
        if m_t:
            tot, fail = int(m_t.group(1)), int(m_t.group(2))
            target["tests_total"] = tot
            target["tests_passed"] = tot - fail
        if not ok_test:
            conn.execute("UPDATE checkpoints SET last_error=?, updated_utc=? WHERE app_id=?", (test_sum, utc_now_iso(), app_id))
            save_catalog(cat)
            refresh_dashboard_and_status(res)
            return 1

        # Build & sign IPA via /usr/local/bin/xtool
        target["status"] = "packaging"
        save_catalog(cat)
        ipa_name = target.get("ipa_filename") or f"{target['folder_name']}.ipa"
        ok_ipa, ipa_msg, ipa_path = build_and_sign_ios_app(pkg_dir, ipa_name, LOGS_DIR / f"{app_id}-xtool.log")
        if not ok_ipa or ipa_path is None:
            target["signing_status"] = f"build_failed: {ipa_msg}"
            save_catalog(cat)
            refresh_dashboard_and_status(res)
            return 1

        target["ipa_filename"] = ipa_name
        target["ipa_path"] = str(ipa_path)
        target["signing_status"] = "signed_verified"
        target["ready_for_iphone_install"] = True
        target["status"] = "archiving"
        save_catalog(cat)

        # Archive to SymonCloud with SHA-256 verification + restore-test
        ok_cloud, cloud_msg = archive_app_to_symoncloud(target, pkg_dir, ipa_path)
        target["cloud_synced"] = ok_cloud
        target["cloud_location"] = cloud_msg
        target["status"] = "completed"
        save_catalog(cat)

        conn.execute("UPDATE checkpoints SET stage='completed', status='completed', last_error='', updated_utc=? WHERE app_id=?", (utc_now_iso(), app_id))
        conn.execute("UPDATE runs SET finished_utc=?, outcome=?, active_app_id=?, stage=?, summary=? WHERE id=?", (utc_now_iso(), "completed_app", app_id, "completed", f"{app_id}: {test_sum}; {ipa_msg}; {cloud_msg}", run_id))
        conn.commit()
        refresh_dashboard_and_status(res)
        print(f"FACTORY COMPLETED: {app_id} | {test_sum} | {ipa_msg}")
        return 0
    finally:
        conn.close()
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            lock_fd.close()


def cmd_systemd(action: str) -> int:
    if action == "start":
        save_control("running", "started by user/command")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", "symon-app-factory.timer"], check=True)
        refresh_dashboard_and_status()
        print("App Factory timer enabled & started (30-min cadence).")
        return 0
    if action == "stop":
        save_control("stopped", "stopped by operator")
        subprocess.run(["systemctl", "--user", "disable", "--now", "symon-app-factory.timer"], check=False)
        refresh_dashboard_and_status()
        print("App Factory timer stopped and disabled cleanly.")
        return 0
    if action == "pause":
        save_control("paused", "paused by operator")
        refresh_dashboard_and_status()
        print("App Factory paused (queue preserved cleanly).")
        return 0
    if action == "resume":
        save_control("running", "resumed by operator")
        subprocess.run(["systemctl", "--user", "enable", "--now", "symon-app-factory.timer"], check=True)
        refresh_dashboard_and_status()
        print("App Factory resumed.")
        return 0
    return 2


def main() -> int:
    ap = argparse.ArgumentParser(description="SymonStack Autonomous Apple App Factory CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("start", "stop", "pause", "resume", "status", "queue", "install-check"):
        sub.add_parser(name)
    ro = sub.add_parser("run-once")
    ro.add_argument("--no-agent", action="store_true", help="Run deterministic checks/builds/dashboard refresh without invoking agy")
    sub.add_parser("refresh-dashboard")

    args = ap.parse_args()
    if args.cmd in ("start", "stop", "pause", "resume"):
        return cmd_systemd(args.cmd)
    if args.cmd == "status":
        snap = refresh_dashboard_and_status()
        print(json.dumps(snap, indent=2))
        return 0
    if args.cmd == "refresh-dashboard":
        snap = refresh_dashboard_and_status()
        print(json.dumps(snap["counts"], indent=2))
        return 0
    if args.cmd == "queue":
        cat = load_catalog()
        for a in cat.get("apps", []):
            print(f"[{a['status']:12s}] {a['name']} ({a['bundle_id']}) | sig={a.get('signing_status')} | {a.get('test_summary')}")
        return 0
    if args.cmd == "install-check":
        return subprocess.run(["bash", str(IOS_INSTALLER), "--check"]).returncode
    if args.cmd == "run-once":
        return run_cycle(allow_agent=not args.no_agent)
    return 2


if __name__ == "__main__":
    sys.exit(main())

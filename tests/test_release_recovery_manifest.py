#!/usr/bin/env python3
"""End-to-end disposable-root tests for the unified release manifest, deploy,
partial-failure injection, rollback, path/SHA-256 parity, and live boot recovery.

Safety guarantees:
  - Always runs with SYMON_FORBID_LIVE_ROOT=1, SYMON_RELEASE_ALLOWED_ROOT=<tmp>,
    and SKIP_RESTART=1. Never touches /home/google/SymonStack or systemd.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.release_manifest import (  # noqa: E402
    MANIFEST_FILENAME,
    LIVE_PRODUCTION_ROOT,
    collect_managed_files,
    sha256_file,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _tree_sha256_map(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if "/__pycache__/" in f"/{rel}/" or rel.endswith(".pyc") or rel.startswith(".git/"):
            continue
        out[rel] = sha256_file(p)
    return out


def _build_bootable_disposable_root(dst: Path, *, version_tag: str, include_obsolete: bool = True) -> None:
    """Create a real, bootable minimal SymonStack portal+engine root inside `dst`."""
    for rel in (
        "portal/flask_app.py",
        "portal/requirements-flask.txt",
        "portal/run_portal.sh",
        "portal/design/symon-design-tokens.json",
        "portal/web/index.html",
        "portal/web/package.json",
        "portal/web/pnpm-lock.yaml",
        "portal/web/vite.config.js",
        ".gitignore",
        "scripts/start_stack.sh",
        "engine/api/app.py",
        "engine/api/dependencies.py",
        "engine/api/schemas.py",
        "engine/api/stdio_server.py",
        "engine/api/webhook_edge.py",
        "engine/app/first_party_registry.py",
        "engine/app/__init__.py",
    ):
        src = REPO_ROOT / rel
        if src.is_file():
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)

    # Copy shared/ tree so portal/flask_app.py boots natively from dst
    shutil.copytree(
        REPO_ROOT / "shared",
        dst / "shared",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    # Include representative engine/app non-Python + Python files and portal/web/src/public
    (dst / "engine/app/ravencalc").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "engine/app/ravencalc/__init__.py", dst / "engine/app/ravencalc/__init__.py")
    (dst / "engine/app/ravencalc/NOTES.md").write_text(f"ravencalc-notes-{version_tag}\n", encoding="utf-8")
    if include_obsolete:
        (dst / "engine/app/obsolete_v1_module.py").write_text("OBSOLETE = 'v1'\n", encoding="utf-8")

    (dst / "engine/api/routes").mkdir(parents=True, exist_ok=True)
    (dst / "engine/api/routes/sample_route.py").write_text(f"ROUTE_VER = '{version_tag}'\n", encoding="utf-8")
    (dst / "engine/api/hooks").mkdir(parents=True, exist_ok=True)
    (dst / "engine/api/hooks/sample_hook.py").write_text(f"HOOK_VER = '{version_tag}'\n", encoding="utf-8")

    (dst / "portal/web/src/pages").mkdir(parents=True, exist_ok=True)
    (dst / "portal/web/src/pages/LandingPage.jsx").write_text(f"// landing {version_tag}\n", encoding="utf-8")
    (dst / "portal/web/public").mkdir(parents=True, exist_ok=True)
    (dst / "portal/web/public/favicon.svg").write_text(f"<svg data-v='{version_tag}'/>\n", encoding="utf-8")

    # Wait a tick so dist mtime is strictly newer than src mtime
    time.sleep(0.05)
    (dst / "portal/web/dist/assets").mkdir(parents=True, exist_ok=True)
    (dst / "portal/web/dist/index.html").write_text(
        f'<!doctype html><html><body><div id="root"></div><script src="/assets/app-{version_tag}.js"></script></body></html>\n',
        encoding="utf-8",
    )
    (dst / f"portal/web/dist/assets/app-{version_tag}.js").write_text(
        f"console.log('{version_tag}');\n",
        encoding="utf-8",
    )


def _seed_runtime_sentinels(live_root: Path) -> dict[str, str]:
    """Plant realistic runtime data that deploy/rollback MUST NEVER touch."""
    # 1. SQLite DB under engine/api/data
    db_path = live_root / "engine/api/data/sentinel.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE sentinel (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO sentinel VALUES (1, 'live-customer-record-do-not-touch')")
    conn.commit()
    conn.close()

    # 2. Live Sigil render under engine/app/data (real runtime path on production!)
    sigil_path = live_root / "engine/app/data/sigils/renders/sentinel.png"
    sigil_path.parent.mkdir(parents=True, exist_ok=True)
    sigil_path.write_bytes(b"\x89PNG\r\n\x1a\nsentinel-sigil-bytes")

    # 3. Training checkpoint/log under training/
    train_path = live_root / "training/symon-322m-instruct/sentinel.log"
    train_path.parent.mkdir(parents=True, exist_ok=True)
    train_path.write_text("step 1234/5000 sentinel\n", encoding="utf-8")

    # 4. Host portal/PORT file
    port_path = live_root / "portal/PORT"
    port_path.write_text("8000\n", encoding="utf-8")

    rels = [
        "engine/api/data/sentinel.sqlite3",
        "engine/app/data/sigils/renders/sentinel.png",
        "training/symon-322m-instruct/sentinel.log",
        "portal/PORT",
    ]
    return {r: sha256_file(live_root / r) for r in rels}


def _boot_disposable_portal(live_root: Path) -> tuple[subprocess.Popen[str], str]:
    port = _free_port()
    env = os.environ.copy()
    env["PORTAL_HOST"] = "127.0.0.1"
    env["PORTAL_PORT"] = str(port)
    env["PORTAL_WEB_DIST_DIR"] = str(live_root / "portal/web/dist")
    env["PORTAL_API_UPSTREAM"] = "http://127.0.0.1:9"
    env["PORTAL_MCP_UPSTREAM"] = "http://127.0.0.1:9"
    env["SYMON_REQUIRE_AUTH"] = "0"
    env["PYTHONPATH"] = f"{live_root}:{live_root / 'portal'}"
    proc = subprocess.Popen(
        [sys.executable, "-u", str(live_root / "portal/flask_app.py")],
        cwd=str(live_root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 12.0
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"Disposable portal exited early ({proc.returncode}): {out}")
        try:
            with urllib.request.urlopen(f"{base}/", timeout=1.5) as resp:
                if resp.status == 200:
                    return proc, base
        except Exception as exc:
            last_err = exc
            time.sleep(0.15)
    proc.terminate()
    raise RuntimeError(f"Disposable portal failed to boot on {base}: {last_err}")


def _stop_proc(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    if proc.stdout:
        proc.stdout.close()


class ReleaseRecoveryManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="symon-release-recovery-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.pgrep_nomatch = self.tmp / "pgrep_nomatch.sh"
        self.pgrep_nomatch.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        self.pgrep_nomatch.chmod(0o755)

    def _base_env(self, **extra: str) -> dict[str, str]:
        env = os.environ.copy()
        env["SKIP_RESTART"] = "1"
        env["SYMON_FORBID_LIVE_ROOT"] = "1"
        env["SYMON_RELEASE_ALLOWED_ROOT"] = str(self.tmp)
        env["SYMON_RELEASE_PYTHON"] = sys.executable
        env["PREFLIGHT_PGREP"] = str(self.pgrep_nomatch)
        env["WEB_SERVICE"] = "symon-release-test"
        env["TRAIN_PATTERN"] = "never-matches-anything-xyz"
        env.update(extra)
        return env

    def _prepare_v1_and_v2_roots(self) -> tuple[Path, Path, dict[str, str], dict[str, str]]:
        live = self.tmp / "live_v1"
        wt = self.tmp / "candidate_v2"
        _build_bootable_disposable_root(live, version_tag="v1", include_obsolete=True)
        sentinels = _seed_runtime_sentinels(live)
        pre_hashes = _tree_sha256_map(live)

        _build_bootable_disposable_root(wt, version_tag="v2", include_obsolete=False)
        # Mutate candidate portal/flask_app.py to stamp a distinct header when booted
        fa = wt / "portal/flask_app.py"
        fa_text = fa.read_text(encoding="utf-8")
        needle = 'resp.headers.setdefault("X-Content-Type-Options", "nosniff")'
        assert needle in fa_text
        fa.write_text(
            fa_text.replace(needle, needle + '\n    resp.headers["X-Symon-Candidate"] = "v2-deployed"'),
            encoding="utf-8",
        )
        # Modify web dependency manifest (package.json) + add new Python and non-Python files
        pkg = wt / "portal/web/package.json"
        pkg.write_text(pkg.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        (wt / "engine/app/new_candidate_module.py").write_text("CANDIDATE_NEW = True\n", encoding="utf-8")
        (wt / "engine/app/new_candidate_data.json").write_text('{"candidate": 2}\n', encoding="utf-8")
        (wt / "engine/api/routes/new_candidate_route.py").write_text("NEW_ROUTE = True\n", encoding="utf-8")
        (wt / "portal/web/src/pages/NewCandidatePage.jsx").write_text("export default function NewCandidate(){return null;}\n", encoding="utf-8")
        # Touch dist index.html so dist stays strictly newer than src
        time.sleep(0.05)
        (wt / "portal/web/dist/index.html").touch()
        return live, wt, pre_hashes, sentinels

    def test_01_full_deploy_boot_rollback_hash_parity_and_restored_boot(self) -> None:
        live, wt, pre_hashes, sentinels = self._prepare_v1_and_v2_roots()
        backup = self.tmp / "backup_full"

        # 1. Dry run must not create backup or mutate LIVE
        r_dry = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/deploy-react-flask.sh"), "--dry-run"],
            env=self._base_env(WT=str(wt), LIVE=str(live), BACKUP=str(backup)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_dry.returncode, 0, r_dry.stdout + r_dry.stderr)
        self.assertFalse(backup.exists())
        self.assertEqual(_tree_sha256_map(live), pre_hashes)

        # 2. Real apply (SKIP_RESTART=1)
        r_dep = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/deploy-react-flask.sh")],
            env=self._base_env(WT=str(wt), LIVE=str(live), BACKUP=str(backup)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_dep.returncode, 0, r_dep.stdout + r_dep.stderr)

        manifest = json.loads((backup / MANIFEST_FILENAME).read_text(encoding="utf-8"))
        self.assertIn("engine/app/new_candidate_module.py", manifest["added_in_release"])
        self.assertIn("engine/app/new_candidate_data.json", manifest["added_in_release"])
        self.assertIn("engine/app/obsolete_v1_module.py", manifest["removed_in_release"])
        self.assertIn("portal/web/package.json", manifest["replaced_in_release"])
        self.assertIn("engine/api/data", manifest["runtime_exclusions"])
        self.assertIn("engine/app/data", manifest["runtime_exclusions"])
        # Confirm runtime sentinels were NOT copied into backup
        self.assertFalse((backup / "engine/api/data/sentinel.sqlite3").exists())
        self.assertFalse((backup / "engine/app/data/sigils/renders/sentinel.png").exists())

        # Confirm candidate files landed and obsolete v1 file was removed
        self.assertTrue((live / "engine/app/new_candidate_module.py").is_file())
        self.assertTrue((live / "engine/app/new_candidate_data.json").is_file())
        self.assertFalse((live / "engine/app/obsolete_v1_module.py").exists())
        self.assertTrue((live / "portal/web/dist/assets/app-v2.js").is_file())
        self.assertFalse((live / "portal/web/dist/assets/app-v1.js").exists())

        # 3. Boot deployed candidate fixture and verify v2 response + header
        proc, base = _boot_disposable_portal(live)
        try:
            with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("X-Symon-Candidate"), "v2-deployed")
                body = resp.read().decode("utf-8")
                self.assertIn("/assets/app-v2.js", body)
        finally:
            _stop_proc(proc)

        # 4. Real rollback
        r_rb = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/rollback-react-flask.sh")],
            env=self._base_env(LIVE=str(live), BACKUP=str(backup)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)

        # 5. Exact path & SHA-256 comparison across ENTIRE disposable root (including absence of new files!)
        post_hashes = _tree_sha256_map(live)
        self.assertEqual(set(post_hashes.keys()), set(pre_hashes.keys()))
        self.assertEqual(post_hashes, pre_hashes)
        self.assertFalse((live / "engine/app/new_candidate_module.py").exists())
        self.assertFalse((live / "engine/app/new_candidate_data.json").exists())
        self.assertFalse((live / "engine/api/routes/new_candidate_route.py").exists())
        self.assertFalse((live / "portal/web/src/pages/NewCandidatePage.jsx").exists())
        self.assertTrue((live / "engine/app/obsolete_v1_module.py").is_file())
        self.assertTrue((live / "portal/web/dist/assets/app-v1.js").is_file())
        self.assertFalse((live / "portal/web/dist/assets/app-v2.js").exists())

        # 6. Verify runtime sentinels completely untouched (bytes + SQLite rows)
        for rel, exp_sha in sentinels.items():
            self.assertEqual(sha256_file(live / rel), exp_sha)
        conn = sqlite3.connect(str(live / "engine/api/data/sentinel.sqlite3"))
        self.assertEqual(conn.execute("SELECT val FROM sentinel WHERE id=1").fetchone()[0], "live-customer-record-do-not-touch")
        conn.close()

        # 7. Boot restored v1 fixture and verify v1 served cleanly
        proc2, base2 = _boot_disposable_portal(live)
        try:
            with urllib.request.urlopen(f"{base2}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIsNone(resp.headers.get("X-Symon-Candidate"))
                body = resp.read().decode("utf-8")
                self.assertIn("/assets/app-v1.js", body)
        finally:
            _stop_proc(proc2)

    def test_02_partial_failure_injection_rollback_exact_hash_parity_and_restored_boot(self) -> None:
        live, wt, pre_hashes, sentinels = self._prepare_v1_and_v2_roots()
        backup = self.tmp / "backup_partial"

        # Inject a real partial copy failure after 3 files written!
        r_fail = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/deploy-react-flask.sh")],
            env=self._base_env(
                WT=str(wt),
                LIVE=str(live),
                BACKUP=str(backup),
                SYMON_DEPLOY_FAIL_AFTER_N="3",
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_fail.returncode, 42, r_fail.stdout + r_fail.stderr)
        self.assertIn("Injected partial deploy failure", r_fail.stderr)

        # Prove LIVE is genuinely half-mutated (not untouched, and not complete v2)
        mid_hashes = _tree_sha256_map(live)
        self.assertNotEqual(mid_hashes, pre_hashes)
        self.assertTrue((backup / MANIFEST_FILENAME).is_file())
        self.assertTrue((live / "portal/web/dist/assets/app-v1.js").is_file())  # dist phase not reached yet

        # Run real rollback to recover from the partial deploy
        r_rb = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/rollback-react-flask.sh")],
            env=self._base_env(LIVE=str(live), BACKUP=str(backup)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)

        # Full path & SHA-256 comparison proves 100% exact restoration and zero stray new files
        post_hashes = _tree_sha256_map(live)
        self.assertEqual(post_hashes, pre_hashes)
        for rel, exp_sha in sentinels.items():
            self.assertEqual(sha256_file(live / rel), exp_sha)

        # Restored fixture boots cleanly after partial-deploy recovery
        proc, base = _boot_disposable_portal(live)
        try:
            with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIsNone(resp.headers.get("X-Symon-Candidate"))
                self.assertIn("/assets/app-v1.js", resp.read().decode("utf-8"))
        finally:
            _stop_proc(proc)

    def test_03_hard_path_guards_and_prior_commit_snapshot_parity(self) -> None:
        live, wt, _, _ = self._prepare_v1_and_v2_roots()

        # Hard guard 1: SYMON_FORBID_LIVE_ROOT=1 refuses LIVE=/home/google/SymonStack
        r_prod = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts/release_manifest_tool.py"),
                "plan",
                "--wt",
                str(wt),
                "--live",
                str(LIVE_PRODUCTION_ROOT),
            ],
            env=self._base_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_prod.returncode, 42)
        self.assertIn("SYMON_FORBID_LIVE_ROOT=1 refused", r_prod.stderr)

        # Hard guard 2: SYMON_RELEASE_ALLOWED_ROOT refuses paths outside allowed dir
        outside = Path("/tmp/symon-outside-forbidden-test")
        r_out = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts/release_manifest_tool.py"),
                "plan",
                "--wt",
                str(wt),
                "--live",
                str(outside),
            ],
            env=self._base_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_out.returncode, 42)
        self.assertIn("SYMON_RELEASE_ALLOWED_ROOT", r_out.stderr)

        # Hard guard 3: Failure injection refused if SYMON_FORBID_LIVE_ROOT is NOT set
        env_no_guard = self._base_env(SYMON_FORBID_LIVE_ROOT="0", SYMON_DEPLOY_FAIL_AFTER_N="1")
        r_inj = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts/release_manifest_tool.py"),
                "apply",
                "--wt",
                str(wt),
                "--live",
                str(live),
            ],
            env=env_no_guard,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_inj.returncode, 42)
        self.assertIn("Partial failure injection", r_inj.stderr)

        # Snapshot-prior-release refuses missing PRIOR_COMMIT (no obsolete commit default)
        r_nocom = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/snapshot-prior-release.sh"), str(self.tmp / "snap_bad")],
            env=self._base_env(LIVE=str(live)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_nocom.returncode, 2)
        self.assertIn("PRIOR_COMMIT is required", r_nocom.stderr)

        # Real git snapshot-prior-release captures engine/app Python + non-Python identically
        subprocess.run(["git", "-C", str(live), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(live), "config", "user.email", "t@example.test"], check=True)
        subprocess.run(["git", "-C", str(live), "config", "user.name", "T"], check=True)
        subprocess.run(["git", "-C", str(live), "add", "-f", "engine/app", "portal", "shared", "engine/api", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(live), "commit", "-q", "-m", "v1"], check=True)
        prior_sha = subprocess.check_output(["git", "-C", str(live), "rev-parse", "HEAD"], text=True).strip()

        # Add a new file on disk after v1 commit and snapshot from prior_sha
        (live / "engine/app/post_v1_extra.py").write_text("EXTRA = 1\n", encoding="utf-8")
        snap_dir = self.tmp / "snap_git_v1"
        r_snap = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/snapshot-prior-release.sh"), str(snap_dir)],
            env=self._base_env(LIVE=str(live), PRIOR_COMMIT=prior_sha),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_snap.returncode, 0, r_snap.stdout + r_snap.stderr)
        snap_man = json.loads((snap_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
        self.assertIn("engine/app/ravencalc/NOTES.md", snap_man["backed_up_code_hashes"])
        self.assertIn("engine/app/post_v1_extra.py", snap_man["added_in_release"])
        self.assertNotIn("engine/api/data/sentinel.sqlite3", snap_man["backed_up_code_hashes"])
        self.assertNotIn("engine/app/data/sigils/renders/sentinel.png", snap_man["backed_up_code_hashes"])

        # Roll back from git snapshot -> removes post_v1_extra.py and preserves runtime sentinels
        r_rb = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts/rollback-react-flask.sh")],
            env=self._base_env(LIVE=str(live), BACKUP=str(snap_dir)),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)
        self.assertFalse((live / "engine/app/post_v1_extra.py").exists())
        self.assertTrue((live / "engine/api/data/sentinel.sqlite3").is_file())
        self.assertTrue((live / "engine/app/data/sigils/renders/sentinel.png").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)

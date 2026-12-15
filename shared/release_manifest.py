"""Canonical release manifest, path guards, snapshot, apply, and rollback engine.

Single source of truth shared by:
  - scripts/deploy-react-flask.sh
  - scripts/snapshot-prior-release.sh
  - scripts/rollback-react-flask.sh
  - scripts/release_manifest_tool.py

Guarantees identical managed file selection (code, non-Python package assets,
web source/config/lockfile, and built web dist) across deploy, snapshot, and
rollback, while strictly excluding live runtime data, secrets, and training trees.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_SCHEMA = "symonstack/release-manifest/v1"
LIVE_PRODUCTION_ROOT = Path("/home/google/SymonStack")

# Explicit top-level & web-config/dependency files managed by a release.
MANAGED_EXPLICIT_FILES: tuple[str, ...] = (
    "portal/flask_app.py",
    "portal/requirements-flask.txt",
    "portal/run_portal.sh",
    "portal/design/symon-design-tokens.json",
    "portal/web/index.html",
    "portal/web/package.json",
    "portal/web/pnpm-lock.yaml",
    "portal/web/vite.config.js",
    "engine/api/app.py",
    "engine/api/dependencies.py",
    "engine/api/schemas.py",
    "engine/api/stdio_server.py",
    "engine/api/webhook_edge.py",
    ".gitignore",
)

# Managed recursive source/asset trees — every non-excluded file (Python AND non-Python).
MANAGED_CODE_TREES: tuple[str, ...] = (
    "shared",
    "engine/app",
    "engine/api/routes",
    "engine/api/hooks",
    "engine/api/migrations",
    "portal/web/src",
    "portal/web/public",
)

WEB_DIST_REL = "portal/web/dist"
NO_PREV_DIST_MARKER = "portal/web/.no_previous_dist"
ABSENT_IN_PRIOR_FILE = ".files-absent-in-prior"
MANIFEST_FILENAME = "release-manifest.json"

# Runtime, customer-data, training, and environment paths NEVER touched by deploy/rollback.
RUNTIME_EXCLUSION_PREFIXES: tuple[str, ...] = (
    "engine/api/data",
    "engine/app/data",
    "engine/storage/minio-data",
    "training",
    "portal/app",
    "portal/web/node_modules",
    "portal/PORT",
    ".deploy-backup",
    ".venv",
    "portal/.venv",
    ".worktrees",
    ".git",
)

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        "node_modules",
        ".venv",
        ".git",
        ".deploy-backup",
        ".worktrees",
    }
)

EXCLUDED_FILE_SUFFIXES: frozenset[str] = frozenset(
    {
        ".pyc",
        ".pyo",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".db-wal",
        ".db-shm",
        ".gguf",
        ".bin",
        ".safetensors",
        ".key",
        ".pem",
        ".p8",
    }
)


class ReleaseGuardError(RuntimeError):
    """Raised when a path guard, exclusion rule, or verification check fails closed."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def normalize_rel(rel: str) -> str:
    raw = str(rel).replace("\\", "/").strip()
    if not raw or raw.startswith("/") or "\x00" in raw:
        raise ReleaseGuardError(f"Unsafe relative path: {rel!r}")
    norm = posixpath.normpath(raw)
    if norm in (".", "..") or norm.startswith("../") or "/../" in norm:
        raise ReleaseGuardError(f"Path traversal refused: {rel!r}")
    return norm


def is_runtime_excluded(rel: str) -> bool:
    norm = normalize_rel(rel)
    parts = norm.split("/")
    for prefix in RUNTIME_EXCLUSION_PREFIXES:
        if norm == prefix or norm.startswith(prefix + "/"):
            return True
    if any(p in EXCLUDED_DIR_NAMES for p in parts[:-1]) or parts[-1] in EXCLUDED_DIR_NAMES:
        return True
    base = parts[-1]
    if base == ".env" or base.startswith(".env."):
        return True
    lower_base = base.lower()
    if any(lower_base.endswith(sfx) for sfx in EXCLUDED_FILE_SUFFIXES):
        return True
    return False


def _is_within(path: Path, ancestor: Path) -> bool:
    try:
        path.relative_to(ancestor)
        return True
    except ValueError:
        return False


def validate_target_paths(
    *,
    live: Path,
    backup: Path | None = None,
    wt: Path | None = None,
) -> tuple[Path, Path | None, Path | None]:
    """Fail-closed target path guards before any filesystem read/write."""
    live_real = Path(os.path.realpath(str(live)))
    backup_real = Path(os.path.realpath(str(backup))) if backup is not None else None
    wt_real = Path(os.path.realpath(str(wt))) if wt is not None else None

    forbid_live = os.environ.get("SYMON_FORBID_LIVE_ROOT", "0").strip() == "1"
    allowed_root_env = os.environ.get("SYMON_RELEASE_ALLOWED_ROOT", "").strip()
    prod_real = Path(os.path.realpath(str(LIVE_PRODUCTION_ROOT)))

    if forbid_live:
        if _is_within(live_real, prod_real):
            raise ReleaseGuardError(
                f"SYMON_FORBID_LIVE_ROOT=1 refused LIVE inside production root: {live_real}"
            )
        if backup_real is not None and _is_within(backup_real, prod_real):
            raise ReleaseGuardError(
                f"SYMON_FORBID_LIVE_ROOT=1 refused BACKUP inside production root: {backup_real}"
            )

    if allowed_root_env:
        allowed_real = Path(os.path.realpath(allowed_root_env))
        if not _is_within(live_real, allowed_real):
            raise ReleaseGuardError(
                f"LIVE ({live_real}) is outside SYMON_RELEASE_ALLOWED_ROOT ({allowed_real})"
            )
        if backup_real is not None and not _is_within(backup_real, allowed_real):
            raise ReleaseGuardError(
                f"BACKUP ({backup_real}) is outside SYMON_RELEASE_ALLOWED_ROOT ({allowed_real})"
            )

    if backup_real is not None:
        if backup_real == live_real:
            raise ReleaseGuardError("BACKUP path cannot equal LIVE path")
        if wt_real is not None and _is_within(wt_real, backup_real):
            raise ReleaseGuardError("WT path cannot be inside BACKUP path")

    return live_real, backup_real, wt_real


def _assert_safe_child(root_real: Path, rel: str, *, allow_missing: bool = True) -> Path:
    norm = normalize_rel(rel)
    if is_runtime_excluded(norm):
        raise ReleaseGuardError(f"Refusing to operate on runtime-excluded path: {norm}")
    candidate = root_real / norm
    # Verify no existing parent symlink escapes root_real
    cur = candidate
    while True:
        if cur.exists() or cur.is_symlink():
            resolved = Path(os.path.realpath(str(cur)))
            if not _is_within(resolved, root_real):
                raise ReleaseGuardError(f"Symlink escape refused for {norm}: {resolved} outside {root_real}")
            if cur == candidate and cur.is_symlink():
                raise ReleaseGuardError(f"Symlink managed file refused: {norm}")
            break
        if cur == root_real:
            break
        cur = cur.parent
    if not allow_missing and not candidate.is_file():
        raise ReleaseGuardError(f"Expected file missing: {candidate}")
    return candidate


def collect_managed_files(root: Path, *, include_dist: bool = False) -> list[str]:
    """Enumerate all managed files under `root` in sorted POSIX relative form."""
    root_real = Path(os.path.realpath(str(root)))
    found: set[str] = set()

    for rel in MANAGED_EXPLICIT_FILES:
        norm = normalize_rel(rel)
        if is_runtime_excluded(norm):
            continue
        p = root_real / norm
        if p.is_file() and not p.is_symlink():
            _assert_safe_child(root_real, norm)
            found.add(norm)

    trees = list(MANAGED_CODE_TREES)
    if include_dist:
        trees.append(WEB_DIST_REL)

    for tree in trees:
        base = root_real / tree
        if not base.is_dir() or base.is_symlink():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dp = Path(dirpath)
            rel_dir = dp.relative_to(root_real).as_posix()
            if is_runtime_excluded(rel_dir):
                dirnames[:] = []
                continue
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in EXCLUDED_DIR_NAMES
                and not (dp / d).is_symlink()
                and not is_runtime_excluded(f"{rel_dir}/{d}")
            )
            for fn in sorted(filenames):
                fp = dp / fn
                if fp.is_symlink() or not fp.is_file():
                    continue
                rel = fp.relative_to(root_real).as_posix()
                if is_runtime_excluded(rel):
                    continue
                found.add(rel)

    return sorted(found)


def collect_dist_files(root: Path) -> list[str]:
    root_real = Path(os.path.realpath(str(root)))
    dist_dir = root_real / WEB_DIST_REL
    if not dist_dir.is_dir() or dist_dir.is_symlink():
        return []
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(dist_dir, followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIR_NAMES and not (dp / d).is_symlink())
        for fn in sorted(filenames):
            fp = dp / fn
            if fp.is_symlink() or not fp.is_file():
                continue
            rel = fp.relative_to(root_real).as_posix()
            if not is_runtime_excluded(rel):
                out.append(rel)
    return sorted(out)


def collect_git_managed_files(repo: Path, commit: str) -> list[str]:
    """Enumerate all managed code/config files at a git commit using the exact same rules."""
    found: set[str] = set()
    for rel in MANAGED_EXPLICIT_FILES:
        norm = normalize_rel(rel)
        if is_runtime_excluded(norm):
            continue
        r = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-e", f"{commit}:{norm}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if r.returncode == 0:
            found.add(norm)
    for tree in MANAGED_CODE_TREES:
        r = subprocess.run(
            ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", commit, tree],
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            continue
        for line in r.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            norm = normalize_rel(line)
            if not is_runtime_excluded(norm):
                found.add(norm)
    return sorted(found)


def plan_release(wt: Path, live: Path) -> dict[str, Any]:
    """Compute exact diff plan between candidate `wt` and target `live`."""
    live_real, _, wt_real = validate_target_paths(live=live, wt=wt)
    assert wt_real is not None
    wt_files = set(collect_managed_files(wt_real, include_dist=False))
    live_files = set(collect_managed_files(live_real, include_dist=False))

    wt_hashes = {rel: sha256_file(wt_real / rel) for rel in sorted(wt_files)}
    live_hashes = {rel: sha256_file(live_real / rel) for rel in sorted(live_files)}

    added = sorted(wt_files - live_files)
    removed = sorted(live_files - wt_files)
    common = sorted(wt_files & live_files)
    replaced = [rel for rel in common if wt_hashes[rel] != live_hashes[rel]]
    unchanged = [rel for rel in common if wt_hashes[rel] == live_hashes[rel]]

    wt_dist = collect_dist_files(wt_real)
    live_dist = collect_dist_files(live_real)
    wt_dist_hashes = {rel: sha256_file(wt_real / rel) for rel in wt_dist}
    live_dist_hashes = {rel: sha256_file(live_real / rel) for rel in live_dist}

    return {
        "schema": MANIFEST_SCHEMA,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "same_tree": wt_real == live_real,
        "managed_explicit_files": list(MANAGED_EXPLICIT_FILES),
        "managed_code_trees": list(MANAGED_CODE_TREES),
        "runtime_exclusions": list(RUNTIME_EXCLUSION_PREFIXES),
        "added_in_release": added,
        "removed_in_release": removed,
        "replaced_in_release": replaced,
        "unchanged_in_release": unchanged,
        "all_wt_code_files": sorted(wt_files),
        "all_live_code_files": sorted(live_files),
        "wt_dist_present": bool(wt_dist),
        "live_dist_present": bool(live_dist),
        "wt_dist_files": wt_dist,
        "live_dist_files": live_dist,
        "live_code_hashes": live_hashes,
        "live_dist_hashes": live_dist_hashes,
        "wt_code_hashes": wt_hashes,
        "wt_dist_hashes": wt_dist_hashes,
        "counts": {
            "wt_code_files": len(wt_files),
            "live_code_files": len(live_files),
            "added": len(added),
            "removed": len(removed),
            "replaced": len(replaced),
            "unchanged": len(unchanged),
            "wt_dist_files": len(wt_dist),
            "live_dist_files": len(live_dist),
        },
    }


def _copy_preserve(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _prune_empty_dirs_under_managed(root_real: Path, removed_rel: str) -> None:
    top_roots = {root_real / t for t in (*MANAGED_CODE_TREES, WEB_DIST_REL)}
    cur = (root_real / removed_rel).parent
    while cur != root_real and cur not in top_roots:
        if not _is_within(cur, root_real):
            break
        try:
            if not any(cur.iterdir()):
                cur.rmdir()
                cur = cur.parent
                continue
        except OSError:
            break
        break


def snapshot_live_release(wt: Path, live: Path, backup: Path) -> dict[str, Any]:
    """Create a complete pre-deploy backup snapshot from `live` using the unified manifest."""
    live_real, backup_real, wt_real = validate_target_paths(live=live, backup=backup, wt=wt)
    assert backup_real is not None and wt_real is not None
    if backup_real.exists() and any(backup_real.iterdir()):
        raise ReleaseGuardError(f"Backup directory already exists and is non-empty: {backup_real}")

    plan = plan_release(wt_real, live_real)
    backup_real.mkdir(parents=True, exist_ok=True)

    backed_up_code: dict[str, str] = {}
    for rel in plan["all_live_code_files"]:
        src = _assert_safe_child(live_real, rel, allow_missing=False)
        dst = backup_real / rel
        _copy_preserve(src, dst)
        backed_up_code[rel] = plan["live_code_hashes"][rel]

    backed_up_dist: dict[str, str] = {}
    if plan["live_dist_present"]:
        for rel in plan["live_dist_files"]:
            src = _assert_safe_child(live_real, rel, allow_missing=False)
            dst = backup_real / rel
            _copy_preserve(src, dst)
            backed_up_dist[rel] = plan["live_dist_hashes"][rel]
    else:
        marker = backup_real / NO_PREV_DIST_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("", encoding="utf-8")

    # Backward-compatible .files-absent-in-prior lists files added by candidate release
    absent_path = backup_real / ABSENT_IN_PRIOR_FILE
    absent_lines = "\n".join(plan["added_in_release"]) + ("\n" if plan["added_in_release"] else "")
    absent_path.write_text(absent_lines, encoding="utf-8")

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "mode": "live-disk",
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_exclusions": list(RUNTIME_EXCLUSION_PREFIXES),
        "managed_explicit_files": list(MANAGED_EXPLICIT_FILES),
        "managed_code_trees": list(MANAGED_CODE_TREES),
        "added_in_release": plan["added_in_release"],
        "removed_in_release": plan["removed_in_release"],
        "replaced_in_release": plan["replaced_in_release"],
        "unchanged_in_release": plan["unchanged_in_release"],
        "backed_up_code_hashes": backed_up_code,
        "web_dist_present": plan["live_dist_present"],
        "backed_up_dist_hashes": backed_up_dist,
        "counts": {
            "backed_up_code": len(backed_up_code),
            "backed_up_dist": len(backed_up_dist),
            "added_in_release": len(plan["added_in_release"]),
            "removed_in_release": len(plan["removed_in_release"]),
            "replaced_in_release": len(plan["replaced_in_release"]),
        },
    }
    (backup_real / MANIFEST_FILENAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def snapshot_prior_commit(live: Path, prior_commit: str, backup: Path, *, head_ref: str = "HEAD") -> dict[str, Any]:
    """Capture a rollback snapshot from `prior_commit` (code/web src) + live disk `portal/web/dist`."""
    live_real, backup_real, _ = validate_target_paths(live=live, backup=backup)
    assert backup_real is not None
    if backup_real.exists():
        raise ReleaseGuardError(f"Snapshot destination already exists: {backup_real}")

    chk = subprocess.run(
        ["git", "-C", str(live_real), "cat-file", "-e", f"{prior_commit}^{{commit}}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if chk.returncode != 0:
        raise ReleaseGuardError(f"PRIOR_COMMIT '{prior_commit}' is not a valid commit in {live_real}")

    prior_files = set(collect_git_managed_files(live_real, prior_commit))
    head_files = set(collect_git_managed_files(live_real, head_ref))
    disk_files = set(collect_managed_files(live_real, include_dist=False))
    added_after_prior = sorted((head_files | disk_files) - prior_files)
    removed_after_prior = sorted(prior_files - (head_files | disk_files))

    backup_real.mkdir(parents=True, exist_ok=True)
    backed_up_code: dict[str, str] = {}
    for rel in sorted(prior_files):
        if is_runtime_excluded(rel):
            continue
        blob = subprocess.check_output(["git", "-C", str(live_real), "show", f"{prior_commit}:{rel}"])
        dst = backup_real / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
        if rel.endswith(".sh"):
            os.chmod(dst, 0o755)
        backed_up_code[rel] = hashlib.sha256(blob).hexdigest()

    live_dist = collect_dist_files(live_real)
    backed_up_dist: dict[str, str] = {}
    if live_dist:
        for rel in live_dist:
            src = _assert_safe_child(live_real, rel, allow_missing=False)
            dst = backup_real / rel
            _copy_preserve(src, dst)
            backed_up_dist[rel] = sha256_file(src)
    else:
        marker = backup_real / NO_PREV_DIST_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("", encoding="utf-8")

    (backup_real / ABSENT_IN_PRIOR_FILE).write_text(
        "\n".join(added_after_prior) + ("\n" if added_after_prior else ""),
        encoding="utf-8",
    )

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "mode": "prior-commit",
        "prior_commit": prior_commit,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_exclusions": list(RUNTIME_EXCLUSION_PREFIXES),
        "managed_explicit_files": list(MANAGED_EXPLICIT_FILES),
        "managed_code_trees": list(MANAGED_CODE_TREES),
        "added_in_release": added_after_prior,
        "removed_in_release": removed_after_prior,
        "backed_up_code_hashes": backed_up_code,
        "web_dist_present": bool(live_dist),
        "backed_up_dist_hashes": backed_up_dist,
        "counts": {
            "backed_up_code": len(backed_up_code),
            "backed_up_dist": len(backed_up_dist),
            "added_in_release": len(added_after_prior),
            "removed_in_release": len(removed_after_prior),
        },
    }
    (backup_real / MANIFEST_FILENAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def apply_release(wt: Path, live: Path, *, fail_after_n: int | None = None) -> dict[str, Any]:
    """Apply candidate managed files & dist from `wt` to `live`, removing deleted managed files."""
    live_real, _, wt_real = validate_target_paths(live=live, wt=wt)
    assert wt_real is not None
    if fail_after_n is not None:
        if os.environ.get("SYMON_FORBID_LIVE_ROOT", "0").strip() != "1" or not os.environ.get("SYMON_RELEASE_ALLOWED_ROOT", "").strip():
            raise ReleaseGuardError(
                "Partial failure injection (SYMON_DEPLOY_FAIL_AFTER_N) is only permitted under "
                "SYMON_FORBID_LIVE_ROOT=1 and SYMON_RELEASE_ALLOWED_ROOT=<tmp>"
            )

    plan = plan_release(wt_real, live_real)
    if plan["same_tree"]:
        return {"ok": True, "same_tree": True, "written": 0, "removed": 0}

    written = 0
    removed = 0
    to_write = sorted(set(plan["replaced_in_release"]) | set(plan["added_in_release"]))
    for rel in to_write:
        src = _assert_safe_child(wt_real, rel, allow_missing=False)
        dst = _assert_safe_child(live_real, rel, allow_missing=True)
        _copy_preserve(src, dst)
        written += 1
        if fail_after_n is not None and written >= fail_after_n:
            raise ReleaseGuardError(f"Injected partial deploy failure after writing {written} file(s) (last: {rel})")

    for rel in plan["removed_in_release"]:
        dst = _assert_safe_child(live_real, rel, allow_missing=True)
        if dst.is_file():
            dst.unlink()
            _prune_empty_dirs_under_managed(live_real, rel)
            removed += 1

    # Replace portal/web/dist wholesale when present in candidate
    if plan["wt_dist_present"]:
        live_dist_dir = live_real / WEB_DIST_REL
        if live_dist_dir.exists():
            shutil.rmtree(live_dist_dir)
        for rel in plan["wt_dist_files"]:
            src = _assert_safe_child(wt_real, rel, allow_missing=False)
            dst = _assert_safe_child(live_real, rel, allow_missing=True)
            _copy_preserve(src, dst)
            written += 1
            if fail_after_n is not None and written >= fail_after_n:
                raise ReleaseGuardError(f"Injected partial deploy failure during web dist after {written} file(s) (last: {rel})")

    return {
        "ok": True,
        "same_tree": False,
        "written": written,
        "removed": removed,
        "dist_files": len(plan["wt_dist_files"]),
    }


def rollback_release(live: Path, backup: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Restore `live` to exact pre-deploy state from `backup`, removing added files and verifying SHA-256."""
    live_real, backup_real, _ = validate_target_paths(live=live, backup=backup)
    assert backup_real is not None
    if not backup_real.is_dir():
        raise ReleaseGuardError(f"Backup directory missing: {backup_real}")

    manifest_path = backup_real / MANIFEST_FILENAME
    has_manifest = manifest_path.is_file()

    if has_manifest:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        code_hashes: dict[str, str] = dict(manifest.get("backed_up_code_hashes") or {})
        dist_hashes: dict[str, str] = dict(manifest.get("backed_up_dist_hashes") or {})
        added_to_remove: list[str] = [normalize_rel(p) for p in (manifest.get("added_in_release") or [])]
        web_dist_present = bool(manifest.get("web_dist_present"))
        has_no_prev_dist = not web_dist_present
        files_to_restore = sorted(code_hashes.keys())
        dist_files_to_restore = sorted(dist_hashes.keys())
    else:
        # Backward-compatible mode for legacy backup directories (e.g. scripts/test-preflight.sh)
        code_hashes = {}
        dist_hashes = {}
        files_to_restore = []
        for dirpath, dirnames, filenames in os.walk(backup_real, followlinks=False):
            dp = Path(dirpath)
            dirnames[:] = sorted(dirnames)
            for fn in sorted(filenames):
                fp = dp / fn
                rel = fp.relative_to(backup_real).as_posix()
                if rel in (NO_PREV_DIST_MARKER, ABSENT_IN_PRIOR_FILE, MANIFEST_FILENAME):
                    continue
                if rel.startswith(WEB_DIST_REL + "/"):
                    continue
                if not is_runtime_excluded(rel):
                    files_to_restore.append(rel)
        files_to_restore.sort()
        dist_files_to_restore = collect_dist_files(backup_real)
        web_dist_present = (backup_real / WEB_DIST_REL).is_dir()
        has_no_prev_dist = (backup_real / NO_PREV_DIST_MARKER).is_file()
        added_to_remove = []
        absent_file = backup_real / ABSENT_IN_PRIOR_FILE
        if absent_file.is_file():
            for ln in absent_file.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if ln:
                    added_to_remove.append(normalize_rel(ln))

    # Also detect any unexpected managed files currently in `live` that were NOT in pre-deploy manifest
    extra_added: list[str] = []
    if has_manifest:
        live_now = set(collect_managed_files(live_real, include_dist=False))
        extra_added = sorted(live_now - set(code_hashes.keys()))
    all_to_remove = sorted(set(added_to_remove) | set(extra_added))

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "manifest_backed": has_manifest,
            "files_to_restore": files_to_restore,
            "files_to_remove": all_to_remove,
            "web_dist_action": "replace" if web_dist_present else ("remove" if has_no_prev_dist else "untouched"),
            "dist_files_to_restore": len(dist_files_to_restore),
        }

    # 1. Remove every file added in the candidate release (even if deploy failed partway through)
    removed_actual: list[str] = []
    for rel in all_to_remove:
        dst = _assert_safe_child(live_real, rel, allow_missing=True)
        if dst.is_file():
            dst.unlink()
            _prune_empty_dirs_under_managed(live_real, rel)
            removed_actual.append(rel)

    # 2. Restore every backed-up code/config/web-src file
    for rel in files_to_restore:
        src = backup_real / rel
        if not src.is_file():
            raise ReleaseGuardError(f"Backup missing expected file: {rel}")
        dst = _assert_safe_child(live_real, rel, allow_missing=True)
        _copy_preserve(src, dst)

    # 3. Restore or remove portal/web/dist wholesale
    live_dist_dir = live_real / WEB_DIST_REL
    if web_dist_present:
        if live_dist_dir.exists():
            shutil.rmtree(live_dist_dir)
        for rel in dist_files_to_restore:
            src = backup_real / rel
            dst = _assert_safe_child(live_real, rel, allow_missing=True)
            _copy_preserve(src, dst)
        if not dist_files_to_restore and (backup_real / WEB_DIST_REL).is_dir():
            live_dist_dir.mkdir(parents=True, exist_ok=True)
    elif has_no_prev_dist:
        if live_dist_dir.exists():
            shutil.rmtree(live_dist_dir)

    # 4. Verify restored SHA-256 hashes against manifest (fail closed on any mismatch)
    mismatches: list[str] = []
    if has_manifest:
        for rel, exp_sha in code_hashes.items():
            p = live_real / rel
            if not p.is_file() or sha256_file(p) != exp_sha:
                mismatches.append(rel)
        for rel, exp_sha in dist_hashes.items():
            p = live_real / rel
            if not p.is_file() or sha256_file(p) != exp_sha:
                mismatches.append(rel)
        # Verify zero remaining added files exist
        for rel in all_to_remove:
            if (live_real / rel).exists():
                mismatches.append(f"unexpected-present:{rel}")
        if mismatches:
            raise ReleaseGuardError(f"Post-rollback verification failed for {len(mismatches)} path(s): {mismatches[:10]}")

    return {
        "ok": True,
        "dry_run": False,
        "manifest_backed": has_manifest,
        "restored_code_files": len(files_to_restore),
        "restored_dist_files": len(dist_files_to_restore),
        "removed_added_files": removed_actual,
        "verified_hashes": len(code_hashes) + len(dist_hashes) if has_manifest else 0,
    }

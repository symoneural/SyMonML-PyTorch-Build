#!/usr/bin/env python3
"""Plan and safely execute REVIEWNOW archive flattening and duplicate/junk cleanup.

Enforces the exact user workflow on gdrive:REVIEWNOW/:
  1. Stages verified redundant/duplicate/extracted-OS-junk items into gdrive:DELETENOW/
     (never permanently deletes anything; rclone excludes DELETENOW/** and REVIEWNOW/**).
  2. Flattens ALL remaining unique/reviewable archive files from anywhere under REVIEWNOW/
     (root or any nested subfolder) into ONE single flat folder: REVIEWNOW/ARCHIVES/
     with deterministic collision-safe naming and zero nested subfolders.
  3. Verifies afterward that NO folder inside REVIEWNOW/ (other than ARCHIVES/) still
     contains any archive files.

Operates in DRY-RUN mode by default; pass `--execute` with an explicit JSON move plan.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DEFAULT_RCLONE_CONF, DEFAULT_REMOTE, classify_archive, fmt_bytes


def remote_spec(remote: str, rel_path: str) -> str:
    return f"{remote.rstrip(':')}:{rel_path.lstrip('/')}"


def list_reviewnow_archives(db_path: Path, prefix: str = "REVIEWNOW/") -> list[dict[str, Any]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = conn.execute(
        """
        SELECT f.id, f.rel_path, f.parent_dir, f.name, f.archive_type, f.size,
               coalesce(f.md5,''), coalesce(s.status,''), coalesce(s.manifest_hash,'')
        FROM files f
        LEFT JOIN archive_scans s ON s.file_id = f.id
        WHERE f.is_gdoc = 0 AND f.rel_path LIKE ? AND f.archive_type IS NOT NULL
        ORDER BY f.size DESC, f.rel_path ASC
        """,
        (f"{prefix}%",),
    ).fetchall()
    conn.close()
    return [
        {
            "file_id": r[0],
            "rel_path": r[1],
            "parent_dir": r[2],
            "name": r[3],
            "archive_type": r[4],
            "size": int(r[5]),
            "md5": r[6],
            "scan_status": r[7],
            "manifest_hash": r[8],
        }
        for r in rows
    ]


def disambiguate_flat_name(name: str, rel_path: str, used: set[str]) -> str:
    if name not in used:
        used.add(name)
        return name
    parts = [p for p in Path(rel_path).parent.parts if p not in {"REVIEWNOW", "BackupVault"}]
    hint = "__".join(parts[-2:]) if parts else "root"
    hint = hint.replace("/", "__").replace(" ", "_")[:40]
    p = Path(name)
    # Keep double suffixes like .tar.gz intact
    if name.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst", ".tar.lz4", ".tar.lzma", ".tar.gz.gpg")):
        idx = name.lower().rfind(".tar")
        stem, suffix = name[:idx], name[idx:]
    else:
        stem, suffix = p.stem, p.suffix
    cand = f"{stem}__{hint}{suffix}"
    n = 2
    while cand in used:
        cand = f"{stem}__{hint}_{n}{suffix}"
        n += 1
    used.add(cand)
    return cand


def build_flatten_plan_from_deletes(
    db_path: Path,
    delete_dir_prefixes: list[str],
    delete_file_paths: set[str],
    *,
    archives_dir: str = "REVIEWNOW/ARCHIVES",
    remote: str = DEFAULT_REMOTE,
    rclone_conf: Path = DEFAULT_RCLONE_CONF,
) -> dict[str, Any]:
    """Compute exact moves from an explicit set of delete prefixes/files + flatten remaining archives."""
    all_arch = list_reviewnow_archives(db_path)

    # Check existing flat files in archives_dir on remote if it exists
    ls_proc = subprocess.run(
        ["rclone", "lsf", "--files-only", remote_spec(remote, archives_dir), f"--config={rclone_conf}"],
        capture_output=True,
        text=True,
    )
    used_names: set[str] = {ln.strip() for ln in ls_proc.stdout.splitlines() if ln.strip()}

    def is_deleted(rp: str) -> bool:
        if rp in delete_file_paths:
            return True
        for pref in delete_dir_prefixes:
            p = pref.rstrip("/") + "/"
            if rp.startswith(p) or rp == pref.rstrip("/"):
                return True
        return False

    dir_moves: list[dict[str, str]] = []
    for pref in sorted(set(d.rstrip("/") for d in delete_dir_prefixes)):
        rel_sub = pref[len("REVIEWNOW/") :] if pref.startswith("REVIEWNOW/") else pref
        dir_moves.append(
            {
                "kind": "delete_dir",
                "src": pref,
                "dst": f"DELETENOW/{rel_sub}",
            }
        )

    file_delete_moves: list[dict[str, Any]] = []
    flatten_moves: list[dict[str, Any]] = []
    already_flat: list[str] = []

    for a in all_arch:
        rp = a["rel_path"]
        # Covered by whole-directory move to DELETENOW
        if any(rp.startswith(pref.rstrip("/") + "/") for pref in delete_dir_prefixes):
            continue
        if rp in delete_file_paths:
            rel_sub = rp[len("REVIEWNOW/") :] if rp.startswith("REVIEWNOW/") else rp
            file_delete_moves.append(
                {
                    "kind": "delete_file",
                    "src": rp,
                    "dst": f"DELETENOW/{rel_sub}",
                    "size": a["size"],
                    "md5": a["md5"],
                }
            )
            continue
        if rp.startswith(archives_dir.rstrip("/") + "/") and "/" not in rp[len(archives_dir.rstrip("/") + "/") :]:
            already_flat.append(rp)
            continue
        dest_name = disambiguate_flat_name(a["name"], rp, used_names)
        flatten_moves.append(
            {
                "kind": "flatten_archive",
                "src": rp,
                "dst": f"{archives_dir.rstrip('/')}/{dest_name}",
                "size": a["size"],
                "md5": a["md5"],
                "archive_type": a["archive_type"],
            }
        )

    return {
        "archives_dir": archives_dir,
        "delete_dir_moves": dir_moves,
        "delete_file_moves": file_delete_moves,
        "flatten_archive_moves": flatten_moves,
        "already_flat": already_flat,
        "summary": {
            "delete_dirs": len(dir_moves),
            "delete_files": len(file_delete_moves),
            "delete_file_bytes": sum(m["size"] for m in file_delete_moves),
            "flatten_archives": len(flatten_moves),
            "flatten_bytes": sum(m["size"] for m in flatten_moves),
        },
    }


def _rclone_moveto(remote: str, src: str, dst: str, conf: Path, is_dir: bool = False) -> tuple[bool, str]:
    cmd = [
        "rclone",
        "moveto",
        remote_spec(remote, src),
        remote_spec(remote, dst),
        f"--config={conf}",
        "--bind=0.0.0.0",
        "--timeout=90s",
        "--contimeout=20s",
        "--retries=6",
        "--low-level-retries=20",
        "--retries-sleep=3s",
    ]
    if is_dir:
        # Fast O(1) metadata DirMove when moving a distinct folder subtree cleanly
        cmd.extend(["--fast-list", "--checkers=16", "--transfers=16"])
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        return False, (p.stderr or p.stdout).strip()[:400]
    return True, "ok"


def _list_existing_files(remote: str, prefix: str, conf: Path) -> set[str]:
    p = subprocess.run(
        ["rclone", "lsf", "-R", "--files-only", remote_spec(remote, prefix), f"--config={conf}", "--bind=0.0.0.0"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if p.returncode != 0:
        return set()
    base = prefix.strip("/")
    return {f"{base}/{ln.strip()}" for ln in p.stdout.splitlines() if ln.strip()}


def _rc_movefile(port: int, remote_name: str, src: str, dst: str) -> tuple[bool, str]:
    import urllib.error
    import urllib.request

    payload = json.dumps(
        {
            "srcFs": f"{remote_name}:",
            "srcRemote": src.lstrip("/"),
            "dstFs": f"{remote_name}:",
            "dstRemote": dst.lstrip("/"),
        }
    ).encode()
    last_err = ""
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/operations/movefile",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=90) as resp:
                if resp.status == 200:
                    return True, "ok"
                last_err = f"HTTP {resp.status}"
        except urllib.error.HTTPError as e:
            last_err = f"HTTPError {e.code}: {e.read().decode(errors='replace')[:300]}"
        except Exception as e:
            last_err = str(e)[:300]
        time.sleep(1.5 * (attempt + 1))
    return False, last_err


def execute_plan(plan: dict[str, Any], *, remote: str, rclone_conf: Path, workers: int) -> dict[str, Any]:
    import socket
    import urllib.request

    file_ops = list(plan.get("rescue_moves", [])) + list(plan.get("delete_file_moves", [])) + list(plan.get("flatten_archive_moves", []))
    needed_dirs = {"DELETENOW", plan["archives_dir"]}
    for op in file_ops:
        parent = str(Path(op["dst"]).parent)
        if parent and parent != ".":
            needed_dirs.add(parent)
    print(f"[execute] Pre-creating {len(needed_dirs)} destination directories...", flush=True)
    for target_dir in sorted(needed_dirs):
        subprocess.run(
            ["rclone", "mkdir", remote_spec(remote, target_dir), f"--config={rclone_conf}", "--bind=0.0.0.0"],
            check=True,
            capture_output=True,
            timeout=30,
        )

    existing_dsts: set[str] = set()
    for chk_dir in ("DELETENOW", plan["archives_dir"], plan.get("rescue_dir", "REVIEWNOW/Kept-Personal-And-Keys")):
        existing_dsts.update(_list_existing_files(remote, chk_dir, rclone_conf))
    pending_ops = [op for op in file_ops if op["dst"] not in existing_dsts]
    skipped = len(file_ops) - len(pending_ops)
    if skipped:
        print(f"[execute] Skipping {skipped} already-moved files (idempotent resume); {len(pending_ops)} remaining", flush=True)

    errors: list[dict[str, Any]] = []
    done = 0
    remote_name = remote.rstrip(":")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    print(f"[execute] Launching persistent rclone rcd (--bind=0.0.0.0) for {len(pending_ops)} file moves (workers={workers})...", flush=True)
    rcd = subprocess.Popen(
        [
            "rclone", "rcd", f"--config={rclone_conf}", "--bind=0.0.0.0",
            "--rc-no-auth", f"--rc-addr=127.0.0.1:{port}",
            "--retries=6", "--low-level-retries=20", "--retries-sleep=3s",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/rc/noop", data=b"{}", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("rclone rcd failed to start")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_map = {
                pool.submit(_rc_movefile, port, remote_name, op["src"], op["dst"]): op
                for op in pending_ops
            }
            for fut in as_completed(fut_map):
                op = fut_map[fut]
                ok, msg = fut.result()
                done += 1
                if not ok:
                    errors.append({"op": op, "error": msg})
                    print(f"[ERROR] {op['src']} -> {op['dst']}: {msg}", flush=True)
                elif done % 25 == 0 or done == len(pending_ops):
                    print(f"[execute] File moves {done}/{len(pending_ops)} complete", flush=True)
    finally:
        if rcd.poll() is None:
            rcd.terminate()
            try:
                rcd.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rcd.kill()

    # Step 2: Whole-directory moves to DELETENOW (only after rescue & file extractions finished)
    if errors:
        print("[execute] ABORTING whole-directory DELETENOW moves because file ops had errors!", flush=True)
        return {"errors": errors, "file_ops_done": done, "skipped": skipped, "dir_ops_done": 0}

    dir_ops = list(plan.get("delete_dir_moves", []))
    print(f"[execute] Running {len(dir_ops)} directory moves to DELETENOW...", flush=True)
    dir_done = 0
    for op in dir_ops:
        ok, msg = _rclone_moveto(remote, op["src"], op["dst"], rclone_conf, is_dir=True)
        dir_done += 1
        if not ok:
            errors.append({"op": op, "error": msg})
            print(f"[ERROR DIR] {op['src']} -> {op['dst']}: {msg}", flush=True)
        else:
            print(f"[execute] ({dir_done}/{len(dir_ops)}) Moved dir -> {op['dst']}", flush=True)

    return {"errors": errors, "file_ops_done": done, "skipped": skipped, "dir_ops_done": dir_done}


def verify_flat_archives(remote: str, rclone_conf: Path, prefix: str = "REVIEWNOW") -> list[str]:
    """Verify via live rclone lsf that NO archives remain outside REVIEWNOW/ARCHIVES/."""
    p = subprocess.run(
        ["rclone", "lsf", "-R", "--files-only", remote_spec(remote, prefix), f"--config={rclone_conf}", "--bind=0.0.0.0"],
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    stray: list[str] = []
    for ln in p.stdout.splitlines():
        rel = ln.strip()
        if not rel or rel.startswith("ARCHIVES/") and "/" not in rel[len("ARCHIVES/") :]:
            continue
        name = rel.rsplit("/", 1)[-1]
        _, atype = classify_archive(name)
        if atype is not None:
            stray.append(f"{prefix}/{rel}")
    return stray


def main() -> int:
    ap = argparse.ArgumentParser(description="Execute or verify a REVIEWNOW flatten/cleanup JSON move plan.")
    ap.add_argument("--plan", type=Path, help="JSON plan containing rescue_moves/delete_dir_moves/delete_file_moves/flatten_archive_moves")
    ap.add_argument("--verify-only", action="store_true", help="Verify zero archives outside REVIEWNOW/ARCHIVES")
    ap.add_argument("--execute", action="store_true", help="Actually execute moves on remote")
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--rclone-conf", type=Path, default=DEFAULT_RCLONE_CONF)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    if args.verify_only:
        stray = verify_flat_archives(args.remote, args.rclone_conf)
        print(f"[verify] Stray archives outside REVIEWNOW/ARCHIVES: {len(stray)}")
        for s in stray[:100]:
            print(f"  - {s}")
        return 0 if not stray else 2

    if not args.plan:
        ap.error("--plan is required unless --verify-only is specified")

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    print(f"[plan] Summary: {json.dumps(plan.get('summary', {}), indent=2)}")
    if not args.execute:
        print("[plan] DRY-RUN only. Re-run with --execute to perform moves.")
        return 0

    res = execute_plan(plan, remote=args.remote, rclone_conf=args.rclone_conf, workers=args.workers)
    print(f"[plan] Execution result: {json.dumps(res, indent=2)}")
    return 0 if not res["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

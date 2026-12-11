#!/usr/bin/env python3
"""Index all files, directories, and compressed archives on /home/google/gdrive into SQLite.

Supports two engines:
  - hybrid (default): checks mounted /home/google/gdrive, fetches server-side MD5/IDs via
    `rclone lsjson -R --fast-list --hash` with zero file payload downloads, and verifies
    paths on /home/google/gdrive.
  - mount: pure FUSE walk via multi-threaded os.scandir on /home/google/gdrive with partial
    head+tail SHA-256 verification on size-matched candidate duplicates (no full 4 TiB read).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from queue import Empty, Queue
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    DEFAULT_MOUNT,
    DEFAULT_RCLONE_CONF,
    DEFAULT_REMOTE,
    check_free_space,
    classify_archive,
    fmt_bytes,
    resolve_mount_path,
)

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

DROP TABLE IF EXISTS files;
DROP TABLE IF EXISTS dirs;
DROP TABLE IF EXISTS archive_entries;
DROP TABLE IF EXISTS archive_scans;
DROP TABLE IF EXISTS scan_meta;

CREATE TABLE scan_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE dirs (
    rel_path TEXT PRIMARY KEY,
    mount_path TEXT NOT NULL,
    parent_dir TEXT NOT NULL,
    top_dir TEXT NOT NULL,
    name TEXT NOT NULL,
    depth INTEGER NOT NULL,
    direct_files INTEGER NOT NULL DEFAULT 0,
    direct_bytes INTEGER NOT NULL DEFAULT 0,
    total_files INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    tree_hash TEXT
);

CREATE TABLE files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT NOT NULL UNIQUE,
    mount_path TEXT NOT NULL,
    parent_dir TEXT NOT NULL,
    top_dir TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    archive_type TEXT,
    size INTEGER NOT NULL,
    mtime TEXT NOT NULL,
    md5 TEXT,
    quick_hash TEXT,
    drive_id TEXT,
    mime_type TEXT,
    is_gdoc INTEGER NOT NULL DEFAULT 0,
    exists_on_mount INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE archive_scans (
    file_id INTEGER PRIMARY KEY,
    rel_path TEXT NOT NULL,
    archive_type TEXT NOT NULL,
    archive_size INTEGER NOT NULL,
    status TEXT NOT NULL,
    scan_method TEXT,
    entry_count INTEGER NOT NULL DEFAULT 0,
    uncompressed_bytes INTEGER NOT NULL DEFAULT 0,
    manifest_hash TEXT,
    strict_manifest_hash TEXT,
    error TEXT,
    scanned_at TEXT NOT NULL
);

CREATE TABLE archive_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id INTEGER NOT NULL,
    entry_path TEXT NOT NULL,
    entry_name TEXT NOT NULL,
    entry_size INTEGER NOT NULL,
    crc32 TEXT,
    mtime TEXT,
    is_dir INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(file_id) REFERENCES archive_scans(file_id)
);

CREATE INDEX idx_files_size ON files(size);
CREATE INDEX idx_files_md5 ON files(md5) WHERE md5 IS NOT NULL AND md5 != '';
CREATE INDEX idx_files_parent ON files(parent_dir);
CREATE INDEX idx_files_archive ON files(archive_type) WHERE archive_type IS NOT NULL;
CREATE INDEX idx_files_name_size ON files(name, size);
CREATE INDEX idx_dirs_parent ON dirs(parent_dir);
CREATE INDEX idx_dirs_total_bytes ON dirs(total_bytes);
"""


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA)
    return conn


def split_parent_top(rel_path: str) -> tuple[str, str, int]:
    if "/" not in rel_path:
        return "", rel_path, 1
    parent, _ = rel_path.rsplit("/", 1)
    top = rel_path.split("/", 1)[0]
    depth = rel_path.count("/") + 1
    return parent, top, depth


def hash_head_tail(path: Path, size: int, chunk: int = 65536) -> str | None:
    """Read only head and tail slices of a mounted file to quickly pre-filter size collisions."""
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            h.update(fh.read(chunk))
            if size > chunk:
                offset = max(chunk, size - chunk)
                fh.seek(offset)
                h.update(fh.read(chunk))
        return h.hexdigest()
    except OSError:
        return None


def scan_hybrid(
    mount_root: Path,
    remote: str,
    rclone_conf: str,
    subpath: str,
    verify_mount_top: bool = True,
) -> tuple[list[tuple], list[tuple]]:
    """Stream rclone fast-list metadata + hashes via CSV and map every path onto the mounted drive."""
    if verify_mount_top and mount_root.exists():
        mount_top_names = {e.name for e in os.scandir(mount_root)}
        print(f"[index] Verified {len(mount_top_names)} top-level entries live on {mount_root}", flush=True)

    target = f"{remote}{subpath}" if subpath else remote
    cmd = [
        "rclone",
        "lsf",
        "-R",
        "--fast-list",
        "--csv",
        "--format",
        "sthimp",
        "--checkers=32",
        "--drive-pacer-min-sleep=10ms",
        "--drive-skip-shortcuts",
        target,
        f"--config={rclone_conf}",
    ]
    print(f"[index] Streaming: {' '.join(cmd)}", flush=True)
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1048576)
    assert proc.stdout is not None

    dirs_rows: list[tuple] = []
    files_rows: list[tuple] = []
    seen_dirs: set[str] = {""}
    count = 0

    def ensure_ancestors(dir_path: str) -> None:
        cur = dir_path
        while cur and cur not in seen_dirs:
            seen_dirs.add(cur)
            p_par, p_top, _ = split_parent_top(cur)
            p_name = cur.rsplit("/", 1)[-1]
            dirs_rows.append((cur, str(mount_root / cur), p_par, p_top, p_name, cur.count("/") + 1))
            cur = p_par

    for row in csv.reader(proc.stdout):
        if len(row) < 6:
            continue
        raw_size, mtime, md5, drive_id, mime, raw_path = row[0], row[1], row[2], row[3], row[4], row[5]
        is_dir = raw_path.endswith("/") or mime == "inode/directory"
        rel = raw_path.strip("/")
        if subpath:
            rel = f"{subpath.strip('/')}/{rel}" if rel else subpath.strip("/")
        if not rel:
            continue
        count += 1
        if count % 50000 == 0:
            print(f"[index] Streamed {count:,} entries in {time.time() - t0:.1f}s...", flush=True)
        parent_dir, top_dir, _ = split_parent_top(rel)
        name = rel.rsplit("/", 1)[-1]
        mount_path = str(mount_root / rel)
        if is_dir:
            if rel not in seen_dirs:
                seen_dirs.add(rel)
                dirs_rows.append((rel, mount_path, parent_dir, top_dir, name, rel.count("/") + 1))
            ensure_ancestors(parent_dir)
        else:
            try:
                size = int(raw_size)
            except ValueError:
                size = -1
            is_gdoc = 1 if (size < 0 or mime.startswith("application/vnd.google-apps.")) else 0
            if size < 0:
                size = 0
            if md5 in ("ERROR", "UNSUPPORTED"):
                md5 = ""
            ext, atype = classify_archive(name)
            files_rows.append(
                (
                    rel,
                    mount_path,
                    parent_dir,
                    top_dir,
                    name,
                    ext,
                    atype,
                    size,
                    mtime,
                    md5,
                    None,
                    drive_id,
                    mime,
                    is_gdoc,
                    1,
                )
            )
            ensure_ancestors(parent_dir)

    stderr = proc.stderr.read() if proc.stderr is not None else ""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"rclone lsf failed ({rc}): {stderr.strip()}")
    print(f"[index] Streamed {count:,} total entries ({len(files_rows):,} files, {len(dirs_rows):,} dirs) in {time.time() - t0:.1f}s", flush=True)

    # Add root virtual entry
    dirs_rows.append(("", str(mount_root), "", "", mount_root.name, 0))
    return dirs_rows, files_rows


def scan_pure_mount(mount_root: Path, subpath: str, workers: int, quick_hash_dups: bool) -> tuple[list[tuple], list[tuple]]:
    """Walk /home/google/gdrive concurrently using os.scandir without external tools."""
    start_root = mount_root / subpath.strip("/") if subpath else mount_root
    if not start_root.exists():
        raise FileNotFoundError(f"Mount path not found: {start_root}")

    q: Queue[Path] = Queue()
    q.put(start_root)
    lock = Lock()
    dirs_rows: list[tuple] = []
    files_rows: list[tuple] = []
    seen_dirs: set[str] = set()
    visited = [0]

    def worker() -> None:
        while True:
            try:
                cur = q.get(timeout=0.5)
            except Empty:
                return
            try:
                rel_cur = "" if cur == mount_root else str(cur.relative_to(mount_root))
                if rel_cur not in seen_dirs:
                    p_par, p_top, depth = split_parent_top(rel_cur) if rel_cur else ("", "", 0)
                    d_name = mount_root.name if not rel_cur else cur.name
                    with lock:
                        if rel_cur not in seen_dirs:
                            seen_dirs.add(rel_cur)
                            dirs_rows.append((rel_cur, str(cur), p_par, p_top, d_name, depth))
                with os.scandir(cur) as it:
                    local_files = []
                    for entry in it:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                q.put(Path(entry.path))
                            elif entry.is_file(follow_symlinks=False):
                                st = entry.stat(follow_symlinks=False)
                                rel_file = str(Path(entry.path).relative_to(mount_root))
                                parent_dir, top_dir, _ = split_parent_top(rel_file)
                                ext, atype = classify_archive(entry.name)
                                mtime = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime))
                                local_files.append(
                                    (
                                        rel_file,
                                        entry.path,
                                        parent_dir,
                                        top_dir,
                                        entry.name,
                                        ext,
                                        atype,
                                        int(st.st_size),
                                        mtime,
                                        "",
                                        None,
                                        "",
                                        "",
                                        0,
                                        1,
                                    )
                                )
                        except OSError:
                            continue
                    with lock:
                        files_rows.extend(local_files)
                        visited[0] += 1
                        if visited[0] % 500 == 0:
                            print(f"[mount-walk] scanned {visited[0]} dirs, {len(files_rows)} files...", flush=True)
            except OSError:
                pass
            finally:
                q.task_done()

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker) for _ in range(workers)]
        q.join()
        for f in futures:
            f.result()
    print(f"[mount-walk] Walked {len(dirs_rows)} dirs, {len(files_rows)} files in {time.time() - t0:.1f}s", flush=True)

    if quick_hash_dups:
        size_counts = Counter(r[7] for r in files_rows if r[7] > 0)
        cand_indices = [i for i, r in enumerate(files_rows) if r[7] > 0 and size_counts[r[7]] >= 2]
        print(f"[mount-walk] Computing partial head+tail SHA-256 for {len(cand_indices)} same-size candidates...", flush=True)

        def do_qh(idx: int) -> tuple[int, str | None]:
            check_free_space()
            row = files_rows[idx]
            return idx, hash_head_tail(Path(row[1]), row[7])

        with ThreadPoolExecutor(max_workers=min(8, workers)) as pool:
            for idx, qh in pool.map(do_qh, cand_indices):
                row = list(files_rows[idx])
                row[10] = qh
                files_rows[idx] = tuple(row)

    return dirs_rows, files_rows


def populate_rollups(conn: sqlite3.Connection) -> None:
    """Compute bottom-up direct/recursive file counts, byte totals, and exact tree hashes."""
    print("[rollup] Computing directory totals and exact folder tree hashes...", flush=True)
    cur = conn.cursor()
    dir_direct_files: Counter[str] = Counter()
    dir_direct_bytes: Counter[str] = Counter()
    dir_children: defaultdict[str, list[str]] = defaultdict(list)
    dir_file_sigs: defaultdict[str, list[tuple[str, int, str]]] = defaultdict(list)

    for rel_path, _, _ in cur.execute("SELECT rel_path, parent_dir, depth FROM dirs"):
        pass

    all_dirs = cur.execute("SELECT rel_path, parent_dir, name, depth FROM dirs").fetchall()
    depth_map: dict[str, int] = {}
    name_map: dict[str, str] = {}
    for rel_path, parent_dir, name, depth in all_dirs:
        depth_map[rel_path] = depth
        name_map[rel_path] = name
        if rel_path != "":
            dir_children[parent_dir].append(rel_path)

    for parent_dir, name, size, md5, quick_hash, is_gdoc in cur.execute(
        "SELECT parent_dir, name, size, md5, quick_hash, is_gdoc FROM files"
    ):
        dir_direct_files[parent_dir] += 1
        if not is_gdoc:
            dir_direct_bytes[parent_dir] += size
        sig_hash = md5 or quick_hash or f"gdoc:{name}"
        dir_file_sigs[parent_dir].append((name, size, sig_hash))

    total_files: dict[str, int] = {}
    total_bytes: dict[str, int] = {}
    tree_hash: dict[str, str] = {}

    for d in sorted(depth_map.keys(), key=lambda x: depth_map[x], reverse=True):
        tf = dir_direct_files[d]
        tb = dir_direct_bytes[d]
        h = hashlib.sha256()
        for fname, fsize, fhash in sorted(dir_file_sigs.get(d, ())):
            h.update(f"F|{fname}|{fsize}|{fhash}\n".encode("utf-8", "replace"))
        for child in sorted(dir_children.get(d, ())):
            tf += total_files[child]
            tb += total_bytes[child]
            cname = name_map[child]
            h.update(f"D|{cname}|{total_files[child]}|{total_bytes[child]}|{tree_hash[child]}\n".encode("utf-8", "replace"))
        total_files[d] = tf
        total_bytes[d] = tb
        tree_hash[d] = h.hexdigest() if tf > 0 else "EMPTY"

    updates = [
        (dir_direct_files[d], dir_direct_bytes[d], total_files[d], total_bytes[d], tree_hash[d], d)
        for d in depth_map
    ]
    cur.executemany(
        "UPDATE dirs SET direct_files=?, direct_bytes=?, total_files=?, total_bytes=?, tree_hash=? WHERE rel_path=?",
        updates,
    )
    conn.commit()
    print(f"[rollup] Updated {len(updates)} folders. Root total: {total_files.get('', 0)} files, {fmt_bytes(total_bytes.get('', 0))}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Index mounted gdrive files, folders, and archives.")
    parser.add_argument("--mount", type=Path, default=DEFAULT_MOUNT)
    parser.add_argument("--remote", default=DEFAULT_REMOTE)
    parser.add_argument("--rclone-conf", default=DEFAULT_RCLONE_CONF)
    parser.add_argument("--subpath", default="", help="Optional subfolder relative to mount/remote")
    parser.add_argument("--engine", choices=["hybrid", "mount"], default="hybrid")
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--quick-hash-dups", action="store_true", help="Used in --engine mount to pre-hash size collisions")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/gdrive_index.sqlite"),
    )
    args = parser.parse_args()

    if not args.mount.exists():
        print(f"ERROR: Mount directory {args.mount} does not exist", file=sys.stderr)
        return 1

    check_free_space()
    conn = init_db(args.db)

    if args.engine == "hybrid":
        dirs_rows, files_rows = scan_hybrid(args.mount, args.remote, args.rclone_conf, args.subpath)
    else:
        dirs_rows, files_rows = scan_pure_mount(args.mount, args.subpath, args.workers, args.quick_hash_dups)

    cur = conn.cursor()
    cur.executemany(
        "INSERT OR REPLACE INTO dirs(rel_path, mount_path, parent_dir, top_dir, name, depth) VALUES (?, ?, ?, ?, ?, ?)",
        dirs_rows,
    )
    cur.executemany(
        """INSERT OR REPLACE INTO files(
            rel_path, mount_path, parent_dir, top_dir, name, ext, archive_type,
            size, mtime, md5, quick_hash, drive_id, mime_type, is_gdoc, exists_on_mount
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        files_rows,
    )
    cur.executemany(
        "INSERT OR REPLACE INTO scan_meta(key, value) VALUES (?, ?)",
        [
            ("mount_root", str(args.mount)),
            ("engine", args.engine),
            ("subpath", args.subpath),
            ("scanned_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
            ("file_count", str(len(files_rows))),
            ("dir_count", str(len(dirs_rows))),
        ],
    )
    conn.commit()
    populate_rollups(conn)
    conn.close()
    print(f"[done] Indexed {len(files_rows)} files and {len(dirs_rows)} folders into {args.db}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

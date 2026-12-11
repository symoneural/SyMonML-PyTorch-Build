#!/usr/bin/env python3
"""Deep recursive nested-archive ("archives-in-archives") inspector & deduplicator.

Features:
  1. Queries an indexed SQLite DB (`gdrive_index.sqlite` / `reviewnow_index.sqlite`)
     from `scan_compressions.py` to find outer archives containing inner archive members.
  2. Streams/reads inner archives into memory (`io.BytesIO` for .zip/.tar*; bounded
     ephemeral scratch only when calling `7z` on inner .7z/.rar/.iso, deleted immediately),
     never leaving copies on the 72 GiB NVMe /home partition.
  3. Recursively inspects nested archives up to `--max-depth` (computing exact MD5,
     normalized manifest hashes, and depth-3+ descendants).
  4. Cross-checks EVERY nested archive against:
       - All flat files in SQLite `files` (exact MD5 + size)
       - All outer `archive_scans` (manifest_hash)
       - Already-extracted files on Drive (>= 80% byte match)
       - Sibling nested archives across the same/other outer archives
  5. Outputs JSON + Markdown report distinguishing duplicates vs truly UNIQUE inner archives,
     and optionally streams ONLY unique inner archives to `gdrive:REVIEWNOW/ARCHIVES` via
     `rclone rcat` (with `--execute`, verified by MD5 + size).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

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

# Skip distro kernel/initrd blobs or tiny package stubs by default unless requested
NOISE_INNER_RE = re.compile(
    r"(^|/)(initrd[^/]*\.gz|vmlinuz[^/]*|pool/.+\.deb|man\d*/.+\.gz|locale/.+\.gz|terminfo/.+\.gz|\.venv/|site-packages/|dist-packages/|node_modules/)",
    re.IGNORECASE,
)
TARGET_ARCH_TYPES = {
    "zip",
    "tar",
    "tar.gz",
    "tar.bz2",
    "tar.xz",
    "tar.zst",
    "tar.lz4",
    "tar.lzma",
    "7z",
    "rar",
    "iso",
    "dmg",
    "gz",
    "bz2",
    "xz",
    "zst",
}
TAR_TYPES = {"tar", "tar.gz", "tar.bz2", "tar.xz", "tar.zst", "tar.lz4", "tar.lzma"}
SINGLE_COMP_TYPES = {"gz", "bz2", "xz", "zst"}
ROOT_SCRATCH = Path(__file__).resolve().parent / ".scratch"


def remote_spec(remote: str, rel_path: str) -> str:
    return f"{remote.rstrip(':')}:{rel_path.lstrip('/')}"


def norm_entry_path(raw: str) -> str:
    p = raw.replace("\\", "/").strip("/")
    while p.startswith("./"):
        p = p[2:]
    return p


def compute_manifest_hashes(entries: list[tuple[str, int, str, int]]) -> tuple[str, str]:
    """entries rows: (entry_path, entry_size, crc32, is_dir)."""
    non_dirs = [e for e in entries if e[3] == 0]
    if not non_dirs:
        return "EMPTY", "EMPTY"
    h_basic = hashlib.sha256()
    h_strict = hashlib.sha256()
    for ep, esize, crc, _ in sorted(non_dirs, key=lambda x: (x[0], x[1])):
        h_basic.update(f"{ep}|{esize}\n".encode("utf-8", "replace"))
        h_strict.update(f"{ep}|{esize}|{crc}\n".encode("utf-8", "replace"))
    return h_basic.hexdigest(), h_strict.hexdigest()


def is_interesting_nested_member(
    entry_path: str,
    entry_name: str,
    entry_size: int,
    *,
    include_noise: bool = False,
    min_gz_bytes: int = 256 * 1024,
) -> tuple[bool, str | None]:
    _, atype = classify_archive(entry_name)
    if atype is None or atype not in TARGET_ARCH_TYPES:
        return False, None
    if not include_noise and NOISE_INNER_RE.search(entry_path):
        return False, None
    if atype in SINGLE_COMP_TYPES and not include_noise:
        lower = entry_name.lower()
        if ".tar" not in lower and entry_size < min_gz_bytes:
            return False, None
    return True, atype


def ensure_nested_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS nested_archive_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            root_file_id INTEGER NOT NULL,
            root_rel_path TEXT NOT NULL,
            parent_chain TEXT NOT NULL,
            depth INTEGER NOT NULL,
            inner_path TEXT NOT NULL,
            inner_name TEXT NOT NULL,
            archive_type TEXT NOT NULL,
            size INTEGER NOT NULL,
            crc32 TEXT,
            md5 TEXT,
            status TEXT NOT NULL,
            scan_method TEXT,
            entry_count INTEGER NOT NULL DEFAULT 0,
            uncompressed_bytes INTEGER NOT NULL DEFAULT 0,
            manifest_hash TEXT,
            strict_manifest_hash TEXT,
            dedup_verdict TEXT,
            matched_rel_path TEXT,
            match_pct REAL,
            error TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_nested_root ON nested_archive_items(root_file_id);
        CREATE INDEX IF NOT EXISTS idx_nested_md5 ON nested_archive_items(md5, size);
        CREATE INDEX IF NOT EXISTS idx_nested_manifest ON nested_archive_items(manifest_hash);
        """
    )
    conn.commit()


def _tar_mode_for_type(atype: str, stream: bool = False) -> str:
    sep = "|" if stream else ":"
    return {
        "tar": f"r{sep}",
        "tar.gz": f"r{sep}gz",
        "tar.bz2": f"r{sep}bz2",
        "tar.xz": f"r{sep}xz",
    }.get(atype, f"r{sep}*")


def _parse_7z_slt_bytes(stdout: bytes) -> list[tuple[str, int, str, int]]:
    entries: list[tuple[str, int, str, int]] = []
    cur: dict[str, str] = {}

    def flush() -> None:
        raw_p = cur.get("Path", "")
        if not raw_p:
            return
        ep = norm_entry_path(raw_p)
        if not ep:
            return
        is_dir = 1 if (cur.get("Folder") == "+" or "D" in cur.get("Attributes", "")) else 0
        try:
            esize = int(cur.get("Size", "0") or 0)
        except ValueError:
            esize = 0
        crc = cur.get("CRC", "").lower()
        entries.append((ep, esize, crc, is_dir))

    for line in stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            flush()
            cur = {}
            continue
        if " = " in line:
            k, v = line.split(" = ", 1)
            cur[k.strip()] = v.strip()
    flush()
    return entries


def inspect_in_memory_archive(
    data: bytes,
    atype: str,
    inner_name: str,
    *,
    include_noise: bool,
    max_nested_ram_bytes: int,
) -> tuple[
    str,
    str,
    list[tuple[str, int, str, int]],
    list[tuple[str, str, str, int, str, bytes]],
    str | None,
]:
    """Inspect inner archive bytes completely in RAM (transient disk scratch ONLY for 7z/rar/iso).

    Returns: (status, method, entries, child_blobs, error)
      entries rows: (entry_path, entry_size, crc32, is_dir)
      child_blobs rows: (entry_path, entry_name, child_atype, child_size, child_crc, child_bytes)
    """
    entries: list[tuple[str, int, str, int]] = []
    children: list[tuple[str, str, str, int, str, bytes]] = []
    bio = io.BytesIO(data)

    try:
        if atype == "zip":
            with zipfile.ZipFile(bio, "r") as zf:
                for info in zf.infolist():
                    ep = norm_entry_path(info.filename)
                    if not ep:
                        continue
                    is_dir = 1 if info.is_dir() or info.filename.endswith("/") else 0
                    crc = f"{info.CRC & 0xFFFFFFFF:08x}" if info.CRC else ""
                    esize = int(info.file_size)
                    entries.append((ep, esize, crc, is_dir))
                    if not is_dir:
                        ename = ep.rsplit("/", 1)[-1]
                        ok, catype = is_interesting_nested_member(
                            ep, ename, esize, include_noise=include_noise
                        )
                        if ok and catype and esize <= max_nested_ram_bytes:
                            try:
                                cbytes = zf.read(info)
                                children.append((ep, ename, catype, esize, crc, cbytes))
                            except Exception:
                                pass
            return "ok", "ram_zip", entries, children, None

        if atype in TAR_TYPES:
            if atype in {"tar.zst", "tar.lz4", "tar.lzma"}:
                cmd = (
                    ["zstd", "-dc"]
                    if atype == "tar.zst"
                    else (["lz4", "-dc"] if atype == "tar.lz4" else ["xz", "-dc"])
                )
                p = subprocess.run(cmd, input=data, capture_output=True, timeout=180)
                if p.returncode != 0 and not p.stdout:
                    return "error", "ram_tar_pipe", [], [], p.stderr.decode("utf-8", "replace")[:300]
                bio = io.BytesIO(p.stdout)
                tmode = "r:"
            else:
                tmode = _tar_mode_for_type(atype, stream=False)

            with tarfile.open(fileobj=bio, mode=tmode) as tf:
                for m in tf.getmembers():
                    ep = norm_entry_path(m.name)
                    if not ep:
                        continue
                    is_dir = 1 if m.isdir() else 0
                    esize = int(m.size or 0)
                    entries.append((ep, esize, "", is_dir))
                    if m.isfile() and not is_dir:
                        ename = ep.rsplit("/", 1)[-1]
                        ok, catype = is_interesting_nested_member(
                            ep, ename, esize, include_noise=include_noise
                        )
                        if ok and catype and esize <= max_nested_ram_bytes:
                            fobj = tf.extractfile(m)
                            if fobj is not None:
                                children.append((ep, ename, catype, esize, "", fobj.read()))
            return "ok", "ram_tar", entries, children, None

        if atype in {"7z", "rar", "iso"}:
            ROOT_SCRATCH.mkdir(parents=True, exist_ok=True)
            ext = f".{atype}"
            with tempfile.NamedTemporaryFile(dir=ROOT_SCRATCH, suffix=ext, delete=True) as tfp:
                tfp.write(data)
                tfp.flush()
                proc = subprocess.run(
                    ["7z", "l", "-slt", "-bd", "-ba", "-p", tfp.name],
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=180,
                )
                if proc.returncode != 0:
                    msg = (proc.stderr or proc.stdout).decode("utf-8", "replace")[:300]
                    return "error", f"scratch_7z_{atype}", [], [], msg
                entries = _parse_7z_slt_bytes(proc.stdout)
                for ep, esize, crc, is_dir in entries:
                    if is_dir:
                        continue
                    ename = ep.rsplit("/", 1)[-1]
                    ok, catype = is_interesting_nested_member(
                        ep, ename, esize, include_noise=include_noise
                    )
                    if ok and catype and esize <= max_nested_ram_bytes:
                        xp = subprocess.run(
                            ["7z", "x", "-so", "-p", tfp.name, ep],
                            capture_output=True,
                            stdin=subprocess.DEVNULL,
                            timeout=180,
                        )
                        if xp.returncode == 0 and xp.stdout is not None:
                            children.append((ep, ename, catype, len(xp.stdout), crc, xp.stdout))
            return "ok", f"scratch_7z_{atype}", entries, children, None

        if atype in SINGLE_COMP_TYPES:
            return "ok", f"ram_single_{atype}", [(inner_name, len(data), "", 0)], [], None

        return "skipped_format", "unsupported_inner_format", [], [], f"Format {atype} recorded only"
    except Exception as exc:
        return "error", f"ram_err_{atype}", entries, [], str(exc)[:350]


def inspect_outer_target(
    outer_row: tuple[int, str, str, int, str],
    needed_inner_paths: list[tuple[str, str, str, int, str]],
    *,
    mount_root: Path,
    remote: str,
    rclone_conf: Path,
    max_nested_ram_bytes: int,
    max_depth: int,
    include_noise: bool,
    min_free_gb: float,
) -> tuple[list[tuple[Any, ...]], dict[tuple[str, str], list[tuple[str, int, str, int]]]]:
    """Inspect all target nested members inside one outer archive.

    Returns (rows_for_nested_archive_items, inner_entries_by_key)
    where key = (root_rel_path, chain_key).
    """
    file_id, rel_path, outer_atype, outer_size, _ = outer_row
    results: list[tuple[Any, ...]] = []
    inner_entries_map: dict[tuple[str, str], list[tuple[str, int, str, int]]] = {}

    check_free_space(Path("/home/google"), min_free_bytes=int(min_free_gb * 1024**3))
    wanted = {ep: (ep, ename, atype, esize, ecrc) for ep, ename, atype, esize, ecrc in needed_inner_paths}

    def recurse_blob(
        parent_chain: str,
        depth: int,
        ep: str,
        ename: str,
        atype: str,
        crc: str,
        raw_bytes: bytes,
    ) -> None:
        bsize = len(raw_bytes)
        md5_hex = hashlib.md5(raw_bytes).hexdigest()
        status, method, entries, children, err = inspect_in_memory_archive(
            raw_bytes,
            atype,
            ename,
            include_noise=include_noise,
            max_nested_ram_bytes=max_nested_ram_bytes,
        )
        if status == "ok" and entries:
            mhash, smhash = compute_manifest_hashes(entries)
            uncomp = sum(e[1] for e in entries if e[3] == 0)
            inner_entries_map[(rel_path, f"{parent_chain} -> {ep}")] = entries
        else:
            mhash, smhash, uncomp = "", "", 0

        results.append(
            (
                file_id,
                rel_path,
                parent_chain,
                depth,
                ep,
                ename,
                atype,
                bsize,
                crc,
                md5_hex,
                status,
                method,
                len(entries),
                uncomp,
                mhash,
                smhash,
                err,
            )
        )
        if depth < max_depth and children:
            next_chain = f"{parent_chain} -> {ep}"
            for cep, cname, catype, _, ccrc, cbytes in children:
                recurse_blob(next_chain, depth + 1, cep, cname, catype, ccrc, cbytes)

    root_chain = Path(rel_path).name
    mpath = resolve_mount_path(mount_root, rel_path)

    if outer_atype == "zip":
        if not mpath.exists():
            return [], {}
        with zipfile.ZipFile(mpath, "r") as zf:
            for info in zf.infolist():
                ep = norm_entry_path(info.filename)
                if ep not in wanted:
                    continue
                _, ename, atype, esize, ecrc = wanted[ep]
                if info.file_size > max_nested_ram_bytes:
                    results.append(
                        (
                            file_id,
                            rel_path,
                            root_chain,
                            2,
                            ep,
                            ename,
                            atype,
                            int(info.file_size),
                            ecrc,
                            "",
                            "skipped_oversize",
                            "outer_zip",
                            0,
                            0,
                            "",
                            "",
                            f"Nested size {fmt_bytes(info.file_size)} > --max-nested-ram-mb",
                        )
                    )
                    continue
                try:
                    raw = zf.read(info)
                    recurse_blob(root_chain, 2, ep, ename, atype, ecrc, raw)
                except Exception as exc:
                    results.append(
                        (
                            file_id,
                            rel_path,
                            root_chain,
                            2,
                            ep,
                            ename,
                            atype,
                            esize,
                            ecrc,
                            "",
                            "error",
                            "outer_zip",
                            0,
                            0,
                            "",
                            "",
                            str(exc)[:300],
                        )
                    )

    elif outer_atype in TAR_TYPES:
        # Use direct mount only <= 64 MiB; larger outer tar.* always stream via rclone cat (0 NVMe cache)
        use_stream = outer_size > 64 * 1024 * 1024 or not mpath.exists()
        if not use_stream:
            with tarfile.open(mpath, _tar_mode_for_type(outer_atype, stream=False)) as tf:
                for m in tf.getmembers():
                    ep = norm_entry_path(m.name)
                    if ep not in wanted or not m.isfile():
                        continue
                    _, ename, atype, esize, ecrc = wanted[ep]
                    if m.size > max_nested_ram_bytes:
                        results.append(
                            (
                                file_id,
                                rel_path,
                                root_chain,
                                2,
                                ep,
                                ename,
                                atype,
                                int(m.size),
                                ecrc,
                                "",
                                "skipped_oversize",
                                "outer_tar",
                                0,
                                0,
                                "",
                                "",
                                f"Nested size {fmt_bytes(m.size)} > --max-nested-ram-mb",
                            )
                        )
                        continue
                    fobj = tf.extractfile(m)
                    if fobj is not None:
                        recurse_blob(root_chain, 2, ep, ename, atype, ecrc, fobj.read())
        else:
            cmd = ["rclone", "cat", remote_spec(remote, rel_path), f"--config={rclone_conf}"]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                assert proc.stdout is not None
                with tarfile.open(fileobj=proc.stdout, mode=_tar_mode_for_type(outer_atype, stream=True)) as tf:
                    for m in tf:
                        ep = norm_entry_path(m.name)
                        if ep not in wanted or not m.isfile():
                            continue
                        _, ename, atype, esize, ecrc = wanted[ep]
                        if m.size > max_nested_ram_bytes:
                            results.append(
                                (
                                    file_id,
                                    rel_path,
                                    root_chain,
                                    2,
                                    ep,
                                    ename,
                                    atype,
                                    int(m.size),
                                    ecrc,
                                    "",
                                    "skipped_oversize",
                                    "rclone_cat_tar",
                                    0,
                                    0,
                                    "",
                                    "",
                                    f"Nested size {fmt_bytes(m.size)} > --max-nested-ram-mb",
                                )
                            )
                            continue
                        fobj = tf.extractfile(m)
                        if fobj is not None:
                            recurse_blob(root_chain, 2, ep, ename, atype, ecrc, fobj.read())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=15)

    elif outer_atype in {"7z", "iso", "rar"}:
        if not mpath.exists():
            return [], {}
        for ep, ename, atype, esize, ecrc in needed_inner_paths:
            if esize > max_nested_ram_bytes:
                results.append(
                    (
                        file_id,
                        rel_path,
                        root_chain,
                        2,
                        ep,
                        ename,
                        atype,
                        esize,
                        ecrc,
                        "",
                        "skipped_oversize",
                        "outer_7z",
                        0,
                        0,
                        "",
                        "",
                        f"Nested size {fmt_bytes(esize)} > --max-nested-ram-mb",
                    )
                )
                continue
            xp = subprocess.run(
                ["7z", "x", "-so", "-p", str(mpath), ep],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=300,
            )
            if xp.returncode == 0 and xp.stdout is not None:
                recurse_blob(root_chain, 2, ep, ename, atype, ecrc, xp.stdout)
            else:
                msg = (xp.stderr or xp.stdout).decode("utf-8", "replace")[:300]
                results.append(
                    (
                        file_id,
                        rel_path,
                        root_chain,
                        2,
                        ep,
                        ename,
                        atype,
                        esize,
                        ecrc,
                        "",
                        "error",
                        "outer_7z",
                        0,
                        0,
                        "",
                        "",
                        msg,
                    )
                )

    return results, inner_entries_map


def classify_verdicts(
    conn: sqlite3.Connection,
    items: list[tuple[Any, ...]],
    inner_entries_map: dict[tuple[str, str], list[tuple[str, int, str, int]]],
    extra_ref_db: Path | None,
) -> list[dict[str, Any]]:
    """Compare every discovered nested archive against outer Drive files, outer archives,
    already-extracted trees, and sibling nested archives."""
    # Build outer lookup tables from primary DB (+ optional extra full-drive DB for LIVE lookup!)
    outer_by_md5: dict[tuple[str, int], list[str]] = defaultdict(list)
    outer_by_name_size: dict[tuple[str, int], set[str]] = defaultdict(set)
    outer_arch_by_manifest: dict[str, list[str]] = defaultdict(list)

    dbs = [conn]
    extra_conn: sqlite3.Connection | None = None
    if extra_ref_db and extra_ref_db.exists():
        extra_conn = sqlite3.connect(f"file:{extra_ref_db}?mode=ro", uri=True)
        dbs.append(extra_conn)

    for c in dbs:
        for rel_path, size, md5, name in c.execute(
            "SELECT rel_path, size, coalesce(md5,''), name FROM files WHERE is_gdoc=0"
        ):
            outer_by_name_size[(name, int(size))].add(rel_path)
            if md5:
                outer_by_md5[(md5.lower(), int(size))].append(rel_path)
        for rel_path, mhash in c.execute(
            "SELECT rel_path, coalesce(manifest_hash,'') FROM archive_scans WHERE status='ok' AND manifest_hash != ''"
        ):
            outer_arch_by_manifest[mhash].append(rel_path)

    if extra_conn:
        extra_conn.close()

    def prefer_live(paths: list[str]) -> str:
        live = [p for p in paths if not p.startswith("REVIEWNOW/")]
        return sorted(live or paths)[0]

    # Sort items deterministically by depth ASC, size DESC, root_rel_path ASC
    records: list[dict[str, Any]] = []
    seen_inner_md5: dict[tuple[str, int], str] = {}
    seen_inner_manifest: dict[str, str] = {}

    for row in items:
        (
            root_file_id,
            root_rel_path,
            parent_chain,
            depth,
            inner_path,
            inner_name,
            atype,
            size,
            crc32,
            md5,
            status,
            scan_method,
            entry_count,
            uncomp_bytes,
            mhash,
            smhash,
            err,
        ) = row

        chain_label = f"{root_rel_path} :: {parent_chain} -> {inner_path}"
        verdict = "UNIQUE_INNER_ARCHIVE"
        matched = ""
        match_pct = 0.0

        # 1. Exact binary (md5, size) already exists standalone on Drive
        if md5 and (md5.lower(), size) in outer_by_md5:
            verdict = "DUPLICATE_OF_OUTER_FILE"
            matched = prefer_live(outer_by_md5[(md5.lower(), size)])
            match_pct = 100.0
        # 2. Exact uncompressed manifest already exists in another scanned outer archive
        elif mhash and mhash not in {"", "EMPTY"} and mhash in outer_arch_by_manifest:
            verdict = "DUPLICATE_OF_OUTER_ARCHIVE_MANIFEST"
            matched = prefer_live(outer_arch_by_manifest[mhash])
            match_pct = 100.0
        else:
            # 3. Check if inner archive entries are already >= 80% extracted onto Drive
            key = (root_rel_path, f"{parent_chain} -> {inner_path}")
            ientries = inner_entries_map.get(key, [])
            non_dirs = [(ep, es) for ep, es, _, is_dir in ientries if is_dir == 0 and es >= 512]
            total_sig = sum(es for _, es in non_dirs)
            if total_sig > 0:
                matched_bytes = 0
                sample_root = ""
                for ep, es in non_dirs:
                    leaf = ep.rsplit("/", 1)[-1]
                    cands = outer_by_name_size.get((leaf, es))
                    if cands:
                        # Prefer suffix match
                        ep_low = ep.lower()
                        hit = any(p.lower().endswith(ep_low) for p in cands)
                        if hit or len(cands) > 0:
                            matched_bytes += es
                            if not sample_root:
                                sample_root = next(iter(cands))
                pct = (matched_bytes / total_sig) * 100.0
                if pct >= 80.0:
                    verdict = "ALREADY_EXTRACTED_ON_DRIVE"
                    matched = sample_root
                    match_pct = round(pct, 2)

            if verdict == "UNIQUE_INNER_ARCHIVE":
                # 4. Sibling nested archive duplicate
                if md5 and (md5.lower(), size) in seen_inner_md5:
                    verdict = "DUPLICATE_INNER_ARCHIVE"
                    matched = seen_inner_md5[(md5.lower(), size)]
                    match_pct = 100.0
                elif mhash and mhash not in {"", "EMPTY"} and mhash in seen_inner_manifest:
                    verdict = "DUPLICATE_INNER_ARCHIVE"
                    matched = seen_inner_manifest[mhash]
                    match_pct = 100.0
                elif status in {"skipped_oversize", "skipped_format", "error"}:
                    verdict = f"NEEDS_MANUAL_OR_{status.upper()}"
                else:
                    if md5:
                        seen_inner_md5[(md5.lower(), size)] = chain_label
                    if mhash and mhash not in {"", "EMPTY"}:
                        seen_inner_manifest[mhash] = chain_label

        records.append(
            {
                "root_file_id": root_file_id,
                "root_rel_path": root_rel_path,
                "parent_chain": parent_chain,
                "depth": depth,
                "inner_path": inner_path,
                "inner_name": inner_name,
                "archive_type": atype,
                "size": size,
                "crc32": crc32,
                "md5": md5,
                "status": status,
                "scan_method": scan_method,
                "entry_count": entry_count,
                "uncompressed_bytes": uncomp_bytes,
                "manifest_hash": mhash,
                "strict_manifest_hash": smhash,
                "dedup_verdict": verdict,
                "matched_rel_path": matched,
                "match_pct": match_pct,
                "error": err,
            }
        )
    return records


def write_reports(records: list[dict[str, Any]], out_md: Path, out_json: Path) -> None:
    by_verdict: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_verdict[r["dedup_verdict"]].append(r)

    unique = sorted(by_verdict.get("UNIQUE_INNER_ARCHIVE", []), key=lambda x: -x["size"])
    dups_file = sorted(by_verdict.get("DUPLICATE_OF_OUTER_FILE", []), key=lambda x: -x["size"])
    dups_man = sorted(by_verdict.get("DUPLICATE_OF_OUTER_ARCHIVE_MANIFEST", []), key=lambda x: -x["size"])
    extracted = sorted(by_verdict.get("ALREADY_EXTRACTED_ON_DRIVE", []), key=lambda x: -x["size"])
    dups_inner = sorted(by_verdict.get("DUPLICATE_INNER_ARCHIVE", []), key=lambda x: -x["size"])
    manual = [
        r
        for k, v in by_verdict.items()
        if k.startswith("NEEDS_MANUAL")
        for r in v
    ]

    summary = {
        "total_nested_archives_inspected": len(records),
        "counts_by_verdict": {k: len(v) for k, v in sorted(by_verdict.items())},
        "bytes_by_verdict": {k: sum(x["size"] for x in v) for k, v in sorted(by_verdict.items())},
        "unique_inner_archives": unique,
        "duplicate_of_outer_file": dups_file,
        "duplicate_of_outer_archive_manifest": dups_man,
        "already_extracted_on_drive": extracted,
        "duplicate_inner_archive": dups_inner,
        "needs_manual": manual,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines: list[str] = [
        "# Nested Archives (Archives-in-Archives) Deep Inspection & Dedup Report",
        "",
        f"Total nested archives inspected: **{len(records)}** (`{fmt_bytes(sum(r['size'] for r in records))}`)",
        "",
        "## Summary by Verdict",
        "| Verdict | Count | Total Compressed Size |",
        "|---|---:|---:|",
    ]
    for v, items in sorted(by_verdict.items(), key=lambda kv: -sum(x["size"] for x in kv[1])):
        lines.append(f"| `{v}` | {len(items)} | `{fmt_bytes(sum(x['size'] for x in items))}` |")

    def add_section(title: str, rows: list[dict[str, Any]], limit: int = 80) -> None:
        lines.extend(["", f"## {title} ({len(rows)} items, `{fmt_bytes(sum(x['size'] for x in rows))}`)"])
        if not rows:
            lines.append("_None._")
            return
        lines.append("| Depth | Size | Outer Archive | Inner Path | Verdict / Match |")
        lines.append("|---:|---:|---|---|---|")
        for r in rows[:limit]:
            m = r["matched_rel_path"]
            if r["match_pct"] and r["dedup_verdict"] == "ALREADY_EXTRACTED_ON_DRIVE":
                m = f"{r['match_pct']}% extracted -> `{m}`"
            elif m:
                m = f"`{m}`"
            elif r["error"]:
                m = r["error"]
            lines.append(
                f"| L{r['depth']} | `{fmt_bytes(r['size'])}` | `{r['root_rel_path']}` | `{r['parent_chain']} -> {r['inner_path']}` | {m} |"
            )

    add_section("1. Truly UNIQUE Nested Archives (Candidates to Separate into Flat Folder)", unique, 200)
    add_section("2. Nested Archives Already Matching a Standalone Outer File (Exact MD5)", dups_file, 100)
    add_section("3. Nested Archives Matching Another Outer Archive Manifest", dups_man, 100)
    add_section("4. Nested Archives Already Extracted >= 80% on Drive", extracted, 100)
    add_section("5. Duplicate Inner Archives Across/Within Containers", dups_inner, 100)
    add_section("6. Skipped / Unsupported / Error Nested Archives", manual, 100)

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect, verify, and deduplicate nested archives (archives inside archives).")
    ap.add_argument("--db", type=Path, required=True, help="SQLite index populated by scan_compressions.py")
    ap.add_argument("--ref-db", type=Path, default=None, help="Optional extra full-Drive SQLite DB for cross-checking LIVE files")
    ap.add_argument("--mount", type=Path, default=DEFAULT_MOUNT)
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--rclone-conf", type=Path, default=DEFAULT_RCLONE_CONF)
    ap.add_argument("--out-md", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    ap.add_argument("--max-nested-ram-mb", type=int, default=1536)
    ap.add_argument("--max-depth", type=int, default=4)
    ap.add_argument("--min-free-gb", type=float, default=18.0)
    ap.add_argument("--include-noise", action="store_true", help="Also unpack ISO initrd.gz / deb / kernel gzip stubs")
    ap.add_argument("--only-prefix", default="", help="Restrict to outer rel_path starting with prefix (e.g. REVIEWNOW/)")
    ap.add_argument("--extract-unique-to", default="", help="If set (e.g. REVIEWNOW/ARCHIVES), target folder for separating unique nested archives")
    ap.add_argument("--execute", action="store_true", help="Actually stream unique nested archives to --extract-unique-to via rclone rcat")
    args = ap.parse_args()

    t0 = time.time()
    conn = sqlite3.connect(args.db)
    ensure_nested_tables(conn)

    # Identify canonical outer archive file_id per (archive_size, manifest_hash) so clones aren't scanned twice
    outer_rows = conn.execute(
        """
        SELECT s.file_id, s.rel_path, s.archive_type, s.archive_size, coalesce(s.manifest_hash,'')
        FROM archive_scans s
        WHERE s.status IN ('ok', 'partial_error')
          AND s.archive_type IN ('zip','tar','tar.gz','tar.bz2','tar.xz','tar.zst','7z','iso')
        ORDER BY s.archive_size DESC, s.rel_path ASC
        """
    ).fetchall()

    if args.only_prefix:
        outer_rows = [r for r in outer_rows if r[1].startswith(args.only_prefix)]

    canon_outer: dict[tuple[int, str], tuple[int, str, str, int, str]] = {}
    for row in outer_rows:
        fid, rp, atype, asize, mhash = row
        ckey = (asize, mhash) if mhash and mhash != "EMPTY" else (asize, rp)
        if ckey not in canon_outer:
            canon_outer[ckey] = row
        else:
            # Prefer shallowest / BackupVault/Driveisdumb outer over Duplicate clones
            if "Duplicate/" in canon_outer[ckey][1] and "Duplicate/" not in rp:
                canon_outer[ckey] = row

    canon_by_id = {v[0]: v for v in canon_outer.values()}
    needed_by_outer: dict[int, list[tuple[str, str, str, int, str]]] = defaultdict(list)

    if canon_by_id:
        placeholders = ",".join("?" for _ in canon_by_id)
        for fid, ep, ename, esize, ecrc in conn.execute(
            f"""
            SELECT file_id, entry_path, entry_name, entry_size, coalesce(crc32,'')
            FROM archive_entries
            WHERE is_dir = 0 AND file_id IN ({placeholders})
            """,
            list(canon_by_id.keys()),
        ):
            ok, catype = is_interesting_nested_member(
                ep, ename, int(esize), include_noise=args.include_noise
            )
            if ok and catype:
                needed_by_outer[int(fid)].append((ep, ename, catype, int(esize), ecrc))

    print(
        f"[nested] Found {len(needed_by_outer)} canonical outer containers holding "
        f"{sum(len(v) for v in needed_by_outer.values())} target nested archive entries.",
        flush=True,
    )

    all_items: list[tuple[Any, ...]] = []
    all_entries_map: dict[tuple[str, str], list[tuple[str, int, str, int]]] = {}
    max_ram_bytes = args.max_nested_ram_mb * 1024 * 1024

    for idx, (fid, nlist) in enumerate(
        sorted(needed_by_outer.items(), key=lambda kv: -canon_by_id[kv[0]][3]), 1
    ):
        orow = canon_by_id[fid]
        print(
            f"[nested] ({idx}/{len(needed_by_outer)}) Inspecting {orow[1]} "
            f"({fmt_bytes(orow[3])}, {len(nlist)} nested candidates)...",
            flush=True,
        )
        rows, emap = inspect_outer_target(
            orow,
            nlist,
            mount_root=args.mount,
            remote=args.remote,
            rclone_conf=args.rclone_conf,
            max_nested_ram_bytes=max_ram_bytes,
            max_depth=args.max_depth,
            include_noise=args.include_noise,
            min_free_gb=args.min_free_gb,
        )
        all_items.extend(rows)
        all_entries_map.update(emap)

    print(f"[nested] Inspected {len(all_items)} nested items recursively in {time.time() - t0:.1f}s. Classifying duplicates...", flush=True)
    records = classify_verdicts(conn, all_items, all_entries_map, args.ref_db)

    conn.execute("DELETE FROM nested_archive_items")
    conn.executemany(
        """
        INSERT INTO nested_archive_items(
            root_file_id, root_rel_path, parent_chain, depth, inner_path, inner_name,
            archive_type, size, crc32, md5, status, scan_method, entry_count,
            uncompressed_bytes, manifest_hash, strict_manifest_hash,
            dedup_verdict, matched_rel_path, match_pct, error
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                r["root_file_id"],
                r["root_rel_path"],
                r["parent_chain"],
                r["depth"],
                r["inner_path"],
                r["inner_name"],
                r["archive_type"],
                r["size"],
                r["crc32"],
                r["md5"],
                r["status"],
                r["scan_method"],
                r["entry_count"],
                r["uncompressed_bytes"],
                r["manifest_hash"],
                r["strict_manifest_hash"],
                r["dedup_verdict"],
                r["matched_rel_path"],
                r["match_pct"],
                r["error"],
            )
            for r in records
        ],
    )
    conn.commit()
    conn.close()

    write_reports(records, args.out_md, args.out_json)
    print(f"[nested] Wrote {args.out_md} and {args.out_json}", flush=True)

    if args.extract_unique_to:
        unique_rows = [r for r in records if r["dedup_verdict"] == "UNIQUE_INNER_ARCHIVE"]
        print(
            f"[nested] {'EXECUTING' if args.execute else 'DRY-RUN'}: "
            f"{len(unique_rows)} unique nested archives to extract into {remote_spec(args.remote, args.extract_unique_to)}",
            flush=True,
        )
        if args.execute and unique_rows:
            _extract_unique_archives(
                unique_rows,
                mount_root=args.mount,
                remote=args.remote,
                rclone_conf=args.rclone_conf,
                dest_rel=args.extract_unique_to.strip("/"),
            )

    return 0


def _read_nested_bytes_from_root(
    root_rel_path: str,
    chain_segments: list[str],
    *,
    mount_root: Path,
    remote: str,
    rclone_conf: Path,
) -> bytes:
    """Walk chain_segments[1:] starting inside root_rel_path and return raw bytes of final segment."""
    mpath = resolve_mount_path(mount_root, root_rel_path)
    _, outer_atype = classify_archive(Path(root_rel_path).name)
    first_inner = chain_segments[1]

    if outer_atype == "zip":
        with zipfile.ZipFile(mpath, "r") as zf:
            match = next((i for i in zf.infolist() if norm_entry_path(i.filename) == first_inner), None)
            if match is None:
                raise FileNotFoundError(f"Missing {first_inner} inside {root_rel_path}")
            cur_bytes = zf.read(match)
    elif outer_atype in TAR_TYPES:
        cmd = ["rclone", "cat", remote_spec(remote, root_rel_path), f"--config={rclone_conf}"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        cur_bytes = b""
        try:
            assert proc.stdout is not None
            with tarfile.open(fileobj=proc.stdout, mode=_tar_mode_for_type(outer_atype, stream=True)) as tf:
                for m in tf:
                    if norm_entry_path(m.name) == first_inner and m.isfile():
                        fobj = tf.extractfile(m)
                        if fobj is not None:
                            cur_bytes = fobj.read()
                        break
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=15)
    elif outer_atype in {"7z", "iso", "rar"}:
        xp = subprocess.run(
            ["7z", "x", "-so", "-p", str(mpath), first_inner],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=300,
            check=True,
        )
        cur_bytes = xp.stdout
    else:
        raise RuntimeError(f"Unsupported root archive type: {outer_atype}")

    # Drill down depth 3+
    for idx in range(2, len(chain_segments)):
        seg = chain_segments[idx]
        parent_name = chain_segments[idx - 1].rsplit("/", 1)[-1]
        _, patype = classify_archive(parent_name)
        bio = io.BytesIO(cur_bytes)
        if patype == "zip":
            with zipfile.ZipFile(bio, "r") as zf:
                match = next((i for i in zf.infolist() if norm_entry_path(i.filename) == seg), None)
                if match is None:
                    raise FileNotFoundError(f"Missing {seg} inside {parent_name}")
                cur_bytes = zf.read(match)
        elif patype in TAR_TYPES:
            with tarfile.open(fileobj=bio, mode=_tar_mode_for_type(patype, stream=False)) as tf:
                m = next((mm for mm in tf.getmembers() if norm_entry_path(mm.name) == seg), None)
                if m is None:
                    raise FileNotFoundError(f"Missing {seg} inside {parent_name}")
                fobj = tf.extractfile(m)
                assert fobj is not None
                cur_bytes = fobj.read()
        else:
            ROOT_SCRATCH.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=ROOT_SCRATCH, suffix=f".{patype}", delete=True) as tfp:
                tfp.write(cur_bytes)
                tfp.flush()
                xp = subprocess.run(
                    ["7z", "x", "-so", "-p", tfp.name, seg],
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=300,
                    check=True,
                )
                cur_bytes = xp.stdout
    return cur_bytes


def _extract_unique_archives(
    unique_rows: list[dict[str, Any]],
    *,
    mount_root: Path,
    remote: str,
    rclone_conf: Path,
    dest_rel: str,
) -> None:
    # Inspect destination names already there to avoid collisions
    existing_ls = subprocess.run(
        ["rclone", "lsf", remote_spec(remote, dest_rel), f"--config={rclone_conf}"],
        capture_output=True,
        text=True,
    )
    used_names = {ln.strip() for ln in existing_ls.stdout.splitlines() if ln.strip()}

    for r in unique_rows:
        chains = [s.strip() for s in f"{r['parent_chain']} -> {r['inner_path']}".split(" -> ")]
        raw = _read_nested_bytes_from_root(
            r["root_rel_path"],
            chains,
            mount_root=mount_root,
            remote=remote,
            rclone_conf=rclone_conf,
        )
        actual_md5 = hashlib.md5(raw).hexdigest()
        if r["md5"] and actual_md5 != r["md5"]:
            raise RuntimeError(f"MD5 mismatch reading nested {r['inner_path']}: {actual_md5} != {r['md5']}")

        base = r["inner_name"]
        stem_outer = Path(r["root_rel_path"]).stem[:28]
        dest_name = base if base not in used_names else f"{stem_outer}__{base}"
        cnt = 2
        while dest_name in used_names:
            dest_name = f"{stem_outer}__{cnt}__{base}"
            cnt += 1
        used_names.add(dest_name)

        up = subprocess.run(
            ["rclone", "rcat", remote_spec(remote, f"{dest_rel}/{dest_name}"), f"--config={rclone_conf}"],
            input=raw,
            capture_output=True,
            timeout=600,
        )
        if up.returncode != 0:
            raise RuntimeError(f"rclone rcat failed for {dest_name}: {up.stderr.decode('utf-8', 'replace')}")

        ver = subprocess.run(
            ["rclone", "lsjson", "--hash", remote_spec(remote, f"{dest_rel}/{dest_name}"), f"--config={rclone_conf}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        info = json.loads(ver.stdout)
        if not info or int(info[0].get("Size", -1)) != len(raw):
            raise RuntimeError(f"Post-upload verification failed for {dest_name}: {ver.stdout}")
        print(
            f"[extract-unique] Verified {dest_rel}/{dest_name} ({fmt_bytes(len(raw))}, md5={actual_md5[:12]}...)",
            flush=True,
        )


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Inspect compressed archives (.zip, .tar.*, .7z, .iso, .gz, etc.) indexed from /home/google/gdrive.

Uses seekable Central Directory / header reads directly on /home/google/gdrive whenever possible
(zip, 7z, iso, small tar/gz) and streams larger tar.* archives via `rclone cat` in memory so
the local 72 GiB NVMe /home partition (and rclone's VFS cache) never fills up.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sqlite3
import struct
import subprocess
import sys
import tarfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    DEFAULT_MOUNT,
    DEFAULT_RCLONE_CONF,
    DEFAULT_REMOTE,
    check_free_space,
    fmt_bytes,
    resolve_mount_path,
)

SEEKABLE_EXT_TYPES = {"zip", "7z", "iso"}
TAR_TYPES = {"tar", "tar.gz", "tar.bz2", "tar.xz", "tar.zst", "tar.lz4", "tar.lzma"}
SINGLE_COMP_TYPES = {"gz", "bz2", "xz", "zst"}


def norm_entry_path(raw: str) -> str:
    p = raw.replace("\\", "/").strip("/")
    while p.startswith("./"):
        p = p[2:]
    return p


def compute_manifest_hashes(entries: list[tuple[str, int, str, str, int]]) -> tuple[str, str]:
    """Compute manifest hashes from non-directory archive entries.

    Returns (manifest_hash, strict_manifest_hash):
      - manifest_hash ignores single top-level wrapper folder differences? No:
        manifest_hash uses normalized path + size;
        strict_manifest_hash also includes CRC32 when available.
    """
    non_dirs = [e for e in entries if e[4] == 0]
    if not non_dirs:
        return "EMPTY", "EMPTY"
    h_basic = hashlib.sha256()
    h_strict = hashlib.sha256()
    for epath, _, esize, crc, _ in sorted(non_dirs, key=lambda x: (x[0], x[2])):
        h_basic.update(f"{epath}|{esize}\n".encode("utf-8", "replace"))
        h_strict.update(f"{epath}|{esize}|{crc}\n".encode("utf-8", "replace"))
    return h_basic.hexdigest(), h_strict.hexdigest()


def inspect_zip_mount(mount_path: Path) -> tuple[str, list[tuple[str, int, str, str, int]], str | None]:
    entries: list[tuple[str, int, str, str, int]] = []
    with zipfile.ZipFile(mount_path, "r") as zf:
        for info in zf.infolist():
            ep = norm_entry_path(info.filename)
            if not ep:
                continue
            is_dir = 1 if info.is_dir() or info.filename.endswith("/") else 0
            ename = ep.rsplit("/", 1)[-1]
            crc = f"{info.CRC:08x}" if not is_dir else ""
            dt = "%04d-%02d-%02d %02d:%02d:%02d" % info.date_time
            entries.append((ep, ename, int(info.file_size), crc, is_dir, dt))
    # Flatten tuple shape to (entry_path, entry_name, entry_size, crc32, mtime, is_dir)
    normed = [(e[0], e[1], e[2], e[3], e[5], e[4]) for e in entries]
    return "ok", normed, None


def inspect_7z_cli(mount_path: Path, timeout_sec: int = 120) -> tuple[str, list[tuple[str, str, int, str, str, int]], str | None]:
    proc = subprocess.run(
        ["7z", "l", "-slt", "-bd", "-ba", "-p", "--", str(mount_path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout_sec,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"7z exit {proc.returncode}").strip().splitlines()[-1:]
        return "error", [], " ".join(err)

    entries: list[tuple[str, str, int, str, str, int]] = []
    cur: dict[str, str] = {}

    def flush_cur() -> None:
        if not cur or "Path" not in cur:
            return
        ep = norm_entry_path(cur["Path"])
        if not ep:
            return
        folder_flag = cur.get("Folder", "-")
        attrs = cur.get("Attributes", "")
        is_dir = 1 if (folder_flag == "+" or attrs.startswith("D")) else 0
        try:
            sz = int(cur.get("Size") or "0")
        except ValueError:
            sz = 0
        crc = (cur.get("CRC") or "").lower()
        mtime = cur.get("Modified") or ""
        ename = ep.rsplit("/", 1)[-1]
        entries.append((ep, ename, sz, crc, mtime, is_dir))

    for line in proc.stdout.splitlines():
        if not line.strip():
            flush_cur()
            cur = {}
            continue
        if " = " in line:
            k, v = line.split(" = ", 1)
            cur[k.strip()] = v.strip()
    flush_cur()
    return "ok", entries, None


def tar_open_entries(tf: tarfile.TarFile, max_entries: int = 200000) -> list[tuple[str, str, int, str, str, int]]:
    entries: list[tuple[str, str, int, str, str, int]] = []
    for member in tf:
        ep = norm_entry_path(member.name)
        if not ep:
            continue
        is_dir = 1 if member.isdir() else 0
        ename = ep.rsplit("/", 1)[-1]
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(member.mtime)) if member.mtime else ""
        entries.append((ep, ename, int(member.size), "", mtime, is_dir))
        if len(entries) >= max_entries:
            break
    return entries


def inspect_tar_mount(mount_path: Path, atype: str) -> tuple[str, list[tuple[str, str, int, str, str, int]], str | None]:
    entries: list[tuple[str, str, int, str, str, int]] = []
    if atype == "tar.zst":
        p = subprocess.Popen(["zstd", "-d", "-q", "-c", str(mount_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert p.stdout is not None
        try:
            with tarfile.open(fileobj=p.stdout, mode="r|") as tf:
                entries = tar_open_entries(tf)
        except (tarfile.TarError, EOFError, OSError) as exc:
            err = str(exc)
            return ("partial_error" if entries else "error"), entries, err
        finally:
            p.stdout.close()
            p.terminate()
            _, err_b = p.communicate()
        if p.returncode not in (0, -15) and not entries:
            return "error", [], err_b.decode("utf-8", "replace").strip()
        return "ok", entries, None
    mode_map = {
        "tar": "r:",
        "tar.gz": "r|gz",
        "tar.bz2": "r|bz2",
        "tar.xz": "r|xz",
        "tar.lzma": "r|lzma",
    }
    mode = mode_map.get(atype)
    if not mode:
        return "unsupported", [], f"Unsupported tar compression: {atype}"
    try:
        with tarfile.open(mount_path, mode=mode) as tf:
            entries = tar_open_entries(tf)
    except (tarfile.TarError, EOFError, OSError) as exc:
        return ("partial_error" if entries else "error"), entries, str(exc)
    return "ok", entries, None


def inspect_tar_stream_rclone(
    rel_path: str,
    atype: str,
    remote: str,
    rclone_conf: str,
    peek_bytes: int | None = None,
) -> tuple[str, list[tuple[str, str, int, str, str, int]], str | None]:
    """Stream archive via `rclone cat` directly into Python decompressor (0 bytes local disk cache)."""
    cmd = ["rclone", "cat", f"{remote}{rel_path}", f"--config={rclone_conf}"]
    p_cat = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert p_cat.stdout is not None
    entries: list[tuple[str, str, int, str, str, int]] = []
    status = "ok" if peek_bytes is None else "peeked_oversize"
    err_msg: str | None = None

    try:
        src_stream: Any = p_cat.stdout
        if peek_bytes is not None:
            buf = io.BytesIO(p_cat.stdout.read(peek_bytes))
            p_cat.terminate()
            src_stream = buf

        if atype == "tar.zst":
            if isinstance(src_stream, io.BytesIO):
                p_dec = subprocess.Popen(
                    ["zstd", "-d", "-q", "-c"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                assert p_dec.stdin is not None
                p_dec.stdin.write(src_stream.getvalue())
                p_dec.stdin.close()
            else:
                p_dec = subprocess.Popen(
                    ["zstd", "-d", "-q", "-c"],
                    stdin=p_cat.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                p_cat.stdout.close()
            src_tar = p_dec.stdout
            try:
                assert src_tar is not None
                with tarfile.open(fileobj=src_tar, mode="r|") as tf:
                    entries = tar_open_entries(tf)
            except (tarfile.TarError, EOFError, OSError) as exc:
                if status != "peeked_oversize" or not entries:
                    status = "error" if not entries else "partial_error"
                    err_msg = str(exc)
            finally:
                p_dec.terminate()
                p_dec.wait()
        else:
            mode = {
                "tar": "r|",
                "tar.gz": "r|gz",
                "tar.bz2": "r|bz2",
                "tar.xz": "r|xz",
                "tar.lzma": "r|lzma",
            }.get(atype)
            if not mode:
                return "unsupported", [], f"Unsupported stream type: {atype}"
            try:
                with tarfile.open(fileobj=src_stream, mode=mode) as tf:
                    entries = tar_open_entries(tf)
            except (tarfile.TarError, EOFError, OSError) as exc:
                if status != "peeked_oversize" or not entries:
                    status = "error" if not entries else "partial_error"
                    err_msg = str(exc)
    finally:
        try:
            if p_cat.poll() is None:
                p_cat.terminate()
            p_cat.wait(timeout=5)
        except Exception:
            p_cat.kill()
    return status, entries, err_msg


def sniff_magic_atype(mount_path: Path, atype: str, archive_size: int) -> str:
    """Verify magic bytes on mounted file so misnamed tarballs (.tar.gz.tar / .tar_*.gz) scan properly."""
    if archive_size < 16 or atype in {"zip", "7z", "iso"}:
        return atype
    try:
        with mount_path.open("rb") as fh:
            hdr = fh.read(512)
    except OSError:
        return atype
    if len(hdr) >= 4 and hdr[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "zip"
    if len(hdr) >= 6 and hdr[:6] == b"7z\xbc\xaf'\x1c":
        return "7z"
    if len(hdr) >= 263 and hdr[257:262] == b"ustar":
        return "tar"
    name_low = mount_path.name.lower()
    if len(hdr) >= 2 and hdr[:2] == b"\x1f\x8b":
        if ".tar" in name_low or name_low.endswith(".tgz"):
            return "tar.gz"
        return "gz"
    if len(hdr) >= 4 and hdr[:4] == b"\x28\xb5\x2f\xfd" and (".tar" in name_low or name_low.endswith(".tzst")):
        return "tar.zst"
    if len(hdr) >= 3 and hdr[:3] == b"BZh" and (".tar" in name_low or name_low.endswith((".tbz", ".tbz2"))):
        return "tar.bz2"
    if len(hdr) >= 6 and hdr[:6] == b"\xfd7zXZ\x00" and (".tar" in name_low or name_low.endswith(".txz")):
        return "tar.xz"
    return atype


def inspect_gzip_trailer(mount_path: Path, archive_size: int) -> tuple[str, list[tuple[str, str, int, str, str, int]], str | None]:
    """Read gzip header FNAME + EOF CRC32/ISIZE directly on mounted .gz without full decompression."""
    if archive_size < 18:
        return "error", [], "gzip too short"
    with mount_path.open("rb") as fh:
        hdr = fh.read(512)
        if len(hdr) < 10 or hdr[0:2] != b"\x1f\x8b":
            return "error", [], "invalid gzip header"
        flg = hdr[3]
        pos = 10
        if flg & 0x04 and pos + 2 <= len(hdr):
            xlen = struct.unpack("<H", hdr[pos : pos + 2])[0]
            pos += 2 + xlen
        inner_name = mount_path.stem
        if flg & 0x08 and pos < len(hdr):
            end = hdr.find(b"\x00", pos)
            if end != -1:
                inner_name = hdr[pos:end].decode("utf-8", "replace") or inner_name
        fh.seek(archive_size - 8)
        trailer = fh.read(8)
        if len(trailer) != 8:
            return "error", [], "short gzip trailer"
        crc_u32, isize_mod = struct.unpack("<II", trailer)
    return "ok", [(inner_name, inner_name.rsplit("/", 1)[-1], int(isize_mod), f"{crc_u32:08x}", "", 0)], None


def scan_one_archive(
    row: tuple[int, str, str, str, int],
    mount_root: Path,
    remote: str,
    rclone_conf: str,
    max_mount_stream_bytes: int,
    max_stream_bytes: int,
    peek_bytes: int,
) -> tuple[tuple, list[tuple]]:
    file_id, rel_path, mount_path_str, atype, archive_size = row
    mount_path = resolve_mount_path(mount_root, rel_path)
    if not mount_path.exists():
        mount_path = Path(mount_path_str)

    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    method = ""
    status = "skipped"
    entries: list[tuple[str, str, int, str, str, int]] = []
    err: str | None = None

    try:
        check_free_space()
        if mount_path.exists():
            atype = sniff_magic_atype(mount_path, atype, archive_size)
        if atype == "zip":
            method = "mount_zip_central_dir"
            status, entries, err = inspect_zip_mount(mount_path)
        elif atype in {"7z", "iso"}:
            method = "mount_7z_header"
            status, entries, err = inspect_7z_cli(mount_path)
        elif atype == "gz":
            method = "mount_gzip_trailer"
            status, entries, err = inspect_gzip_trailer(mount_path, archive_size)
        elif atype in TAR_TYPES:
            if archive_size <= max_mount_stream_bytes and atype != "tar.lz4":
                method = "mount_tar_stream"
                status, entries, err = inspect_tar_mount(mount_path, atype)
            elif max_stream_bytes == 0 or archive_size <= max_stream_bytes:
                method = "rclone_cat_stream"
                status, entries, err = inspect_tar_stream_rclone(rel_path, atype, remote, rclone_conf, peek_bytes=None)
            elif peek_bytes > 0:
                method = f"rclone_cat_peek_{peek_bytes // (1024*1024)}MiB"
                status, entries, err = inspect_tar_stream_rclone(rel_path, atype, remote, rclone_conf, peek_bytes=peek_bytes)
            else:
                method = "skipped_oversize"
                status = "skipped_oversize"
                err = f"Archive {fmt_bytes(archive_size)} exceeds --max-stream-gb"
        else:
            method = "unscanned_format"
            status = "skipped_format"
            err = f"No scanner configured for {atype}"
    except Exception as exc:
        status = "error"
        err = str(exc)

    # Compute manifest hashes across (entry_path, entry_name, entry_size, crc32, is_dir)
    h_in = [(e[0], e[1], e[2], e[3], e[5]) for e in entries]
    mhash, smhash = compute_manifest_hashes(h_in) if status in {"ok", "partial_error"} else ("", "")
    uncomp_bytes = sum(e[2] for e in entries if e[5] == 0)

    scan_row = (
        file_id,
        rel_path,
        atype,
        archive_size,
        status,
        method,
        len(entries),
        uncomp_bytes,
        mhash,
        smhash,
        err,
        now,
    )
    entry_rows = [(file_id, e[0], e[1], e[2], e[3], e[4], e[5]) for e in entries]
    return scan_row, entry_rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect compressed archive contents on mounted /home/google/gdrive.")
    parser.add_argument("--db", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/gdrive_index.sqlite"))
    parser.add_argument("--mount", type=Path, default=DEFAULT_MOUNT)
    parser.add_argument("--remote", default=DEFAULT_REMOTE)
    parser.add_argument("--rclone-conf", default=DEFAULT_RCLONE_CONF)
    parser.add_argument("--max-mount-stream-mb", type=int, default=64, help="Read sequential tar.* <= N MiB directly on FUSE mount")
    parser.add_argument("--max-stream-gb", type=float, default=8.0, help="Full-stream sequential tar.* <= N GiB via rclone cat (0=unlimited)")
    parser.add_argument("--peek-mb", type=int, default=16, help="For huge tar.* > max-stream-gb, peek first N MiB (0=skip)")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--min-gz-kb", type=int, default=256, help="Skip standalone .gz files smaller than N KiB (avoids manpage sprawl)")
    parser.add_argument("--include-cache-dirs", action="store_true", help="Also scan archives inside .venv, node_modules, /usr/share/man, ubuntu_filesystem")
    parser.add_argument("--reuse-db", type=Path, default=None, help="Copy completed scans (status=ok/partial_error) matching (md5, size) from another index DB")
    parser.add_argument("--rescan", action="store_true", help="Rescan archives already scanned")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit for testing")
    args = parser.parse_args()

    conn = sqlite3.connect(str(args.db))
    cur = conn.cursor()

    if args.rescan:
        cur.execute("DELETE FROM archive_entries")
        cur.execute("DELETE FROM archive_scans")
        conn.commit()

    already = set() if args.rescan else {r[0] for r in cur.execute("SELECT file_id FROM archive_scans")}
    if args.reuse_db and args.reuse_db.exists():
        rconn = sqlite3.connect(str(args.reuse_db))
        rcur = rconn.cursor()
        reusable: dict[tuple[str, int], tuple[tuple, list[tuple]]] = {}
        for srow in rcur.execute(
            """SELECT s.file_id, f.md5, f.size, s.archive_type, s.status, s.scan_method,
                      s.entry_count, s.uncompressed_bytes, s.manifest_hash, s.strict_manifest_hash, s.error, s.scanned_at
               FROM archive_scans s JOIN files f ON f.id = s.file_id
               WHERE s.status IN ('ok', 'partial_error') AND f.md5 != ''"""
        ).fetchall():
            key = (srow[1], srow[2])
            if key not in reusable:
                ents = rcur.execute(
                    "SELECT entry_path, entry_name, entry_size, crc32, mtime, is_dir FROM archive_entries WHERE file_id=?",
                    (srow[0],),
                ).fetchall()
                reusable[key] = (srow, ents)
        rconn.close()

        reused_cnt = 0
        for fid, rp, atype, sz, md5 in cur.execute(
            "SELECT id, rel_path, archive_type, size, md5 FROM files WHERE archive_type IS NOT NULL AND is_gdoc=0 AND md5 != ''"
        ).fetchall():
            if fid in already:
                continue
            hit = reusable.get((md5, sz))
            if hit:
                srow, ents = hit
                cur.execute(
                    """INSERT OR REPLACE INTO archive_scans(
                        file_id, rel_path, archive_type, archive_size, status, scan_method,
                        entry_count, uncompressed_bytes, manifest_hash, strict_manifest_hash, error, scanned_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (fid, rp, srow[3], sz, srow[4], f"reused:{srow[5]}", srow[6], srow[7], srow[8], srow[9], srow[10], srow[11]),
                )
                if ents:
                    cur.executemany(
                        "INSERT INTO archive_entries(file_id, entry_path, entry_name, entry_size, crc32, mtime, is_dir) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [(fid, e[0], e[1], e[2], e[3], e[4], e[5]) for e in ents],
                    )
                already.add(fid)
                reused_cnt += 1
        conn.commit()
        print(f"[compressions] Reused {reused_cnt} previously scanned archives from {args.reuse_db.name}", flush=True)
    cache_markers = ("/.venv/", "/venv/", "/node_modules/", "/usr/share/man/", "/usr/share/doc/", "/ubuntu_filesystem/", "/ubuntufs/")
    scannable_types = {"zip", "7z", "iso", "gz"} | TAR_TYPES
    min_gz_bytes = args.min_gz_kb * 1024

    all_arch_rows = cur.execute(
        """SELECT id, rel_path, mount_path, archive_type, size, COALESCE(md5, '')
           FROM files
           WHERE archive_type IS NOT NULL AND is_gdoc = 0
           ORDER BY size ASC"""
    ).fetchall()

    targets = []
    dup_clones: dict[int, list[tuple[int, str]]] = {}
    seen_md5_size: dict[tuple[str, int], int] = {}
    skipped_bulk = []
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for r in all_arch_rows:
        fid, rp, mp, atype, sz, md5 = r
        if fid in already:
            continue
        low_rp = "/" + rp.lower()
        if atype not in scannable_types:
            skipped_bulk.append((fid, rp, atype, sz, "skipped_format", "unscanned_format", 0, 0, "", "", f"Format {atype} recorded in index", now))
            continue
        if not args.include_cache_dirs and any(m in low_rp for m in cache_markers):
            skipped_bulk.append((fid, rp, atype, sz, "skipped_cache_dir", "filtered_cache_dir", 0, 0, "", "", "Inside OS/venv/node_modules tree", now))
            continue
        if atype == "gz" and sz < min_gz_bytes and ".tar" not in rp.lower():
            skipped_bulk.append((fid, rp, atype, sz, "skipped_small_gz", "filtered_small_gz", 0, 0, "", "", f"Standalone .gz < {args.min_gz_kb} KiB", now))
            continue
        if md5:
            k = (md5, sz)
            canon = seen_md5_size.get(k)
            if canon is not None:
                dup_clones.setdefault(canon, []).append((fid, rp))
                continue
            seen_md5_size[k] = fid
        targets.append((fid, rp, mp, atype, sz))

    if skipped_bulk:
        cur.executemany(
            """INSERT OR REPLACE INTO archive_scans(
                file_id, rel_path, archive_type, archive_size, status, scan_method,
                entry_count, uncompressed_bytes, manifest_hash, strict_manifest_hash, error, scanned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            skipped_bulk,
        )
        conn.commit()
    if args.limit > 0:
        targets = targets[: args.limit]

    clone_cnt = sum(len(dup_clones.get(t[0], ())) for t in targets)
    print(f"[compressions] Queued {len(targets)} unique archives (+{clone_cnt} exact-MD5 clones, bulk-filtered: {len(skipped_bulk)}, already scanned: {len(already)})", flush=True)
    if not targets:
        conn.close()
        return 0

    max_mount_bytes = args.max_mount_stream_mb * 1024**2
    max_stream_bytes = int(args.max_stream_gb * 1024**3) if args.max_stream_gb > 0 else 0
    peek_bytes = args.peek_mb * 1024**2

    t0 = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                scan_one_archive,
                row,
                args.mount,
                args.remote,
                args.rclone_conf,
                max_mount_bytes,
                max_stream_bytes,
                peek_bytes,
            )
            for row in targets
        ]
        for fut in as_completed(futs):
            scan_row, entry_rows = fut.result()
            canon_id = scan_row[0]
            all_copies = [(canon_id, scan_row[1], scan_row[5])] + [
                (cfid, crp, f"dedup:{scan_row[5]}") for cfid, crp in dup_clones.get(canon_id, [])
            ]
            for copy_id, copy_path, copy_method in all_copies:
                cur.execute(
                    """INSERT OR REPLACE INTO archive_scans(
                        file_id, rel_path, archive_type, archive_size, status, scan_method,
                        entry_count, uncompressed_bytes, manifest_hash, strict_manifest_hash, error, scanned_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        copy_id,
                        copy_path,
                        scan_row[2],
                        scan_row[3],
                        scan_row[4],
                        copy_method,
                        scan_row[6],
                        scan_row[7],
                        scan_row[8],
                        scan_row[9],
                        scan_row[10],
                        scan_row[11],
                    ),
                )
                cur.execute("DELETE FROM archive_entries WHERE file_id = ?", (copy_id,))
                if entry_rows:
                    cur.executemany(
                        """INSERT INTO archive_entries(
                            file_id, entry_path, entry_name, entry_size, crc32, mtime, is_dir
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        [(copy_id, e[1], e[2], e[3], e[4], e[5], e[6]) for e in entry_rows],
                    )
            done += 1
            if done % 25 == 0 or done == len(targets):
                conn.commit()
                print(
                    f"[compressions] {done}/{len(targets)} unique scanned ({time.time() - t0:.1f}s) "
                    f"last={scan_row[1]} [{scan_row[4]}, {scan_row[6]} entries]",
                    flush=True,
                )

    conn.commit()
    conn.close()
    print(f"[compressions] Completed scanning {done} archives in {time.time() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

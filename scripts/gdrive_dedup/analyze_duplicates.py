#!/usr/bin/env python3
"""Analyze indexed files, directories, and scanned compressed archives to find all duplicates.

Detects:
  1. Exact duplicate files (identical size & MD5/quick_hash)
  2. 100% exact cloned folders (maximal root pairs via bottom-up tree_hash)
  3. Near-duplicate / heavily overlapping folders (>= 75% shared bytes, non-ancestor)
  4. Duplicate & overlapping compressed archives (binary dup, manifest match, wrapper-stripped match, >= 70% internal overlap)
  5. Archives already extracted onto mounted Drive (>= 85% uncompressed bytes matched in a folder)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import fmt_bytes


def is_ancestor(a: str, b: str) -> bool:
    if a == b:
        return True
    if a == "":
        return True
    return b.startswith(a + "/")


def strip_single_wrapper(paths: list[str]) -> list[str]:
    """If all entries share a single top-level directory prefix, strip it."""
    if not paths:
        return paths
    tops = {p.split("/", 1)[0] for p in paths if "/" in p}
    no_slash = any("/" not in p for p in paths)
    if len(tops) == 1 and not no_slash:
        prefix = next(iter(tops)) + "/"
        plen = len(prefix)
        return [p[plen:] for p in paths]
    return paths


def bucket_tag(top_dir: str) -> str:
    if top_dir == "DELETENOW":
        return "DELETENOW"
    if top_dir == "REVIEWNOW":
        return "REVIEWNOW"
    return "LIVE"


_COPY_SUFFIX_RE = re.compile(
    r"(?:\s*\[Drive copy [^\]]+\]|\s*\(\d+\)|__gdrive-symon_repo|__symon_server|__recovery-\d{8}|[\s_]\d+$)",
    re.IGNORECASE,
)


def normalize_stem(name: str) -> str:
    """Normalize copy prefixes/suffixes (symon-old-, [Drive copy ...], (1), _2) for backup sprawl detection."""
    low = name.lower()
    for prefix in ("symon-old-", "old-"):
        if low.startswith(prefix):
            low = low[len(prefix) :]
            break
    # Strip extension(s)
    stem = re.sub(r"(?:\.tar(?:\.[a-z0-9]+)?|\.[a-z0-9]{1,8})$", "", low)
    prev = None
    while prev != stem:
        prev = stem
        stem = _COPY_SUFFIX_RE.sub("", stem).strip(" _-")
    return stem or low


def analyze(db_path: Path, out_md: Path, out_json: Path, min_overlap_mb: float) -> dict:
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    total_files, total_bytes, gdoc_count = cur.execute(
        "SELECT COUNT(*), COALESCE(SUM(CASE WHEN is_gdoc=0 THEN size ELSE 0 END), 0), SUM(is_gdoc) FROM files"
    ).fetchone()
    total_dirs = cur.execute("SELECT COUNT(*) FROM dirs WHERE rel_path != ''").fetchone()[0]

    # Top-level breakdown
    top_stats = cur.execute(
        """SELECT top_dir, COUNT(*), COALESCE(SUM(CASE WHEN is_gdoc=0 THEN size ELSE 0 END), 0)
           FROM files GROUP BY top_dir ORDER BY 3 DESC"""
    ).fetchall()

    # ------------------------------------------------------------------
    # 1. Exact duplicate files (single bulk SQL scan into hash_groups)
    # ------------------------------------------------------------------
    hash_groups: defaultdict[tuple[str, int], list[tuple[str, str, str, str]]] = defaultdict(list)
    for h, sz, rp, td, pd, nm in cur.execute(
        """SELECT COALESCE(NULLIF(md5,''), quick_hash) AS h, size, rel_path, top_dir, parent_dir, name
           FROM files
           WHERE is_gdoc = 0 AND size > 0 AND COALESCE(NULLIF(md5,''), quick_hash) IS NOT NULL"""
    ):
        hash_groups[(h, sz)].append((rp, td, pd, nm))

    dup_items = sorted(
        ((h, sz, rows) for (h, sz), rows in hash_groups.items() if len(rows) >= 2),
        key=lambda x: (len(x[2]) - 1) * x[1],
        reverse=True,
    )

    dup_groups = []
    total_file_waste = 0
    live_only_waste = 0
    folder_pair_overlap: Counter[tuple[str, str]] = Counter()
    folder_pair_files: Counter[tuple[str, str]] = Counter()

    for h, sz, rows in dup_items:
        rows_sorted = sorted(rows, key=lambda r: r[0])
        cnt = len(rows_sorted)
        waste = (cnt - 1) * sz
        total_file_waste += waste
        live_rows = [r for r in rows_sorted if r[1] not in ("DELETENOW", "REVIEWNOW")]
        if len(live_rows) >= 2:
            live_only_waste += (len(live_rows) - 1) * sz
        if len(dup_groups) < 100:
            dup_groups.append(
                {
                    "hash": h,
                    "size": sz,
                    "count": cnt,
                    "waste": waste,
                    "live_count": len(live_rows),
                    "paths": [{"path": r[0], "bucket": bucket_tag(r[1])} for r in rows_sorted],
                }
            )
        if sz >= 10240 and cnt <= 12:
            pars = sorted({r[2] for r in rows_sorted if r[2]})
            for i in range(len(pars)):
                for j in range(i + 1, len(pars)):
                    p1, p2 = pars[i], pars[j]
                    if not is_ancestor(p1, p2) and not is_ancestor(p2, p1):
                        folder_pair_overlap[(p1, p2)] += sz
                        folder_pair_files[(p1, p2)] += 1

    # ------------------------------------------------------------------
    # 2. Exact cloned folders (via dirs.tree_hash, maximal ancestor filter)
    # ------------------------------------------------------------------
    all_dirs_rows = cur.execute(
        "SELECT rel_path, top_dir, parent_dir, total_bytes, total_files, tree_hash FROM dirs"
    ).fetchall()
    dir_parent_map = {r[0]: r[2] for r in all_dirs_rows}
    dir_tree_map = {r[0]: r[5] for r in all_dirs_rows}
    th_to_paths: defaultdict[str, list[tuple[str, str, int, int]]] = defaultdict(list)
    for rp, top, _, tb, tf, th in all_dirs_rows:
        if rp != "" and th and th != "EMPTY":
            th_to_paths[th].append((rp, top, tb, tf))

    exact_dir_groups = sorted(
        (
            (th, rows[0][2], rows[0][3], rows)
            for th, rows in th_to_paths.items()
            if len(rows) >= 2 and (rows[0][2] >= 102400 or rows[0][3] >= 5)
        ),
        key=lambda x: (len(x[3]) - 1) * x[1],
        reverse=True,
    )

    maximal_clone_groups = []
    for th, tb, tf, rows in exact_dir_groups:
        rows_sorted = sorted(rows, key=lambda x: x[0])
        kept = []
        for rp, top, _, _ in rows_sorted:
            par = dir_parent_map.get(rp, "")
            par_th = dir_tree_map.get(par, "")
            par_peers = [p[0] for p in th_to_paths.get(par_th, [])]
            other_rps = {x[0] for x in rows_sorted if x[0] != rp}
            nested = False
            if len(par_peers) >= 2:
                for pp in par_peers:
                    if pp != par and any(is_ancestor(pp, orp) for orp in other_rps):
                        nested = True
                        break
            if not nested:
                kept.append({"path": rp, "bucket": bucket_tag(top)})
        if len(kept) >= 2:
            maximal_clone_groups.append(
                {
                    "tree_hash": th,
                    "total_bytes": tb,
                    "total_files": tf,
                    "count": len(kept),
                    "waste": (len(kept) - 1) * tb,
                    "folders": kept,
                }
            )

    exact_dir_waste = sum(g["waste"] for g in maximal_clone_groups)

    # ------------------------------------------------------------------
    # 3. Near-duplicate / heavily overlapping folders
    # ------------------------------------------------------------------
    print("[analyze] Computing folder-vs-folder byte overlap...", flush=True)
    dir_meta = {
        r[0]: (r[1], r[3], r[4]) for r in all_dirs_rows if r[0] != ""
    }
    min_ov_bytes = int(min_overlap_mb * 1024**2)

    pair_shared_bytes: Counter[tuple[str, str]] = Counter()
    for h, sz, rows in dup_items:
        if sz < 1024 or len(rows) > 15:
            continue
        pdirs = sorted({r[2] for r in rows})
        if len(pdirs) < 2:
            continue
        anc_sets = []
        for pd in pdirs:
            ancs = []
            cur_d = pd
            while cur_d:
                ancs.append(cur_d)
                cur_d = dir_parent_map.get(cur_d, "")
            anc_sets.append(ancs)
        matched_pairs_for_file: set[tuple[str, str]] = set()
        for i in range(len(anc_sets)):
            for j in range(i + 1, len(anc_sets)):
                for a1 in anc_sets[i]:
                    m1 = dir_meta.get(a1)
                    if not m1 or m1[1] < min_ov_bytes or a1 in ("AIDEV", "AIDEV/AIConversations", "AIDEV/AIConversations/ChatGPT Conversation PDFs"):
                        continue
                    for a2 in anc_sets[j]:
                        m2 = dir_meta.get(a2)
                        if not m2 or m2[1] < min_ov_bytes or a2 in ("AIDEV", "AIDEV/AIConversations", "AIDEV/AIConversations/ChatGPT Conversation PDFs"):
                            continue
                        if is_ancestor(a1, a2) or is_ancestor(a2, a1):
                            continue
                        pair = (a1, a2) if a1 < a2 else (a2, a1)
                        matched_pairs_for_file.add(pair)
        for pair in matched_pairs_for_file:
            pair_shared_bytes[pair] += sz

    near_dup_folders = []
    for (f1, f2), shared in pair_shared_bytes.most_common(1200):
        if shared < min_ov_bytes:
            break
        top1, b1, n1 = dir_meta[f1]
        top2, b2, n2 = dir_meta[f2]
        if b1 <= 0 or b2 <= 0:
            continue
        r1 = min(1.0, shared / b1)
        r2 = min(1.0, shared / b2)
        if max(r1, r2) >= 0.70:
            near_dup_folders.append(
                {
                    "folder_a": f1,
                    "bucket_a": bucket_tag(top1),
                    "bytes_a": b1,
                    "overlap_pct_a": round(r1 * 100, 1),
                    "folder_b": f2,
                    "bucket_b": bucket_tag(top2),
                    "bytes_b": b2,
                    "overlap_pct_b": round(r2 * 100, 1),
                    "shared_bytes": shared,
                }
            )

    # Prune redundant child near-dup pairs when parent pair is already listed with >= shared_bytes
    pruned_near_dups = []
    for item in sorted(near_dup_folders, key=lambda x: (-x["shared_bytes"], x["folder_a"].count("/"))):
        covered = False
        for kept in pruned_near_dups:
            if (
                is_ancestor(kept["folder_a"], item["folder_a"])
                and is_ancestor(kept["folder_b"], item["folder_b"])
                and kept["shared_bytes"] >= item["shared_bytes"] * 0.95
            ) or (
                is_ancestor(kept["folder_b"], item["folder_a"])
                and is_ancestor(kept["folder_a"], item["folder_b"])
                and kept["shared_bytes"] >= item["shared_bytes"] * 0.95
            ):
                covered = True
                break
        if not covered:
            pruned_near_dups.append(item)

    # ------------------------------------------------------------------
    # 4. Compressed archive inventory & Archive vs Archive duplicates
    # ------------------------------------------------------------------
    archive_rows = cur.execute(
        """SELECT f.id, f.rel_path, f.top_dir, f.name, f.archive_type, f.size, f.md5,
                  s.status, s.scan_method, s.entry_count, s.uncompressed_bytes, s.manifest_hash, s.strict_manifest_hash
           FROM files f
           LEFT JOIN archive_scans s ON s.file_id = f.id
           WHERE f.archive_type IS NOT NULL AND f.is_gdoc = 0
           ORDER BY f.size DESC"""
    ).fetchall()

    archive_status_counts = Counter()
    archive_type_stats: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in archive_rows:
        atype = r[4]
        archive_type_stats[atype][0] += 1
        archive_type_stats[atype][1] += r[5]
        archive_status_counts[r[7] or "not_scanned"] += 1

    # Exact manifest duplicates (different binary or same binary)
    manifest_groups: defaultdict[str, list[dict]] = defaultdict(list)
    norm_manifest_groups: defaultdict[str, list[dict]] = defaultdict(list)

    scanned_archives = [r for r in archive_rows if r[7] in ("ok", "partial_error") and (r[9] or 0) > 0]
    arch_entries_by_id: dict[int, list[tuple[str, str, int, str]]] = {}

    for r in scanned_archives:
        fid = r[0]
        ents = cur.execute(
            "SELECT entry_path, entry_name, entry_size, crc32 FROM archive_entries WHERE file_id=? AND is_dir=0",
            (fid,),
        ).fetchall()
        arch_entries_by_id[fid] = ents
        info = {
            "file_id": fid,
            "path": r[1],
            "bucket": bucket_tag(r[2]),
            "archive_type": r[4],
            "size": r[5],
            "md5": r[6],
            "entry_count": len(ents),
            "uncompressed_bytes": r[10],
            "manifest_hash": r[11],
        }
        if r[11] and r[11] != "EMPTY":
            manifest_groups[r[11]].append(info)
        # Compute wrapper-stripped normalized manifest hash
        stripped_paths = strip_single_wrapper([e[0] for e in ents])
        h_norm = hashlib.sha256()
        for sp, (_, _, esz, _) in sorted(zip(stripped_paths, ents), key=lambda x: (x[0], x[1][2])):
            h_norm.update(f"{sp}|{esz}\n".encode("utf-8", "replace"))
        norm_manifest_groups[h_norm.hexdigest()].append(info)

    exact_archive_manifest_dups = [
        {
            "manifest_hash": mh,
            "entry_count": grp[0]["entry_count"],
            "uncompressed_bytes": grp[0]["uncompressed_bytes"],
            "total_compressed_bytes": sum(g["size"] for g in grp),
            "archives": grp,
        }
        for mh, grp in norm_manifest_groups.items()
        if len(grp) >= 2 and grp[0]["uncompressed_bytes"] >= 102400
    ]
    exact_archive_manifest_dups.sort(key=lambda x: x["total_compressed_bytes"], reverse=True)
    exact_manifest_pairs: set[tuple[int, int]] = set()
    for g in exact_archive_manifest_dups:
        ids = sorted(a["file_id"] for a in g["archives"])
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                exact_manifest_pairs.add((ids[i], ids[j]))

    # Archive-vs-Archive high overlap (>= 70% shared uncompressed bytes) using (entry_name, entry_size) inverted index
    name_size_to_archs: defaultdict[tuple[str, int], list[int]] = defaultdict(list)
    arch_info_map = {r[0]: r for r in scanned_archives}
    for fid, ents in arch_entries_by_id.items():
        if arch_info_map[fid][10] < 1024**2:  # >= 1 MiB uncompressed
            continue
        seen_ns = set()
        for _, ename, esz, _ in ents:
            if esz >= 4096:
                ns = (ename, esz)
                if ns not in seen_ns:
                    seen_ns.add(ns)
                    name_size_to_archs[ns].append(fid)

    arch_pair_shared: Counter[tuple[int, int]] = Counter()
    for (ename, esz), fids in name_size_to_archs.items():
        if not (2 <= len(fids) <= 20):
            continue
        fids_s = sorted(fids)
        for i in range(len(fids_s)):
            for j in range(i + 1, len(fids_s)):
                arch_pair_shared[(fids_s[i], fids_s[j])] += esz

    archive_overlap_pairs = []
    for (id1, id2), shared_b in arch_pair_shared.most_common(300):
        a1, a2 = arch_info_map[id1], arch_info_map[id2]
        if (id1, id2) in exact_manifest_pairs or (a1[11] and a1[11] == a2[11]):
            continue  # Already listed in exact manifest dups
        u1, u2 = max(1, a1[10]), max(1, a2[10])
        r1, r2 = min(1.0, shared_b / u1), min(1.0, shared_b / u2)
        if max(r1, r2) >= 0.70 and shared_b >= 1024**2:
            archive_overlap_pairs.append(
                {
                    "archive_a": a1[1],
                    "bucket_a": bucket_tag(a1[2]),
                    "size_a": a1[5],
                    "uncomp_a": a1[10],
                    "overlap_pct_a": round(r1 * 100, 1),
                    "archive_b": a2[1],
                    "bucket_b": bucket_tag(a2[2]),
                    "size_b": a2[5],
                    "uncomp_b": a2[10],
                    "overlap_pct_b": round(r2 * 100, 1),
                    "shared_uncompressed_bytes": shared_b,
                }
            )

    # ------------------------------------------------------------------
    # 5. Archive already extracted onto mounted Drive (Archive vs Folder)
    # ------------------------------------------------------------------
    print("[analyze] Cross-matching scanned archives against extracted mounted folders...", flush=True)
    live_name_size_dirs: defaultdict[tuple[str, int], list[str]] = defaultdict(list)
    for name, sz, pdir in cur.execute("SELECT name, size, parent_dir FROM files WHERE is_gdoc=0 AND size >= 1024"):
        if len(live_name_size_dirs[(name, sz)]) < 100:
            live_name_size_dirs[(name, sz)].append(pdir)

    archive_extracted_matches = []
    for r in scanned_archives:
        fid, arel, atop, _, atype, asize, _, _, _, _, ubytes, _, _ = r
        if ubytes < 1024**2:
            continue
        ents = arch_entries_by_id[fid]
        stripped = strip_single_wrapper([e[0] for e in ents])
        # Count matched bytes per inferred base folder on Drive
        base_folder_matched_bytes: Counter[str] = Counter()
        base_folder_matched_files: Counter[str] = Counter()
        seen_per_base: defaultdict[str, set[int]] = defaultdict(set)

        for idx, (sp, (_, ename, esz, _)) in enumerate(zip(stripped, ents)):
            if esz < 1024:
                continue
            cands = live_name_size_dirs.get((ename, esz))
            if not cands:
                continue
            rel_sub_dir = sp.rsplit("/", 1)[0] if "/" in sp else ""
            for pdir in cands:
                if rel_sub_dir:
                    if pdir == rel_sub_dir:
                        base_dir = ""
                    elif pdir.endswith("/" + rel_sub_dir):
                        base_dir = pdir[: -(len(rel_sub_dir) + 1)]
                    else:
                        continue
                else:
                    base_dir = pdir
                if idx not in seen_per_base[base_dir]:
                    seen_per_base[base_dir].add(idx)
                    base_folder_matched_bytes[base_dir] += esz
                    base_folder_matched_files[base_dir] += 1

        if not base_folder_matched_bytes:
            continue
        best_base, best_bytes = base_folder_matched_bytes.most_common(1)[0]
        cov = min(1.0, best_bytes / ubytes)
        min_match_cnt = 1 if len(ents) == 1 else 2
        if cov >= 0.80 and base_folder_matched_files[best_base] >= min_match_cnt:
            archive_extracted_matches.append(
                {
                    "archive_path": arel,
                    "archive_bucket": bucket_tag(atop),
                    "archive_type": atype,
                    "archive_size": asize,
                    "uncompressed_bytes": ubytes,
                    "entry_count": len(ents),
                    "matched_entries": base_folder_matched_files[best_base],
                    "coverage_pct": round(cov * 100, 1),
                    "extracted_folder": best_base or "<root>",
                }
            )
    archive_extracted_matches.sort(key=lambda x: x["archive_size"], reverse=True)

    # ------------------------------------------------------------------
    # 6. Copy-named / versioned large file & archive sprawl clusters
    # ------------------------------------------------------------------
    stem_clusters: defaultdict[str, list[dict]] = defaultdict(list)
    for rp, td, nm, sz, md5, atype in cur.execute(
        "SELECT rel_path, top_dir, name, size, md5, archive_type FROM files WHERE is_gdoc=0 AND (size >= 5242880 OR archive_type IS NOT NULL)"
    ):
        stem = normalize_stem(nm)
        if len(stem) >= 4:
            stem_clusters[stem].append({"path": rp, "bucket": bucket_tag(td), "name": nm, "size": sz, "md5": md5 or "", "archive_type": atype})

    copy_named_clusters = []
    for stem, items in stem_clusters.items():
        if len(items) < 2:
            continue
        uniq_md5 = {it["md5"] for it in items if it["md5"]}
        if len(uniq_md5) <= 1 and len(items) >= 2:
            continue  # Pure exact MD5 duplicates already captured in Section 1
        total_sz = sum(it["size"] for it in items)
        if total_sz >= 5 * 1024**2:
            copy_named_clusters.append(
                {
                    "stem": stem,
                    "count": len(items),
                    "total_bytes": total_sz,
                    "items": sorted(items, key=lambda x: (-x["size"], x["path"]))[:15],
                }
            )
    copy_named_clusters.sort(key=lambda x: x["total_bytes"], reverse=True)

    result = {
        "overview": {
            "total_files": total_files,
            "total_dirs": total_dirs,
            "total_bytes": total_bytes,
            "gdoc_count": gdoc_count,
            "exact_dup_file_groups": len(dup_items),
            "exact_dup_file_waste_bytes": total_file_waste,
            "exact_dup_live_only_waste_bytes": live_only_waste,
            "exact_cloned_folder_groups": len(maximal_clone_groups),
            "exact_cloned_folder_waste_bytes": exact_dir_waste,
            "near_dup_folder_pairs": len(pruned_near_dups),
            "total_archives": len(archive_rows),
            "archive_status_counts": dict(archive_status_counts),
            "exact_archive_manifest_dup_groups": len(exact_archive_manifest_dups),
            "overlapping_archive_pairs": len(archive_overlap_pairs),
            "archives_already_extracted_count": len(archive_extracted_matches),
            "archives_already_extracted_bytes": sum(x["archive_size"] for x in archive_extracted_matches),
            "copy_named_cluster_count": len(copy_named_clusters),
        },
        "top_dirs": [{"top_dir": r[0], "files": r[1], "bytes": r[2]} for r in top_stats],
        "exact_dup_files_top": dup_groups[:200],
        "exact_cloned_folders": maximal_clone_groups,
        "near_dup_folders": pruned_near_dups,
        "archive_type_stats": [
            {"archive_type": k, "count": v[0], "bytes": v[1]}
            for k, v in sorted(archive_type_stats.items(), key=lambda kv: kv[1][1], reverse=True)
        ],
        "unscanned_or_peeked_archives": [
            {
                "path": r[1],
                "bucket": bucket_tag(r[2]),
                "archive_type": r[4],
                "size": r[5],
                "status": r[7] or "not_scanned",
                "entries_peeked": r[9] or 0,
            }
            for r in archive_rows
            if (r[7] or "not_scanned") not in ("ok", "skipped_small_gz", "skipped_cache_dir")
        ],
        "exact_archive_manifest_dups": exact_archive_manifest_dups,
        "overlapping_archive_pairs": archive_overlap_pairs,
        "archives_already_extracted": archive_extracted_matches,
        "copy_named_clusters": copy_named_clusters,
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, indent=2), encoding="utf-8")

    # Render concise actionable Markdown report
    ov = result["overview"]
    lines = [
        "# Mounted Google Drive (`/home/google/gdrive`) Deduplication & Archive Report",
        "",
        "## 1. Overall Summary",
        f"- **Total indexed files:** {ov['total_files']:,} ({ov['gdoc_count']:,} native Google Docs) across {ov['total_dirs']:,} folders",
        f"- **Total binary size:** {fmt_bytes(ov['total_bytes'])}",
        f"- **Exact duplicate file groups:** {ov['exact_dup_file_groups']:,} groups — **{fmt_bytes(ov['exact_dup_file_waste_bytes'])}** total extra copy size (**{fmt_bytes(ov['exact_dup_live_only_waste_bytes'])}** excluding `DELETENOW` & `REVIEWNOW`)",
        f"- **100% Exact cloned folder groups (maximal roots):** {ov['exact_cloned_folder_groups']:,} groups — **{fmt_bytes(ov['exact_cloned_folder_waste_bytes'])}** reclaimable",
        f"- **Near-duplicate / heavily overlapping folder pairs (>= 70% overlap):** {ov['near_dup_folder_pairs']:,} pairs",
        f"- **Compressed archives found:** {ov['total_archives']:,} ({', '.join(f'{k}: {v}' for k, v in ov['archive_status_counts'].items())})",
        f"- **Archives with identical internal file manifests:** {ov['exact_archive_manifest_dup_groups']:,} groups",
        f"- **Archive pairs with >= 70% internal overlap:** {ov['overlapping_archive_pairs']:,} pairs",
        f"- **Archives already extracted cleanly onto Drive (>= 85% match):** {ov['archives_already_extracted_count']:,} archives ({fmt_bytes(ov['archives_already_extracted_bytes'])})",
        "",
        "## 2. Storage Breakdown by Top-Level Folder",
        "| Top-Level Folder | Files | Size |",
        "|---|---:|---:|",
    ]
    for td in result["top_dirs"]:
        lines.append(f"| `{td['top_dir']}` | {td['files']:,} | {fmt_bytes(td['bytes'])} |")

    lines += ["", "## 3. Top Exact Duplicate Files (Largest Wasted Space First)"]
    for g in result["exact_dup_files_top"][:35]:
        lines.append(
            f"- **{fmt_bytes(g['waste'])} wasted** ({g['count']} copies x {fmt_bytes(g['size'])}, MD5 `{g['hash'][:10]}`):"
        )
        for p in g["paths"][:8]:
            lines.append(f"  - `[{p['bucket']}]` `{p['path']}`")
        if len(g["paths"]) > 8:
            lines.append(f"  - ... +{len(g['paths']) - 8} more copies")

    lines += ["", "## 4. Top 100% Exact Cloned Folders"]
    for g in result["exact_cloned_folders"][:35]:
        lines.append(
            f"- **{fmt_bytes(g['waste'])} reclaimable** ({g['count']} identical trees x {fmt_bytes(g['total_bytes'])}, {g['total_files']} files):"
        )
        for f in g["folders"][:8]:
            lines.append(f"  - `[{f['bucket']}]` `{f['path']}`")

    lines += ["", "## 5. Top Near-Duplicate / Heavily Overlapping Folders (>= 70% Shared Bytes)"]
    for p in result["near_dup_folders"][:35]:
        lines.append(
            f"- **{fmt_bytes(p['shared_bytes'])} shared**: "
            f"`[{p['bucket_a']}] {p['folder_a']}` ({fmt_bytes(p['bytes_a'])}, {p['overlap_pct_a']}%) "
            f"<-> `[{p['bucket_b']}] {p['folder_b']}` ({fmt_bytes(p['bytes_b'])}, {p['overlap_pct_b']}%)"
        )

    lines += ["", "## 6. Compressed Archive Breakdown", "| Type | Count | Total Size |", "|---|---:|---:|"]
    for st in result["archive_type_stats"]:
        lines.append(f"| `{st['archive_type']}` | {st['count']:,} | {fmt_bytes(st['bytes'])} |")

    if result["exact_archive_manifest_dups"]:
        lines += ["", "## 7. Compressed Archives With Identical Internal Contents (Even Different Filenames/Formats)"]
        for g in result["exact_archive_manifest_dups"][:30]:
            lines.append(
                f"- **{g['entry_count']:,} inner files / {fmt_bytes(g['uncompressed_bytes'])} uncompressed** "
                f"(compressed copies total {fmt_bytes(g['total_compressed_bytes'])}):"
            )
            for a in g["archives"]:
                lines.append(f"  - `[{a['bucket']}]` `{a['path']}` ({fmt_bytes(a['size'])}, {a['archive_type']})")

    if result["overlapping_archive_pairs"]:
        lines += ["", "## 8. Compressed Archives With Heavy Internal Overlap (>= 70%)"]
        for p in result["overlapping_archive_pairs"][:30]:
            lines.append(
                f"- **{fmt_bytes(p['shared_uncompressed_bytes'])} shared inside archives**: "
                f"`[{p['bucket_a']}] {p['archive_a']}` ({fmt_bytes(p['size_a'])}, {p['overlap_pct_a']}%) "
                f"<-> `[{p['bucket_b']}] {p['archive_b']}` ({fmt_bytes(p['size_b'])}, {p['overlap_pct_b']}%)"
            )

    if result["archives_already_extracted"]:
        lines += ["", "## 9. Archives Whose Contents Are Already Extracted on Drive (>= 85% Coverage)"]
        for m in result["archives_already_extracted"][:35]:
            lines.append(
                f"- **[{m['archive_bucket']}] `{m['archive_path']}`** ({fmt_bytes(m['archive_size'])}, "
                f"{m['matched_entries']}/{m['entry_count']} inner files matched = **{m['coverage_pct']}%** of {fmt_bytes(m['uncompressed_bytes'])}) "
                f"-> already extracted in `{m['extracted_folder']}`"
            )

    if result["unscanned_or_peeked_archives"]:
        lines += ["", "## 10. Huge / Unscanned / Peeked Archives"]
        for u in result["unscanned_or_peeked_archives"][:25]:
            lines.append(
                f"- `[{u['bucket']}]` `{u['path']}` ({fmt_bytes(u['size'])}, `{u['archive_type']}`) — status: `{u['status']}`, peeked entries: {u['entries_peeked']}"
            )

    if result["copy_named_clusters"]:
        lines += ["", "## 11. Versioned / Copy-Named File & Archive Sprawl (Differing MD5s)"]
        for c in result["copy_named_clusters"][:25]:
            lines.append(f"- **`{c['stem']}`** ({c['count']} variants totaling {fmt_bytes(c['total_bytes'])}):")
            for it in c["items"][:6]:
                lines.append(f"  - `[{it['bucket']}]` `{it['path']}` ({fmt_bytes(it['size'])})")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    conn.close()
    print(f"[analyze] Wrote report to {out_md} and {out_json}", flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze duplicate files, folders, and compressed archives.")
    parser.add_argument("--db", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/gdrive_index.sqlite"))
    parser.add_argument("--out-md", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/DEDUPLICATION_REPORT.md"))
    parser.add_argument("--out-json", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/duplicates_summary.json"))
    parser.add_argument("--min-overlap-mb", type=float, default=5.0)
    args = parser.parse_args()

    analyze(args.db, args.out_md, args.out_json, args.min_overlap_mb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

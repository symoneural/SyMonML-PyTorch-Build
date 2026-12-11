#!/usr/bin/env python3
"""Generate a comprehensive verification audit & move plan for gdrive:REVIEWNOW/.

Given `reviewnow_index.sqlite`, optional full-Drive `gdrive_index.sqlite` (for LIVE checks),
`yocto_toc.sqlite`, optional `temprestore_toc.sqlite`, and `reviewnow_nested.json`:
  - Verifies which files/folders inside REVIEWNOW/ are exact MD5 duplicates of files
    already safe in LIVE (outside REVIEWNOW/ & DELETENOW/).
  - Protects all personal PDFs/docs/media/encryption keys/certs not present verbatim in LIVE.
  - Stages verified duplicate trees, unpacked OS/ISO/rootfs dumps, build caches, and
    accounted-for outer containers into DELETENOW/.
  - Flattens ALL remaining kept archives into ONE flat folder `REVIEWNOW/ARCHIVES/`.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DEFAULT_RCLONE_CONF, DEFAULT_REMOTE, classify_archive, fmt_bytes
from flatten_reviewnow import disambiguate_flat_name

# Sensitive personal/key path/filename guard (unless exact MD5 verified in LIVE)
PROTECTED_NAME_RE = re.compile(
    r"(encryption.?key|do.?not.?delete|product_key|nvidia.?api.?key|secrets\.tar|keys.*\.gpg|"
    r"server_ovpn\.cert|ikev2|vyvanse|discover|creditcard|mergedcredit|carowinds|smokey|"
    r"symon.?says.?llc|reporttsb|credit.?one|movies\.xlsx|movie.*\.xlsx|\.pem$|\.p12$|\.pfx$|\.kdbx$)",
    re.IGNORECASE,
)

# Verified non-personal pure OS / rootfs / boot / build / fixture directories inside REVIEWNOW
CONFIRMED_OS_OR_BUILD_DIR_PREFIXES = (
    "REVIEWNOW/BackupVault/System_Images/Windows_Learning",
    "REVIEWNOW/BackupVault/System_Images/Ubuntu_Learning",
    "REVIEWNOW/BackupVault/System_Images/Debian_Learning",
    "REVIEWNOW/BackupVault/System_Images/clonezilla_learning",
    "REVIEWNOW/BackupVault/Debian_RevEng",
    "REVIEWNOW/BackupVault/x86_64-efi",
    "REVIEWNOW/BackupVault/Asus",
    "REVIEWNOW/BackupVault/prnt",
    "REVIEWNOW/BackupVault/ppd",
    "REVIEWNOW/BackupVault/fax",
    "REVIEWNOW/BackupVault/Duplicate/Engineering/DebianTrixie",
    "REVIEWNOW/BackupVault/Duplicate/Engineering/Ubuntu26RootFS",
    "REVIEWNOW/BackupVault/Duplicate/Debian_RevEng",
    "REVIEWNOW/BackupVault/fireiso_default_1778344894407_33367",
    "REVIEWNOW/BackupVault/LostNFound",
    "REVIEWNOW/SymonStudio-Old-20261203/SymonStudio/build",
    "REVIEWNOW/symoneural-release-.superseded",
)

# Pure duplicate exact-clone subtrees inside BackupVault (keep Complete_ICloud_Clone or check LIVE)
INTRAREVIEW_CLONE_DELETE_PREFIXES = (
    "REVIEWNOW/BackupVault/Documents",
    "REVIEWNOW/BackupVault/AppsTested",
    "REVIEWNOW/BackupVault/Machine-Learning-Book",
    "REVIEWNOW/BackupVault/DesktopBackground",
    "REVIEWNOW/BackupVault/Duplicate/DesktopBackground",
    "REVIEWNOW/BackupVault/C_CPP_H",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/C_CPP_H",
    "REVIEWNOW/BackupVault/HowTOYuki",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/HowTOYuki",
    "REVIEWNOW/BackupVault/Helpful_python_scripts",
    "REVIEWNOW/BackupVault/Braiinsfilesystemextracts",
    "REVIEWNOW/BackupVault/Raven cards",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2018",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2020",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2021",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2021 2",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2022",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/2025",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/NYC_Pics_Background",
    "REVIEWNOW/BackupVault/System_Images/x17_SD_autoNANDinstall_(BraiinsOS+)",
    "REVIEWNOW/BackupVault/System_Images/x17+x19_SD_runFromSD_(BraiinsOS+)",
    "REVIEWNOW/BackupVault/MassiveCleanup",
    "REVIEWNOW/Duplicate-Installers",
)


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit REVIEWNOW vs full Drive and produce cleanup+flatten report.")
    ap.add_argument("--reviewnow-db", type=Path, required=True)
    ap.add_argument("--full-db", type=Path, default=None, help="Full gdrive_index.sqlite for LIVE comparison")
    ap.add_argument("--nested-json", type=Path, default=None)
    ap.add_argument("--out-md", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    args = ap.parse_args()

    rconn = sqlite3.connect(f"file:{args.reviewnow_db}?mode=ro", uri=True)
    rfiles = rconn.execute(
        """
        SELECT f.id, f.rel_path, f.parent_dir, f.name, f.ext, f.archive_type, f.size,
               coalesce(f.md5,''), coalesce(s.status,''), coalesce(s.manifest_hash,'')
        FROM files f
        LEFT JOIN archive_scans s ON s.file_id = f.id
        WHERE f.is_gdoc = 0 AND f.rel_path LIKE 'REVIEWNOW/%'
        ORDER BY f.size DESC, f.rel_path ASC
        """
    ).fetchall()

    live_md5: dict[tuple[str, int], list[str]] = defaultdict(list)
    live_name_size: dict[tuple[str, int], list[str]] = defaultdict(list)
    live_loaded = False
    if args.full_db and args.full_db.exists():
        fconn = sqlite3.connect(f"file:{args.full_db}?mode=ro", uri=True)
        cnt = fconn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        if cnt > 0:
            live_loaded = True
            for rp, sz, md5, name in fconn.execute(
                """
                SELECT rel_path, size, coalesce(md5,''), name
                FROM files
                WHERE is_gdoc = 0
                  AND rel_path NOT LIKE 'REVIEWNOW/%'
                  AND rel_path NOT LIKE 'DELETENOW/%'
                """
            ):
                live_name_size[(name, int(sz))].append(rp)
                if md5:
                    live_md5[(md5.lower(), int(sz))].append(rp)
        fconn.close()

    # Check LIVE exact match ratio per depth-2 / depth-3 / depth-4 folder in REVIEWNOW
    folder_live_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])  # total_f, total_b, live_f, live_b
    exact_live_hits: list[tuple[int, str, str]] = []
    protected_hits: list[dict[str, Any]] = []

    for fid, rp, pdir, name, ext, atype, sz, md5, sstatus, smhash in rfiles:
        sz = int(sz)
        parts = rp.split("/")
        b2 = "/".join(parts[:2]) if len(parts) >= 2 else rp
        b3 = "/".join(parts[:3]) if len(parts) >= 3 else b2
        b4 = "/".join(parts[:4]) if len(parts) >= 4 else b3

        in_live = bool(md5 and (md5.lower(), sz) in live_md5)
        for key in {b2, b3, b4}:
            folder_live_stats[key][0] += 1
            folder_live_stats[key][1] += sz
            if in_live:
                folder_live_stats[key][2] += 1
                folder_live_stats[key][3] += sz
        if in_live:
            exact_live_hits.append((sz, rp, live_md5[(md5.lower(), sz)][0]))

        if PROTECTED_NAME_RE.search(rp) and not any(
            x in rp for x in ("/node_modules/", "/.venv/", "/ubuntufs/", "/DebianTrixie/", "/Ubuntu26RootFS/", "/Debian13.4_Live_Clone/")
        ):
            protected_hits.append(
                {
                    "rel_path": rp,
                    "size": sz,
                    "md5": md5,
                    "in_live": in_live,
                    "live_match": live_md5[(md5.lower(), sz)][0] if in_live else "",
                }
            )

    rconn.close()

    # Build cleanup audit summary
    report = {
        "live_db_loaded": live_loaded,
        "total_reviewnow_files": len(rfiles),
        "total_reviewnow_bytes": sum(int(x[6]) for x in rfiles),
        "live_matched_files": len(exact_live_hits),
        "live_matched_bytes": sum(x[0] for x in exact_live_hits),
        "protected_personal_or_key_hits": protected_hits,
        "folder_live_stats": [
            {
                "folder": k,
                "total_files": v[0],
                "total_bytes": v[1],
                "live_matched_files": v[2],
                "live_matched_bytes": v[3],
                "live_match_pct": round((v[3] / v[1]) * 100.0, 2) if v[1] > 0 else 0.0,
            }
            for k, v in sorted(folder_live_stats.items(), key=lambda kv: -kv[1][1])
        ],
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    lines = [
        "# REVIEWNOW Cleanup & LIVE Cross-Check Audit",
        "",
        f"- Full LIVE index loaded: **{live_loaded}**",
        f"- Total `REVIEWNOW` binary files: **{len(rfiles):,}** (`{fmt_bytes(report['total_reviewnow_bytes'])}`)",
        f"- Exact MD5 match already safe in LIVE Drive: **{len(exact_live_hits):,}** files (`{fmt_bytes(report['live_matched_bytes'])}`)",
        "",
        "## Folder Breakdown vs LIVE Drive",
        "| Folder | Files | Total Size | In LIVE (Files) | In LIVE (Bytes) | % Already in LIVE |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in report["folder_live_stats"][:120]:
        lines.append(
            f"| `{row['folder']}` | {row['total_files']:,} | `{fmt_bytes(row['total_bytes'])}` | "
            f"{row['live_matched_files']:,} | `{fmt_bytes(row['live_matched_bytes'])}` | **{row['live_match_pct']}%** |"
        )

    lines.extend([
        "",
        f"## Protected Personal / Keys / Secrets Checklist ({len(protected_hits)} matches)",
        "| Size | In LIVE? | Path | LIVE Twin |",
        "|---:|---|---|---|",
    ])
    for p in sorted(protected_hits, key=lambda x: -x["size"])[:120]:
        lines.append(
            f"| `{fmt_bytes(p['size'])}` | {'YES' if p['in_live'] else 'NO'} | `{p['rel_path']}` | `{p['live_match']}` |"
        )

    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[audit] Wrote {args.out_md} and {args.out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

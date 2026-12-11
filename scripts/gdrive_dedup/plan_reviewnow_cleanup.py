#!/usr/bin/env python3
"""Build a verified, collision-free cleanup + rescue + archive-flattening plan for gdrive:REVIEWNOW/.

Partitioning rules (100% accounted across all files in gdrive_index.sqlite under REVIEWNOW/):
  1. Skip anything already inside REVIEWNOW/ARCHIVES/ or REVIEWNOW/Kept-Personal-And-Keys/.
  2. Skip root tarball REVIEWNOW/symon-old-temprestore.tar.gz only if --defer-temprestore is set
     (otherwise include in delete_file_moves once nested extraction is verified).
  3. Rescue every unique non-LIVE personal doc/photo/key/chat-media/unique-firmware-img/non-bloat note
     into REVIEWNOW/Kept-Personal-And-Keys/<category>/... (deduplicated by MD5 inside REVIEWNOW).
  4. Flatten every unique non-LIVE, non-OS/non-fixture archive into ONE flat folder:
     REVIEWNOW/ARCHIVES/<collision-safe filename>.
  5. Everything else (LIVE duplicates, intra-REVIEWNOW dupes, OS ISOs/pool .debs/manpages, rootfs dumps,
     build artifacts, .venv/node_modules, FireStick Android framework, hplip source unpack, third-party
     downloadable installers, macOS ._*, empty zips, test fixtures) is staged cleanly to DELETENOW/.

Because flatten_reviewnow.execute_plan() runs ALL rescue_moves + flatten_archive_moves + delete_file_moves
FIRST and aborts on any error BEFORE running delete_dir_moves, we can evacuate kept files cleanly in ~350-550
file moves and then move every remaining top-level folder into DELETENOW in ~15 instant O(1) dir moves!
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
from common import classify_archive, fmt_bytes
from flatten_reviewnow import disambiguate_flat_name

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
DEFAULT_INDEX_DB = OUTPUT_DIR / "gdrive_index.sqlite"

# Confirmed whole-directory delete trees where NO kept/rescued archive OR personal file resides
# (or whose tiny unique items are explicitly handled before moving).
PURE_DELETE_DIR_PREFIXES = (
    "REVIEWNOW/Duplicate-Installers/",
    "REVIEWNOW/BackupVault/System_Images/Windows_Learning/",
    "REVIEWNOW/BackupVault/System_Images/Ubuntu_Learning/",
    "REVIEWNOW/BackupVault/System_Images/Debian_Learning/",
    "REVIEWNOW/BackupVault/System_Images/clonezilla_learning/",
    "REVIEWNOW/BackupVault/System_Images/RavenCalc/",
    "REVIEWNOW/BackupVault/System_Images/ravencalc [cde715f11074]/",
    "REVIEWNOW/BackupVault/System_Images/x17_SD_autoNANDinstall_(BraiinsOS+)/",
    "REVIEWNOW/BackupVault/System_Images/x17+x19_SD_runFromSD_(BraiinsOS+)/",
    "REVIEWNOW/BackupVault/Complete_ICloud_Clone/",
    "REVIEWNOW/BackupVault/AppsTested/",
    "REVIEWNOW/BackupVault/Debian_RevEng/",
    "REVIEWNOW/BackupVault/Duplicate/Debian_RevEng/",
    "REVIEWNOW/BackupVault/Duplicate/debianinstallfiles/",
    "REVIEWNOW/BackupVault/Duplicate/Engineering/DebianTrixie/",
    "REVIEWNOW/BackupVault/Duplicate/Engineering/Ubuntu26RootFS/",
    "REVIEWNOW/BackupVault/Duplicate/Documents/Documents/FireStick_Stuff/",
    "REVIEWNOW/BackupVault/Duplicate/Documents/FireStick_Stuff/",
    "REVIEWNOW/BackupVault/Driveisdumb-20260626T043057Z-3-008/Driveisdumb/Desktop/Engineering/DebianTrixie/",
    "REVIEWNOW/BackupVault/Driveisdumb-20260626T043057Z-3-008/Driveisdumb/Desktop/Engineering/Ubuntu26RootFS/",
    "REVIEWNOW/BackupVault/Driveisdumb-20260626T043057Z-3-008/Driveisdumb/Desktop/Debian_RevEng/",
    "REVIEWNOW/BackupVault/Driveisdumb-20260626T043057Z-3-008/Driveisdumb/Desktop/Documents/Documents/FireStick_Stuff/",
    "REVIEWNOW/BackupVault/fireiso_default_1778344894407_33367/",
    "REVIEWNOW/BackupVault/Asus/",
    "REVIEWNOW/BackupVault/x86_64-efi/",
    "REVIEWNOW/BackupVault/ubuntu/",
    "REVIEWNOW/BackupVault/Braiinsfilesystemextracts/",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/Braiinsfilesystemextracts/",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Braiinsfilesystemextracts/",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/File_Types_by_program/RootFS_Extract/",
    "REVIEWNOW/BackupVault/Systems/Backups/LokisAsicTester/",
    "REVIEWNOW/BackupVault/MassiveCleanup/",
    "REVIEWNOW/BackupVault/DesktopBackground/",
    "REVIEWNOW/BackupVault/Raven cards/",
    "REVIEWNOW/BackupVault/C_CPP_H/",
    "REVIEWNOW/BackupVault/Helpful_python_scripts/",
    "REVIEWNOW/BackupVault/Pete/",
    "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Pete/",
    "REVIEWNOW/BackupVault/HowTOYuki/",
    "REVIEWNOW/BackupVault/Machine-Learning-Book/",
    "REVIEWNOW/BackupVault/Projects/AppsTested/",
    "REVIEWNOW/BackupVault/LostNFound/",
    "REVIEWNOW/SymonStudio-Old-20261203/SymonStudio/build/",
    "REVIEWNOW/SymonStudio-Old-20261203/SymonStudio/src/",
) + tuple(
    f"REVIEWNOW/BackupVault/{h}/"
    for h in ("ui", "ui4", "ui5", "base", "ip", "doc", "fax", "prnt", "ppd", "copier", "common", "selinux", "pcard", "plugins", "protocol")
)

NON_PROJECT_INSTALLER_ARCHIVES = {
    "icaclient_26.01.0.150_amd64.deb",
    "code_1.108.0-1767881962_amd64.deb",
    "fireiso-2.0.0-amd64.iso",
}

HPLIP_ROOT_FILES = {
    "Makefile.in", "configure", "bootmgr", "COPYING", "Dat2drv.cpp", "cups_drv.inc",
    "dat2drv.py", "configure.in", "hplip.list.in", "fab.py", "etc folder info.abw",
    "unload.py", "sendfax.py", "depcomp", "hpssd.py", "copyright", "install-sh",
    "plugin.py", "doctor.py", "logcapture.py", "makecopies.py", "align.py",
    "toolbox.py", "install.py", "hplipclassdriver.spec", "hpdio.py", "config_usb_printer.py",
    "levels.py", "firmware.py", "testpage.py", "makeuri.py", "query.py", "systray.py",
    "class_cups_drv.inc", "print.py", "diagnose_plugin.py", "diagnose_queues.py",
    "FindPPD.cpp", "createPPD.sh", "timedate.py", "uninstall.py", "pkservice.py",
    "hpijs-drv", "printsettings.py", "Normalize.h", "wificonfig.py", "devicesettings.py",
    "faxsetup.py", "linefeedcal.py", "pqdiag.py", "class_rpm_build.sh", "hplip_clean.sh",
    "Common.h", "hplip.conf.in", "__init__.py", "hplip-install", "checksumupdate",
    "init-suse-firewall", "FindPPD.h", "init-iptables-firewall", "hplip.desktop.in",
    "hplip-systray.desktop.in", "unreleased.inc", "hplip-3.26.4.run",
}

DOC_KEEP_EXTS = {".pdf", ".docx", ".doc", ".xlsx", ".csv", ".abw", ".ovpn", ".pem", ".pub", ".enc"}
MEDIA_KEEP_EXTS = {".heic", ".mov", ".mp4"}

TEST_FIXTURE_PREFIXES = (
    "._", "fox", "test", "ok5", "hithere", "fakedevice", "unlzma",
    "unzip_bad", "hufts", "hello.7z", "crypt", "crypcomp", "zip64",
    "bad-efs", "encrypt-", "tensorrt_llm",
)

PERSONAL_NAME_RE = re.compile(
    r"(id card|symon says llc|movie|hurricanes|recruiting|recuriting|uncategorized|newreleases|live |profiles|donotdelete|secret|key|cert|ovpn)",
    re.I,
)


def is_in_delete_prefix(rel: str) -> bool:
    return any(rel == p.rstrip("/") or rel.startswith(p) for p in PURE_DELETE_DIR_PREFIXES)


def is_noise_code_path(rel: str) -> bool:
    low = rel.lower()
    return any(
        t in low
        for t in (
            "/.venv/", "/node_modules/", "/__pycache__/", "/site-packages/",
            "/dist-packages/", "/.git/", "/File_Types_by_program/".lower(),
            "/braiinsfilesystemextracts/", "/_bsp/", "/export/", "/logs/",
        )
    )


def canonical_preference_key(rel: str, name: str) -> tuple[int, int, int, str]:
    low = rel.lower()
    is_copy = 1 if ("copy of " in name.lower() or "/duplicate/" in low or "/recovered from " in low) else 0
    is_numbered = 1 if re.search(r" \(\d+\)\.| \d\.", name) else 0
    return (is_copy, is_numbered, len(rel), rel)


def disambiguate_rescue_name(rel_path: str, subdir: str, used: set[str]) -> str:
    name = rel_path.rsplit("/", 1)[-1]
    cand = f"{subdir}/{name}" if subdir else name
    if cand not in used:
        used.add(cand)
        return cand
    p = Path(name)
    hint = "__".join(Path(rel_path).parent.parts[-2:]).replace(" ", "_")[:32]
    n = 1
    while True:
        suffix_n = f"_{n}" if n > 1 else ""
        c = f"{subdir}/{p.stem}__{hint}{suffix_n}{p.suffix}" if subdir else f"{p.stem}__{hint}{suffix_n}{p.suffix}"
        if c not in used:
            used.add(c)
            return c
        n += 1


def should_keep_archive(rel: str, name: str, sz: int, md5: str, live_md5: set[str]) -> bool:
    if md5 and md5 in live_md5:
        return False
    if is_in_delete_prefix(rel):
        return False
    if rel in (
        "REVIEWNOW/symon-old-temprestore.tar.gz",
        "REVIEWNOW/symon-yocto-build__recovery-20260927.tar.gz",
        "REVIEWNOW/symoneural-ui-duplicatee__recovery-20260927.tar.gz",
        "REVIEWNOW/BackupVault/Exploded_Individual_Playlists.zip",
    ):
        return False
    if rel.startswith("REVIEWNOW/BackupVault/Driveisdumb-20260626T043057Z-3-") and rel.endswith(".zip"):
        return False
    if name in NON_PROJECT_INSTALLER_ARCHIVES:
        return False
    if name.startswith("source_removed_") and sz < 2048:
        return False
    if name.startswith("._") or "/.venv/" in rel or "/node_modules/" in rel:
        return False
    if "/aftka_dump/" in rel or "/symonML_VITIS/" in rel:
        return False
    if rel.startswith("REVIEWNOW/Archive Recovery") and name.startswith(TEST_FIXTURE_PREFIXES):
        return False
    if name.startswith("wrapped.com.vladsch."):
        return False
    # Exclude HPLIP compressed PPD/PCL printer drivers & empty 22B NTUSER.zip & tiny test html.txt.gz
    low_name = name.lower()
    if low_name.endswith((".ppd.gz", ".pcl.gz", ".ldl.gz")) or low_name in ("clean_page.pdf.gz", "html.txt.gz", "ntuser.zip"):
        return False
    if sz <= 22:
        return False
    # Exclude Debian/Ubuntu apt/manpage/chroot .gz & .deb inside BackupVault/Driveisdumb-008
    if "/etc/alternatives/" in rel or "/usr/share/man/" in rel or "/usr/lib/" in rel or "/usr/share/doc/" in rel:
        return False
    # Firmware Antminer/T17/S17/S17Pro duplicated or uramdisk.image.gz in BackupVault rootfs? Wait: keep canonical unique uramdisk.image*.gz and firmware zips!
    return True


def classify_rescue_bucket(rel: str, name: str, ext: str, sz: int) -> str | None:
    """Return Kept-Personal-And-Keys/<subdir> if this non-LIVE, non-archive file should be rescued."""
    if rel.startswith("REVIEWNOW/BackupVault/System_Images/x19_"):
        return "Braiins-Firmware-Images"
    if is_in_delete_prefix(rel):
        return None
    if is_noise_code_path(rel):
        # Preserve chatextract explicitly even if inside DamagedProgramsNFiles
        if not rel.startswith("REVIEWNOW/BackupVault/DamagedProgramsNFiles/mychatgpt/chatextract/"):
            return None
    # Root tarballs & installers
    if rel in (
        "REVIEWNOW/symon-old-temprestore.tar.gz",
        "REVIEWNOW/symon-yocto-build__recovery-20260927.tar.gz",
        "REVIEWNOW/symoneural-ui-duplicatee__recovery-20260927.tar.gz",
    ):
        return None
    if rel in (
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/petalinux-v2023.2-10121855-installer.run",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/Third_Party_Software_End_User_License_Agreement.txt",
        "REVIEWNOW/BackupVault/Duplicate/NVIDIA-Linux-x86_64-595.71.05.run",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/hplip-3.25.8.run",
        "REVIEWNOW/BackupVault/hplip-3.26.4.run",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/braiins-toolbox-macos-x86_64.dmg",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/SYMONEURAL-TV 2",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Ravencalc_Projects/SYMONEURAL-TV",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/symon_gui-installer",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/iptvsmarters.sqlite",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/blend_nbstx.t02z",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/rolldown-binding.linux-x64-gnu.node",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/index",
        "REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/resources.pak",
        "REVIEWNOW/BackupVault/Duplicate/pipeline_audit.log",
        "REVIEWNOW/BackupVault/gdrive_tree.json",
    ):
        return None
    # Skip BackupVault HPLIP root dump files
    if rel.startswith("REVIEWNOW/BackupVault/") and rel.count("/") == 2 and (name in HPLIP_ROOT_FILES or name.startswith("hplip-install_")):
        return None
    # Skip Archive Recovery test fixtures / AppleDouble
    if rel.startswith("REVIEWNOW/Archive Recovery"):
        if name.endswith(".enc"):
            return "Personal-And-Keys"
        return None

    low_name = name.lower()
    if (
        not low_name.endswith(".exe")
        and (low_name.endswith(".enc") or low_name in ("key.pem", "cert.pem", "donotdelete") or PERSONAL_NAME_RE.search(name))
    ):
        if low_name.endswith((".png", ".jpg", ".jpeg", ".bmp", ".svg", ".log")) and "key" not in low_name and "card" not in low_name:
            pass
        elif not rel.startswith("REVIEWNOW/BackupVault/Projects/") and "/SymonStudio/src/" not in rel:
            return "Personal-And-Keys"

    if rel.startswith("REVIEWNOW/BackupVault/DamagedProgramsNFiles/mychatgpt/chatextract/"):
        sub = rel[len("REVIEWNOW/BackupVault/DamagedProgramsNFiles/mychatgpt/chatextract/"):]
        parent_sub = sub.rsplit("/", 1)[0] if "/" in sub else ""
        return f"ChatGPT-Media/{parent_sub}" if parent_sub else "ChatGPT-Media"

    if rel.startswith("REVIEWNOW/BackupVault/Screenshots/"):
        return "Screenshots"

    if (
        rel.startswith("REVIEWNOW/BackupVault/DamagedProgramsNFiles/Media/")
        or rel.startswith("REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/Media/")
        or low_name.endswith(tuple(MEDIA_KEEP_EXTS))
    ):
        return "Media"

    if low_name.endswith(tuple(DOC_KEEP_EXTS)):
        if low_name.endswith(".docx"):
            return "Docx-Documents"
        return "Documents-And-PDFs"

    if rel.startswith("REVIEWNOW/BackupVault/Documents/"):
        return "Documents-And-PDFs"

    if rel.startswith("REVIEWNOW/BackupVault/symonML_VITIS/") and (
        low_name.endswith((".bit", ".xsa", "ps7_init.c", "ps7_init_gpl.c", "ps7_init.html", "ps7_init.tcl")) or name == "symonML_vitis"
    ):
        return "SymonML-FPGA"

    if rel.startswith("REVIEWNOW/symon-tools-superseded/"):
        return "Symon-Tools-And-Scripts"

    if rel.startswith(("REVIEWNOW/BackupVault/old-symoneural-view/", "REVIEWNOW/BackupVault/BuildonDeb/src/")) and low_name.endswith((".py", ".svg", ".txt", ".md")):
        return "Old-Symoneural-Source"

    if rel.startswith("REVIEWNOW/BackupVault/") and rel.count("/") == 2 and sz <= 1048576:
        return "BackupVault-Scripts-And-Notes"

    if rel.startswith("REVIEWNOW/BackupVault/DamagedProgramsNFiles/Data/") and low_name in (
        "lofi - anime girl2.png", "lofi - anime girl balcony.jpeg",
    ):
        return "Media"

    if rel.startswith("REVIEWNOW/BackupVault/Duplicate/Documents/") and low_name in (
        "7ed3e6a2-9b21-41f3-abb0-30f0aca7cf79.png", "firestick.txt", "fireiso200.txt", "asus_rootfsextract.txt", "javadoc.exe",
    ):
        return "Documents-And-PDFs" if not low_name.endswith(".exe") else None

    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Build verified REVIEWNOW cleanup, rescue, and flat-archive plan.")
    ap.add_argument("--db", type=Path, default=DEFAULT_INDEX_DB)
    ap.add_argument("--out-plan", type=Path, default=OUTPUT_DIR / "reviewnow_cleanup_plan.json")
    ap.add_argument("--out-md", type=Path, default=OUTPUT_DIR / "REVIEWNOW_CLEANUP_PLAN.md")
    ap.add_argument("--defer-temprestore", action="store_true", help="Do not move symon-old-temprestore.tar.gz yet (while nested stream runs).")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    live_md5 = {
        r[0]
        for r in conn.execute(
            "SELECT md5 FROM files WHERE is_gdoc=0 AND md5 IS NOT NULL AND rel_path NOT LIKE 'REVIEWNOW/%' AND rel_path NOT LIKE 'DELETENOW/%'"
        )
    }

    rn_files = conn.execute(
        "SELECT rel_path, name, ext, archive_type, size, coalesce(md5,'') FROM files WHERE is_gdoc=0 AND rel_path LIKE 'REVIEWNOW/%'"
    ).fetchall()

    # Pre-seed names of archives already stream-extracted directly into REVIEWNOW/ARCHIVES/
    used_flat_names: set[str] = {"IPTV_Playlist.zip", "symoneural-image-1.0.0-linux-x86_64.tar.gz"}
    used_rescue_names: set[str] = set()

    rescue_groups: dict[tuple[str, int], list[tuple[str, str, str, int, str]]] = defaultdict(list)
    archive_groups: dict[tuple[str, int], list[tuple[str, str, str, int, str]]] = defaultdict(list)

    for rel, name, ext, at, sz, md5 in rn_files:
        sz = int(sz)
        if rel.startswith(("REVIEWNOW/ARCHIVES/", "REVIEWNOW/Kept-Personal-And-Keys/")):
            continue
        if at:
            if should_keep_archive(rel, name, sz, md5, live_md5):
                k = (md5 or f"nomd5:{rel}", sz)
                archive_groups[k].append((rel, name, at, sz, md5))
        else:
            if md5 and md5 in live_md5:
                continue
            subdir = classify_rescue_bucket(rel, name, ext or "", sz)
            if subdir is not None:
                # Special exception: allow playlist.m3u (68.4 MiB) or normal small docs
                k = (md5 or f"nomd5:{rel}", sz)
                rescue_groups[k].append((rel, name, subdir, sz, md5))

    flatten_archive_moves: list[dict[str, Any]] = []
    rescue_moves: list[dict[str, Any]] = []
    moved_sources: set[str] = set()

    for (k, sz), grp in sorted(archive_groups.items(), key=lambda kv: (-kv[0][1], kv[1][0][0])):
        grp.sort(key=lambda r: canonical_preference_key(r[0], r[1]))
        best_rel, best_name, best_at, best_sz, best_md5 = grp[0]
        # Avoid rescuing duplicates across rescue vs archive
        flat = disambiguate_flat_name(best_name, best_rel, used_flat_names)
        flatten_archive_moves.append(
            {
                "kind": "flatten_archive",
                "src": best_rel,
                "dst": f"REVIEWNOW/ARCHIVES/{flat}",
                "size": best_sz,
                "md5": best_md5,
                "archive_type": best_at,
                "dup_copies_dropped": len(grp) - 1,
            }
        )
        moved_sources.add(best_rel)

    for (k, sz), grp in sorted(rescue_groups.items(), key=lambda kv: (-kv[0][1], kv[1][0][0])):
        grp.sort(key=lambda r: canonical_preference_key(r[0], r[1]))
        best_rel, best_name, subdir, best_sz, best_md5 = grp[0]
        dst_rel_sub = disambiguate_rescue_name(best_rel, subdir, used_rescue_names)
        rescue_moves.append(
            {
                "kind": "rescue",
                "src": best_rel,
                "dst": f"REVIEWNOW/Kept-Personal-And-Keys/{dst_rel_sub}",
                "size": best_sz,
                "md5": best_md5,
                "dup_copies_dropped": len(grp) - 1,
            }
        )
        moved_sources.add(best_rel)

    # Now compute level-1 files & level-1 directories under REVIEWNOW/ for DELETENOW
    # Notice ALL files not in moved_sources inside level-1 subdirs remain behind and get moved in O(1) dir moves!
    for op in rescue_moves:
        _, at_chk = classify_archive(Path(op["dst"]).name)
        assert at_chk is None, f"Stray archive inside rescue_moves: {op['dst']}"

    all_top_dirs = {
        f"REVIEWNOW/{rel.split('/')[1]}"
        for rel, *_ in rn_files
        if rel.count("/") >= 2 and not rel.startswith(("REVIEWNOW/ARCHIVES/", "REVIEWNOW/Kept-Personal-And-Keys/"))
    }

    delete_file_moves: list[dict[str, Any]] = []
    level1_dirs: dict[str, list[int]] = {d1: [0, 0] for d1 in sorted(all_top_dirs)}  # [remaining_files, remaining_bytes]
    deleted_total_files = 0
    deleted_total_bytes = 0
    deferred_files = 0
    deferred_bytes = 0

    for rel, name, ext, at, sz, md5 in rn_files:
        sz = int(sz)
        if rel.startswith(("REVIEWNOW/ARCHIVES/", "REVIEWNOW/Kept-Personal-And-Keys/")):
            continue
        if rel in moved_sources:
            continue
        if args.defer_temprestore and rel == "REVIEWNOW/symon-old-temprestore.tar.gz":
            deferred_files += 1
            deferred_bytes += sz
            continue
        parts = rel.split("/")
        if len(parts) == 2:
            delete_file_moves.append(
                {"kind": "delete_file", "src": rel, "dst": f"DELETENOW/{parts[1]}", "size": sz, "md5": md5}
            )
            deleted_total_files += 1
            deleted_total_bytes += sz
        else:
            d1 = f"REVIEWNOW/{parts[1]}"
            level1_dirs[d1][0] += 1
            level1_dirs[d1][1] += sz
            deleted_total_files += 1
            deleted_total_bytes += sz

    delete_dir_moves = [
        {"kind": "delete_dir", "src": d1, "dst": f"DELETENOW/{d1[len('REVIEWNOW/'):]}", "remaining_files": st[0], "remaining_bytes": st[1]}
        for d1, st in sorted(level1_dirs.items(), key=lambda kv: -kv[1][1])
    ]

    kept_arc_bytes = sum(x["size"] for x in flatten_archive_moves)
    kept_rescue_bytes = sum(x["size"] for x in rescue_moves)
    accounted = len(flatten_archive_moves) + len(rescue_moves) + deleted_total_files + deferred_files

    plan = {
        "archives_dir": "REVIEWNOW/ARCHIVES",
        "rescue_dir": "REVIEWNOW/Kept-Personal-And-Keys",
        "rescue_moves": rescue_moves,
        "flatten_archive_moves": flatten_archive_moves,
        "delete_file_moves": delete_file_moves,
        "delete_dir_moves": delete_dir_moves,
        "summary": {
            "total_reviewnow_files_checked": len(rn_files),
            "accounted_files": accounted,
            "flattened_archives_count": len(flatten_archive_moves),
            "flattened_archives_bytes": kept_arc_bytes,
            "rescued_personal_files_count": len(rescue_moves),
            "rescued_personal_bytes": kept_rescue_bytes,
            "deleted_file_ops_count": len(delete_file_moves),
            "deleted_dir_ops_count": len(delete_dir_moves),
            "staged_to_deletenow_files": deleted_total_files,
            "staged_to_deletenow_bytes": deleted_total_bytes,
            "deferred_files": deferred_files,
            "deferred_bytes": deferred_bytes,
        },
    }

    assert accounted == len(rn_files), f"Accounting mismatch: {accounted} != {len(rn_files)}"
    args.out_plan.parent.mkdir(parents=True, exist_ok=True)
    args.out_plan.write_text(json.dumps(plan, indent=2), encoding="utf-8")

    # Markdown review sheet
    lines = [
        "# REVIEWNOW Cleanup, Rescue & Archive Flattening Plan",
        "",
        f"- Accounted files: **{accounted:,} / {len(rn_files):,}** (`100.0%` verified)",
        f"- **Stage A — Rescued unique personal/docs/keys/media -> `REVIEWNOW/Kept-Personal-And-Keys/`:** **{len(rescue_moves):,}** files (`{fmt_bytes(kept_rescue_bytes)}`)",
        f"- **Stage C — Flattened canonical unique archives -> `REVIEWNOW/ARCHIVES/`:** **{len(flatten_archive_moves):,}** files (`{fmt_bytes(kept_arc_bytes)}`) + pre-extracted `IPTV_Playlist.zip` & `symoneural-image-1.0.0-linux-x86_64.tar.gz`",
        f"- **Stage B — Staged to `DELETENOW/`:** **{deleted_total_files:,}** files (`{fmt_bytes(deleted_total_bytes)}`) via {len(delete_file_moves)} root file moves + {len(delete_dir_moves)} O(1) directory moves",
        f"- Deferred (`--defer-temprestore`): {deferred_files} files (`{fmt_bytes(deferred_bytes)}`)",
        "",
        "## Kept Personal/Keys/Media Breakdown (`Kept-Personal-And-Keys/`)",
        "",
        "| Folder | Files | Size |",
        "|---|---:|---:|",
    ]
    sub_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for op in rescue_moves:
        sub = op["dst"][len("REVIEWNOW/Kept-Personal-And-Keys/"):].rsplit("/", 1)[0] if "/" in op["dst"][len("REVIEWNOW/Kept-Personal-And-Keys/"):] else "(root)"
        sub_stats[sub][0] += 1
        sub_stats[sub][1] += op["size"]
    for sub, (n, b) in sorted(sub_stats.items(), key=lambda kv: -kv[1][1])[:30]:
        lines.append(f"| `{sub}` | {n:,} | {fmt_bytes(b)} |")

    lines += ["", "## Top 60 Canonical Flattened Archives -> `REVIEWNOW/ARCHIVES/`", "", "| MiB | Flat Name | Dups Dropped | Original Path |", "|---:|---|---:|---|"]
    for op in flatten_archive_moves[:60]:
        lines.append(f"| {op['size'] / 1048576:.2f} | `{Path(op['dst']).name}` | {op['dup_copies_dropped']} | `{op['src']}` |")

    lines += ["", "## O(1) Whole-Directory Moves -> `DELETENOW/` (Executed ONLY After Evacuating Kept Files)", "", "| Folder | Residual Files | Residual Size |", "|---|---:|---:|"]
    for op in delete_dir_moves:
        lines.append(f"| `{op['src']}` | {op['remaining_files']:,} | {fmt_bytes(op['remaining_bytes'])} |")

    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.out_plan} and {args.out_md}")
    print(json.dumps(plan["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

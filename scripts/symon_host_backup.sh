#!/usr/bin/env bash
# scripts/symon_host_backup.sh
# Creates an online SQLite WAL hot snapshot via backup_hook, verifies SHA-256 + SQLite
# integrity, and mirrors the latest verified snapshot off-NVMe to /MinIO/symon-db-backups/
# on separate disk (/dev/sda1) with strict 0700/0600 permissions.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="${SYMON_STACK_ROOT:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PY="${SYMON_PYTHON}"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PY="/home/google/SymonStack/.venv/bin/python"
else
    PY="$(command -v python3)"
fi
MINIO_MOUNT="${SYMON_MINIO_MOUNT:-/MinIO}"
MINIO_UUID="${SYMON_MINIO_UUID:-08966869-419c-4eae-8075-a4d3a3b55b75}"
MINIO_FSTYPE="${SYMON_MINIO_FSTYPE:-ext4}"
OFFSITE_DIR="${SYMON_OFFSITE_BACKUP_DIR:-${MINIO_MOUNT}/symon-db-backups}"
KEEP_OFFSITE="${SYMON_BACKUP_KEEP_LAST:-12}"

# Fail closed BEFORE mkdir -p so backups never land on the internal root NVMe
# when /MinIO is absent, mismatched, or remounted read-only.
"${PY}" "${SCRIPT_DIR}/verify_mount_identity.py" \
    --mount "${MINIO_MOUNT}" \
    --uuid "${MINIO_UUID}" \
    --fstype "${MINIO_FSTYPE}" \
    --require-dir "${OFFSITE_DIR}" \
    --skip-dir-stat

mkdir -p "${OFFSITE_DIR}"
chmod 700 "${OFFSITE_DIR}"

"${PY}" - <<PY
import json, shutil, sqlite3, sys
from pathlib import Path

sys.path.insert(0, "${STACK_ROOT}")
from engine.api.hooks.backup_hook import get_backup_manager

bm = get_backup_manager()
res = bm.run_backup(label="timer", sync_minio=False)
snap_id = res["snapshot_id"]
src_dir = bm.backup_dir / snap_id

offsite_root = Path("${OFFSITE_DIR}")
dst_dir = offsite_root / snap_id
dst_dir.mkdir(parents=True, exist_ok=True)
dst_dir.chmod(0o700)

for f in src_dir.iterdir():
    if f.is_file():
        tgt = dst_dir / f.name
        shutil.copy2(f, tgt)
        tgt.chmod(0o600)
        if tgt.suffix == ".sqlite3":
            with sqlite3.connect(str(tgt)) as con:
                chk = con.execute("PRAGMA quick_check").fetchone()
                assert chk and chk[0] == "ok", f"Integrity check failed for {tgt}: {chk}"

snaps = sorted([p for p in offsite_root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
for old in snaps[${KEEP_OFFSITE}:]:
    shutil.rmtree(old, ignore_errors=True)

print(json.dumps({
    "ok": True,
    "snapshot_id": snap_id,
    "database_count": res.get("database_count"),
    "offsite_dir": str(dst_dir),
    "retained_snapshots": min(len(snaps), ${KEEP_OFFSITE}),
}))
PY

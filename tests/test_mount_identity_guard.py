"""Disposable-fixture unit & CLI tests for fail-closed mount-identity guard.

Covers both storage writers (minio.service -> /MinIO/minio-data and
symon-backup.service -> /MinIO/symon-db-backups) against:
  1. Absent mount (mount point falls back to root /)
  2. Wrong mount (UUID mismatch and fstype mismatch)
  3. Read-only mount (both VFS ro and superblock ro)
  4. Symlink escape / missing required subdirectory / outside mount prefix
  5. Valid read-write mount matching expected UUID and fstype
  6. symon_host_backup.sh aborts BEFORE mkdir -p on absent/wrong/RO mount
  7. Read-only smoke check against live /proc/self/mountinfo if /MinIO is mounted
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.mount_guard import (  # noqa: E402
    DEFAULT_MINIO_FSTYPE,
    DEFAULT_MINIO_MOUNT,
    DEFAULT_MINIO_UUID,
    EXIT_MOUNT_ABSENT,
    EXIT_MOUNT_IDENTITY_MISMATCH,
    EXIT_MOUNT_READONLY,
    EXIT_OK,
    EXIT_REQUIRED_DIR_INVALID,
    verify_mount_identity,
)

VERIFY_CLI = REPO_ROOT / "scripts" / "verify_mount_identity.py"
BACKUP_SH = REPO_ROOT / "scripts" / "symon_host_backup.sh"


def _write_mountinfo(path: Path, extra_lines: list[str]) -> Path:
    lines = [
        "32 2 259:2 / / rw,noatime shared:1 - ext4 /dev/nvme0n1p2 rw",
        "52 32 259:3 / /home rw,noatime shared:23 - ext4 /dev/nvme0n1p3 rw",
        *extra_lines,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class TestMountIdentityGuard(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="symon_mount_guard_")
        self.tmp = Path(self._td.name)
        self.fake_mount = self.tmp / "MinIO"
        self.fake_mount.mkdir(parents=True)
        self.minio_data = self.fake_mount / "minio-data"
        self.minio_data.mkdir()
        self.backup_dir = self.fake_mount / "symon-db-backups"
        self.backup_dir.mkdir()
        self.mountinfo = self.tmp / "mountinfo"
        self.expected_uuid = DEFAULT_MINIO_UUID

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_absent_mount_fails_closed(self) -> None:
        _write_mountinfo(self.mountinfo, [])
        res = verify_mount_identity(
            self.fake_mount,
            expected_uuid=self.expected_uuid,
            expected_fstype="ext4",
            require_dir=self.minio_data,
            mountinfo_path=self.mountinfo,
            uuid_resolver=lambda _s, _m: self.expected_uuid,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, EXIT_MOUNT_ABSENT)
        self.assertIn("mount_absent", res.reason)

    def test_wrong_uuid_fails_closed(self) -> None:
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev shared:30 - ext4 /dev/sdb1 rw"],
        )
        res = verify_mount_identity(
            self.fake_mount,
            expected_uuid=self.expected_uuid,
            expected_fstype="ext4",
            require_dir=self.minio_data,
            mountinfo_path=self.mountinfo,
            uuid_resolver=lambda _s, _m: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, EXIT_MOUNT_IDENTITY_MISMATCH)
        self.assertIn("uuid_mismatch", res.reason)

    def test_wrong_fstype_fails_closed(self) -> None:
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev shared:30 - vfat /dev/sda1 rw"],
        )
        res = verify_mount_identity(
            self.fake_mount,
            expected_uuid=self.expected_uuid,
            expected_fstype="ext4",
            require_dir=self.minio_data,
            mountinfo_path=self.mountinfo,
            uuid_resolver=lambda _s, _m: self.expected_uuid,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, EXIT_MOUNT_IDENTITY_MISMATCH)
        self.assertIn("fstype_mismatch", res.reason)

    def test_readonly_vfs_or_superblock_fails_closed(self) -> None:
        for line in (
            f"58 32 8:1 / {self.fake_mount} ro,nosuid,nodev shared:30 - ext4 /dev/sda1 rw",
            f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev shared:30 - ext4 /dev/sda1 ro,errors=remount-ro",
        ):
            _write_mountinfo(self.mountinfo, [line])
            res = verify_mount_identity(
                self.fake_mount,
                expected_uuid=self.expected_uuid,
                expected_fstype="ext4",
                require_dir=self.backup_dir,
                mountinfo_path=self.mountinfo,
                uuid_resolver=lambda _s, _m: self.expected_uuid,
            )
            self.assertFalse(res.ok)
            self.assertEqual(res.exit_code, EXIT_MOUNT_READONLY)
            self.assertIn("mount_readonly", res.reason)

    def test_symlink_escape_and_missing_dir_fail_closed(self) -> None:
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev shared:30 - ext4 /dev/sda1 rw"],
        )
        outside = self.tmp / "outside_root"
        outside.mkdir()
        escaped = self.fake_mount / "escaped-dir"
        escaped.symlink_to(outside)

        res_esc = verify_mount_identity(
            self.fake_mount,
            expected_uuid=self.expected_uuid,
            expected_fstype="ext4",
            require_dir=escaped,
            mountinfo_path=self.mountinfo,
            uuid_resolver=lambda _s, _m: self.expected_uuid,
        )
        self.assertFalse(res_esc.ok)
        self.assertEqual(res_esc.exit_code, EXIT_REQUIRED_DIR_INVALID)

        res_missing = verify_mount_identity(
            self.fake_mount,
            expected_uuid=self.expected_uuid,
            expected_fstype="ext4",
            require_dir=self.fake_mount / "does-not-exist",
            mountinfo_path=self.mountinfo,
            uuid_resolver=lambda _s, _m: self.expected_uuid,
        )
        self.assertFalse(res_missing.ok)
        self.assertEqual(res_missing.exit_code, EXIT_REQUIRED_DIR_INVALID)

    def test_valid_mount_passes_for_both_writers(self) -> None:
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev,relatime shared:30 - ext4 /dev/sda1 rw"],
        )
        for req_dir in (self.minio_data, self.backup_dir):
            res = verify_mount_identity(
                self.fake_mount,
                expected_uuid=self.expected_uuid,
                expected_fstype="ext4",
                require_dir=req_dir,
                mountinfo_path=self.mountinfo,
                uuid_resolver=lambda _s, _m: self.expected_uuid,
            )
            self.assertTrue(res.ok, res.reason)
            self.assertEqual(res.exit_code, EXIT_OK)
            self.assertTrue(res.rw)
            self.assertTrue(res.required_dir_ok)

    def test_cli_fixture_matrix_and_backup_script_refuses_mkdir_when_unmounted(self) -> None:
        # 1. CLI valid fixture
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {self.fake_mount} rw,nosuid,nodev shared:30 - ext4 /dev/sda1 rw"],
        )
        ok_proc = subprocess.run(
            [
                sys.executable,
                str(VERIFY_CLI),
                "--mount", str(self.fake_mount),
                "--uuid", self.expected_uuid,
                "--fstype", "ext4",
                "--require-dir", str(self.minio_data),
                "--mountinfo", str(self.mountinfo),
                "--uuid-map-json", json.dumps({"/dev/sda1": self.expected_uuid}),
            ],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(ok_proc.returncode, EXIT_OK, ok_proc.stdout + ok_proc.stderr)
        self.assertTrue(json.loads(ok_proc.stdout)["ok"])

        # 2. Backup script MUST fail closed BEFORE mkdir -p on absent mount
        _write_mountinfo(self.mountinfo, [])
        unmounted_target = self.tmp / "unmounted_minio" / "symon-db-backups"
        env = os.environ.copy()
        env.update({
            "SYMON_STACK_ROOT": str(REPO_ROOT),
            "SYMON_PYTHON": sys.executable,
            "SYMON_MINIO_MOUNT": str(self.tmp / "unmounted_minio"),
            "SYMON_MINIO_UUID": self.expected_uuid,
            "SYMON_MINIO_FSTYPE": "ext4",
            "SYMON_OFFSITE_BACKUP_DIR": str(unmounted_target),
            "SYMON_MOUNTINFO_PATH": str(self.mountinfo),
            "SYMON_UUID_MAP_JSON": json.dumps({"/dev/sda1": self.expected_uuid}),
        })
        sh_proc = subprocess.run(
            ["/usr/bin/bash", str(BACKUP_SH)],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(sh_proc.returncode, EXIT_MOUNT_ABSENT, sh_proc.stdout + sh_proc.stderr)
        self.assertFalse(unmounted_target.exists(), "symon_host_backup.sh created directory despite absent mount!")
        self.assertFalse((self.tmp / "unmounted_minio").exists())

        # 3. Backup script MUST also fail closed on read-only mount
        ro_mount = self.tmp / "ro_minio"
        ro_target = ro_mount / "symon-db-backups"
        _write_mountinfo(
            self.mountinfo,
            [f"58 32 8:1 / {ro_mount} rw,nosuid,nodev shared:30 - ext4 /dev/sda1 ro"],
        )
        env["SYMON_MINIO_MOUNT"] = str(ro_mount)
        env["SYMON_OFFSITE_BACKUP_DIR"] = str(ro_target)
        sh_ro = subprocess.run(
            ["/usr/bin/bash", str(BACKUP_SH)],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(sh_ro.returncode, EXIT_MOUNT_READONLY, sh_ro.stdout + sh_ro.stderr)
        self.assertFalse(ro_target.exists(), "symon_host_backup.sh created directory on RO mount!")

    def test_live_readonly_mountinfo_check_when_mounted(self) -> None:
        """Pure read-only verification against real /proc/self/mountinfo (zero writes)."""
        if not os.path.ismount(DEFAULT_MINIO_MOUNT):
            self.skipTest("/MinIO is not currently mounted on host")
        for req_dir in ("/MinIO/minio-data", "/MinIO/symon-db-backups"):
            res = verify_mount_identity(
                DEFAULT_MINIO_MOUNT,
                expected_uuid=DEFAULT_MINIO_UUID,
                expected_fstype=DEFAULT_MINIO_FSTYPE,
                require_dir=req_dir,
            )
            self.assertTrue(res.ok, f"Live mount check failed unexpectedly: {res}")
            self.assertEqual(res.actual_uuid, DEFAULT_MINIO_UUID)


if __name__ == "__main__":
    unittest.main()

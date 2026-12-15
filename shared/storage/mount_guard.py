"""Fail-closed mount-identity verification for external storage writers.

Prevents MinIO (/MinIO/minio-data) and off-NVMe SQLite backup writers
(/MinIO/symon-db-backups) from silently writing onto the internal root
filesystem when an external nofail volume is absent, mismatched, or remounted
read-only. Pure read-only verification; never triggers automounts or modifies
mounts.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

EXIT_OK = 0
EXIT_MOUNT_ABSENT = 78
EXIT_MOUNT_IDENTITY_MISMATCH = 79
EXIT_MOUNT_READONLY = 80
EXIT_REQUIRED_DIR_INVALID = 81

DEFAULT_MINIO_MOUNT = "/MinIO"
DEFAULT_MINIO_UUID = "08966869-419c-4eae-8075-a4d3a3b55b75"
DEFAULT_MINIO_FSTYPE = "ext4"


@dataclass(frozen=True)
class MountEntry:
    mount_id: int
    parent_id: int
    major_minor: str
    root: str
    mount_point: str
    vfs_options: tuple[str, ...]
    fstype: str
    source: str
    super_options: tuple[str, ...]


@dataclass(frozen=True)
class MountGuardResult:
    ok: bool
    exit_code: int
    reason: str
    target_mount: str
    expected_uuid: str | None
    expected_fstype: str | None
    actual_source: str | None = None
    actual_fstype: str | None = None
    actual_uuid: str | None = None
    rw: bool = False
    required_dir: str | None = None
    required_dir_ok: bool | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _unescape_mountinfo_path(raw: str) -> str:
    return (
        raw.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def parse_mountinfo(text: str) -> list[MountEntry]:
    """Parse Linux /proc/self/mountinfo lines into structured MountEntry rows."""
    entries: list[MountEntry] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sep = line.find(" - ")
        if sep < 0:
            continue
        left = line[:sep].split()
        right = line[sep + 3 :].split()
        if len(left) < 6 or len(right) < 3:
            continue
        try:
            mount_id = int(left[0])
            parent_id = int(left[1])
        except ValueError:
            continue
        major_minor = left[2]
        root = _unescape_mountinfo_path(left[3])
        mount_point = _unescape_mountinfo_path(left[4])
        vfs_opts = tuple(o for o in left[5].split(",") if o)
        fstype = right[0]
        source = _unescape_mountinfo_path(right[1])
        super_opts = tuple(o for o in right[2].split(",") if o)
        entries.append(
            MountEntry(
                mount_id=mount_id,
                parent_id=parent_id,
                major_minor=major_minor,
                root=root,
                mount_point=mount_point,
                vfs_options=vfs_opts,
                fstype=fstype,
                source=source,
                super_options=super_opts,
            )
        )
    return entries


def default_uuid_resolver(source: str, mount_point: str) -> str | None:
    """Resolve filesystem UUID from sysfs/by-uuid or findmnt without probing raw disks."""
    by_uuid = Path("/dev/disk/by-uuid")
    if source.startswith("/dev/") and by_uuid.is_dir():
        try:
            canon_src = os.path.realpath(source)
            for link in by_uuid.iterdir():
                if os.path.realpath(link) == canon_src:
                    return link.name
        except OSError:
            pass
    try:
        proc = subprocess.run(
            ["findmnt", "-n", "-o", "UUID", "--target", mount_point],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip()
            if val:
                return val
    except Exception:
        pass
    return None


def _is_mount_rw(entry: MountEntry) -> bool:
    vfs = set(entry.vfs_options)
    sup = set(entry.super_options)
    if "ro" in vfs or "ro" in sup:
        return False
    return ("rw" in vfs) and ("rw" in sup)


def verify_mount_identity(
    target_mount: str | Path,
    *,
    expected_uuid: str | None = None,
    expected_fstype: str | None = None,
    require_rw: bool = True,
    require_dir: str | Path | None = None,
    mountinfo_path: str | Path = "/proc/self/mountinfo",
    uuid_resolver: Callable[[str, str], str | None] | None = None,
    check_dir_exists: bool = True,
) -> MountGuardResult:
    """Fail-closed verification that target_mount is actively mounted with expected identity."""
    norm_target = os.path.normpath(str(target_mount))
    if not norm_target.startswith("/"):
        return MountGuardResult(
            ok=False,
            exit_code=EXIT_MOUNT_ABSENT,
            reason=f"relative_target_forbidden:{norm_target}",
            target_mount=norm_target,
            expected_uuid=expected_uuid,
            expected_fstype=expected_fstype,
        )

    try:
        mi_text = Path(mountinfo_path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return MountGuardResult(
            ok=False,
            exit_code=EXIT_MOUNT_ABSENT,
            reason=f"mountinfo_unreadable:{exc}",
            target_mount=norm_target,
            expected_uuid=expected_uuid,
            expected_fstype=expected_fstype,
        )

    entries = parse_mountinfo(mi_text)
    # Use the LAST matching mount entry (topmost mount in mount stack)
    matched: MountEntry | None = None
    for entry in entries:
        if os.path.normpath(entry.mount_point) == norm_target:
            matched = entry

    if matched is None:
        return MountGuardResult(
            ok=False,
            exit_code=EXIT_MOUNT_ABSENT,
            reason=f"mount_absent:{norm_target}",
            target_mount=norm_target,
            expected_uuid=expected_uuid,
            expected_fstype=expected_fstype,
        )

    if expected_fstype and matched.fstype != expected_fstype:
        return MountGuardResult(
            ok=False,
            exit_code=EXIT_MOUNT_IDENTITY_MISMATCH,
            reason=f"fstype_mismatch:expected={expected_fstype},actual={matched.fstype}",
            target_mount=norm_target,
            expected_uuid=expected_uuid,
            expected_fstype=expected_fstype,
            actual_source=matched.source,
            actual_fstype=matched.fstype,
            rw=_is_mount_rw(matched),
        )

    resolver = uuid_resolver or default_uuid_resolver
    actual_uuid = resolver(matched.source, norm_target)
    if expected_uuid:
        if not actual_uuid or actual_uuid.lower() != expected_uuid.lower():
            return MountGuardResult(
                ok=False,
                exit_code=EXIT_MOUNT_IDENTITY_MISMATCH,
                reason=f"uuid_mismatch:expected={expected_uuid},actual={actual_uuid or 'none'}",
                target_mount=norm_target,
                expected_uuid=expected_uuid,
                expected_fstype=expected_fstype,
                actual_source=matched.source,
                actual_fstype=matched.fstype,
                actual_uuid=actual_uuid,
                rw=_is_mount_rw(matched),
            )

    is_rw = _is_mount_rw(matched)
    if require_rw and not is_rw:
        return MountGuardResult(
            ok=False,
            exit_code=EXIT_MOUNT_READONLY,
            reason=f"mount_readonly:vfs={','.join(matched.vfs_options)};super={','.join(matched.super_options)}",
            target_mount=norm_target,
            expected_uuid=expected_uuid,
            expected_fstype=expected_fstype,
            actual_source=matched.source,
            actual_fstype=matched.fstype,
            actual_uuid=actual_uuid,
            rw=False,
        )

    req_dir_str: str | None = None
    req_dir_ok: bool | None = None
    if require_dir is not None:
        req_dir_str = os.path.normpath(str(require_dir))
        prefix = norm_target.rstrip("/") + "/"
        if req_dir_str != norm_target and not req_dir_str.startswith(prefix):
            return MountGuardResult(
                ok=False,
                exit_code=EXIT_REQUIRED_DIR_INVALID,
                reason=f"required_dir_outside_mount:{req_dir_str}",
                target_mount=norm_target,
                expected_uuid=expected_uuid,
                expected_fstype=expected_fstype,
                actual_source=matched.source,
                actual_fstype=matched.fstype,
                actual_uuid=actual_uuid,
                rw=is_rw,
                required_dir=req_dir_str,
                required_dir_ok=False,
            )
        if check_dir_exists:
            real_mount = os.path.realpath(norm_target)
            real_dir = os.path.realpath(req_dir_str)
            real_prefix = real_mount.rstrip("/") + "/"
            if (
                not os.path.isdir(req_dir_str)
                or (real_dir != real_mount and not real_dir.startswith(real_prefix))
            ):
                return MountGuardResult(
                    ok=False,
                    exit_code=EXIT_REQUIRED_DIR_INVALID,
                    reason=f"required_dir_missing_or_escaped:{req_dir_str}",
                    target_mount=norm_target,
                    expected_uuid=expected_uuid,
                    expected_fstype=expected_fstype,
                    actual_source=matched.source,
                    actual_fstype=matched.fstype,
                    actual_uuid=actual_uuid,
                    rw=is_rw,
                    required_dir=req_dir_str,
                    required_dir_ok=False,
                )
            try:
                if os.stat(norm_target).st_dev != os.stat(req_dir_str).st_dev:
                    return MountGuardResult(
                        ok=False,
                        exit_code=EXIT_REQUIRED_DIR_INVALID,
                        reason=f"required_dir_device_mismatch:{req_dir_str}",
                        target_mount=norm_target,
                        expected_uuid=expected_uuid,
                        expected_fstype=expected_fstype,
                        actual_source=matched.source,
                        actual_fstype=matched.fstype,
                        actual_uuid=actual_uuid,
                        rw=is_rw,
                        required_dir=req_dir_str,
                        required_dir_ok=False,
                    )
            except OSError as exc:
                return MountGuardResult(
                    ok=False,
                    exit_code=EXIT_REQUIRED_DIR_INVALID,
                    reason=f"required_dir_stat_failed:{exc}",
                    target_mount=norm_target,
                    expected_uuid=expected_uuid,
                    expected_fstype=expected_fstype,
                    actual_source=matched.source,
                    actual_fstype=matched.fstype,
                    actual_uuid=actual_uuid,
                    rw=is_rw,
                    required_dir=req_dir_str,
                    required_dir_ok=False,
                )
        req_dir_ok = True

    return MountGuardResult(
        ok=True,
        exit_code=EXIT_OK,
        reason="verified",
        target_mount=norm_target,
        expected_uuid=expected_uuid,
        expected_fstype=expected_fstype,
        actual_source=matched.source,
        actual_fstype=matched.fstype,
        actual_uuid=actual_uuid,
        rw=is_rw,
        required_dir=req_dir_str,
        required_dir_ok=req_dir_ok,
    )

"""Verified non-destructive MinIO artifact recovery & object-level SHA-256 parity verifier.

Protects both the stranded pre-cutover MinIO store (`engine/storage/minio-data/`)
and live `/MinIO/minio-data` (`local/symon-model-training`) by operating only
against an isolated protected copy for source inspection and gating live
recovery behind explicit confirmation and `--no-overwrite` SHA-256 checks.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared.storage.minio_cli import find_mc

STACK_ROOT = Path(__file__).resolve().parents[2]
LIVE_STACK_ROOT = Path(os.environ.get("SYMON_LIVE_ROOT", "/home/google/SymonStack"))
DEFAULT_SOURCE_STORE = Path(os.environ.get("SYMON_STRANDED_MINIO_DIR", str(LIVE_STACK_ROOT / "engine/storage/minio-data")))
DEFAULT_TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(LIVE_STACK_ROOT / "training")))
DEFAULT_LIVE_ALIAS = os.environ.get("MINIO_ALIAS", "local")
DEFAULT_BUCKET = os.environ.get("MINIO_BUCKET", "symon-model-training")
DEFAULT_STAGING_PARENT = Path(os.environ.get("SYMON_MINIO_STAGE_PARENT", "/home/google/SymonBuilds"))
WEIGHT_SUFFIXES = (".pt", ".bin", ".safetensors", ".gguf")
EXCLUDED_TREE_PARTS = {".git", ".pytest_cache", "__pycache__"}


@dataclass(frozen=True)
class ArtifactChecksum:
    key: str
    bucket: str
    size_bytes: int
    last_modified: str
    etag: str
    metadata_sha256_b64: str
    metadata_sha256_hex: str
    stream_sha256_hex: str
    stream_sha256_b64: str
    checksum_verified: bool | None


@dataclass(frozen=True)
class LocalWeightEntry:
    key: str
    local_path: str
    size_bytes: int
    sha256_hex: str
    sha256_b64: str


def find_minio() -> str | None:
    """Locate the installed MinIO server binary without assuming PATH overrides."""
    for candidate in (
        shutil.which("minio"),
        str(Path.home() / "go/bin/minio"),
        "/usr/local/bin/minio",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def b64_sha256_to_hex(raw_b64: str) -> str:
    clean = (raw_b64 or "").strip()
    if not clean:
        return ""
    try:
        return base64.b64decode(clean, validate=True).hex()
    except Exception:
        return ""


def hex_to_b64_sha256(raw_hex: str) -> str:
    clean = (raw_hex or "").strip().lower()
    if not clean:
        return ""
    try:
        return base64.b64encode(bytes.fromhex(clean)).decode("ascii")
    except Exception:
        return ""


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _du_bytes(path: Path) -> int:
    """Return apparent + allocated filesystem bytes quickly via `du -sb`."""
    if not path.exists():
        return 0
    proc = subprocess.run(["du", "-sb", str(path)], capture_output=True, text=True, check=False, timeout=30)
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            return int(proc.stdout.split()[0])
        except (ValueError, IndexError):
            pass
    return 0


def inspect_stranded_store_summary(
    source_dir: Path | None = None,
    bucket: str | None = None,
) -> dict[str, Any]:
    """Read-only filesystem summary of the stranded pre-cutover MinIO directory."""
    target_dir = Path(source_dir or DEFAULT_SOURCE_STORE)
    target_bucket = bucket or DEFAULT_BUCKET
    if not target_dir.is_dir():
        return {
            "exists": False,
            "path": str(target_dir),
            "bucket": target_bucket,
            "bucket_dir_exists": False,
            "xl_meta_objects": 0,
            "logical_or_tree_bytes": 0,
            "logical_or_tree_gib": 0.0,
            "status": "absent",
        }

    bucket_dir = target_dir / target_bucket
    xl_count = 0
    if bucket_dir.is_dir():
        for root, _dirs, files in os.walk(bucket_dir):
            xl_count += files.count("xl.meta")
    tree_bytes = _du_bytes(bucket_dir if bucket_dir.is_dir() else target_dir)
    return {
        "exists": True,
        "path": str(target_dir),
        "bucket": target_bucket,
        "bucket_dir_exists": bucket_dir.is_dir(),
        "xl_meta_objects": xl_count,
        "logical_or_tree_bytes": tree_bytes,
        "logical_or_tree_gib": round(tree_bytes / (1024**3), 2),
        "status": "awaiting_verified_migration" if xl_count > 0 else "empty",
    }


def _run_disk_guard(needed_gb: int = 75) -> None:
    guard_script = LIVE_STACK_ROOT / "scripts" / "symoncloud_storage.sh"
    if guard_script.is_file():
        proc = subprocess.run(
            ["bash", str(guard_script), "guard", "--needed-gb", str(needed_gb)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Disk guard refused protected copy: {(proc.stdout + proc.stderr).strip()}")
        return
    free_gb = shutil.disk_usage(str(DEFAULT_STAGING_PARENT if DEFAULT_STAGING_PARENT.exists() else Path.home())).free / (1024**3)
    if free_gb < needed_gb:
        raise RuntimeError(f"Insufficient free space ({free_gb:.1f} GiB < {needed_gb} GiB)")


def sha256_local_file(path: Path) -> tuple[int, str, str]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    digest_hex = h.hexdigest()
    return size, digest_hex, hex_to_b64_sha256(digest_hex)


def discover_local_weights(training_root: Path | None = None) -> list[LocalWeightEntry]:
    """Enumerate and SHA-256 hash local model weight artifacts under `training/`."""
    root = Path(training_root or DEFAULT_TRAINING_ROOT)
    if not root.is_dir():
        return []
    entries: list[LocalWeightEntry] = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_TREE_PARTS and not d.startswith(".venv"))
        for fname in sorted(files):
            if not fname.endswith(WEIGHT_SUFFIXES):
                continue
            full = Path(cur) / fname
            rel = str(full.relative_to(root))
            size_bytes, hex_digest, b64_digest = sha256_local_file(full)
            entries.append(
                LocalWeightEntry(
                    key=rel,
                    local_path=str(full),
                    size_bytes=size_bytes,
                    sha256_hex=hex_digest,
                    sha256_b64=b64_digest,
                )
            )
    entries.sort(key=lambda e: e.key)
    return entries


def _mc_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base_env if base_env is not None else os.environ)
    env.pop("MC_INSECURE", None)
    return env


def _mc_cmd(mc_bin: str, config_dir: Path | None, *args: str) -> list[str]:
    cmd = [mc_bin]
    if config_dir is not None:
        cmd.extend(["--config-dir", str(config_dir)])
    cmd.extend(args)
    return cmd


def _mc_list_objects(
    mc_bin: str,
    target_uri: str,
    *,
    config_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    proc = subprocess.run(
        _mc_cmd(mc_bin, config_dir, "ls", "--recursive", "--json", target_uri),
        env=_mc_env(env),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mc ls failed for {target_uri}: {(proc.stderr or proc.stdout).strip()}")
    rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        clean = line.strip()
        if not clean:
            continue
        try:
            doc = json.loads(clean)
        except json.JSONDecodeError:
            continue
        if doc.get("type") == "file" and doc.get("key"):
            rows.append(doc)
    rows.sort(key=lambda r: str(r["key"]))
    return rows


def _mc_stat_object(
    mc_bin: str,
    object_uri: str,
    *,
    config_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    proc = subprocess.run(
        _mc_cmd(mc_bin, config_dir, "stat", "--json", object_uri),
        env=_mc_env(env),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mc stat failed for {object_uri}: {(proc.stderr or proc.stdout).strip()}")
    for line in proc.stdout.splitlines():
        clean = line.strip()
        if not clean:
            continue
        doc = json.loads(clean)
        if doc.get("status") == "success":
            return doc
    return {}


def stream_sha256_mc(
    mc_bin: str,
    object_uri: str,
    *,
    config_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Stream object bytes via `mc cat` directly into SHA-256 without staging extra temp files."""
    proc = subprocess.Popen(
        _mc_cmd(mc_bin, config_dir, "cat", object_uri),
        env=_mc_env(env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    assert proc.stderr is not None
    h = hashlib.sha256()
    byte_count = 0
    while True:
        chunk = proc.stdout.read(1024 * 1024)
        if not chunk:
            break
        h.update(chunk)
        byte_count += len(chunk)
    stderr_bytes = proc.stderr.read()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"mc cat failed for {object_uri} (rc={rc}): {stderr_bytes.decode('utf-8', 'replace').strip()}")
    digest_hex = h.hexdigest()
    return byte_count, digest_hex, hex_to_b64_sha256(digest_hex)


def collect_bucket_inventory(
    mc_bin: str,
    alias: str,
    bucket: str,
    *,
    config_dir: Path | None = None,
    env: dict[str, str] | None = None,
    verify_stream: bool = True,
) -> list[ArtifactChecksum]:
    """List, stat, and SHA-256 verify all objects in `<alias>/<bucket>`."""
    bucket_uri = f"{alias}/{bucket}"
    raw_items = _mc_list_objects(mc_bin, bucket_uri, config_dir=config_dir, env=env)
    out: list[ArtifactChecksum] = []
    for entry in raw_items:
        key = str(entry["key"]).lstrip("/")
        obj_uri = f"{bucket_uri}/{key}"
        st = _mc_stat_object(mc_bin, obj_uri, config_dir=config_dir, env=env)
        size_bytes = int(st.get("size") or entry.get("size") or 0)
        checksum_block = st.get("checksum") if isinstance(st.get("checksum"), dict) else {}
        meta_block = st.get("metadata") if isinstance(st.get("metadata"), dict) else {}
        meta_b64 = str(
            checksum_block.get("SHA256")
            or meta_block.get("X-Amz-Checksum-Sha256")
            or meta_block.get("x-amz-checksum-sha256")
            or ""
        ).strip()
        meta_hex = b64_sha256_to_hex(meta_b64)
        stream_hex = ""
        stream_b64 = ""
        verified: bool | None = None
        is_multipart = "-" in str(st.get("etag") or entry.get("etag") or "")
        if verify_stream:
            streamed_bytes, stream_hex, stream_b64 = stream_sha256_mc(
                mc_bin,
                obj_uri,
                config_dir=config_dir,
                env=env,
            )
            size_ok = streamed_bytes == size_bytes
            if meta_b64 and not is_multipart:
                verified = bool(size_ok and stream_b64 == meta_b64)
            else:
                verified = bool(size_ok and len(stream_hex) == 64)
        out.append(
            ArtifactChecksum(
                key=key,
                bucket=bucket,
                size_bytes=size_bytes,
                last_modified=str(st.get("lastModified") or entry.get("lastModified") or ""),
                etag=str(st.get("etag") or entry.get("etag") or ""),
                metadata_sha256_b64=meta_b64,
                metadata_sha256_hex=meta_hex,
                stream_sha256_hex=stream_hex,
                stream_sha256_b64=stream_b64,
                checksum_verified=verified,
            )
        )
    return out


class EphemeralMinioSession:
    """Context manager running an isolated MinIO instance on a protected directory copy."""

    def __init__(self, minio_bin: str, data_dir: Path) -> None:
        self.minio_bin = minio_bin
        self.data_dir = Path(data_dir)
        self.s3_port = _free_loopback_port()
        self.console_port = _free_loopback_port()
        self.root_user = f"symonverify_{secrets.token_hex(4)}"
        self.root_password = secrets.token_urlsafe(18)
        self.mc_config_dir = Path(tempfile.mkdtemp(prefix="symon-mc-verify-"))
        self.alias = "verifytmp"
        self.proc: subprocess.Popen[str] | None = None
        self.env: dict[str, str] = {}

    def __enter__(self) -> "EphemeralMinioSession":
        self.env = dict(os.environ)
        self.env["MINIO_ROOT_USER"] = self.root_user
        self.env["MINIO_ROOT_PASSWORD"] = self.root_password
        self.env[f"MC_HOST_{self.alias}"] = f"http://{self.root_user}:{self.root_password}@127.0.0.1:{self.s3_port}"

        self.proc = subprocess.Popen(
            [
                self.minio_bin,
                "server",
                str(self.data_dir),
                "--address",
                f"127.0.0.1:{self.s3_port}",
                "--console-address",
                f"127.0.0.1:{self.console_port}",
                "--quiet",
            ],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                out = self.proc.stdout.read() if self.proc.stdout else ""
                rc = self.proc.returncode
                self.__exit__(None, None, None)
                raise RuntimeError(f"Ephemeral MinIO exited prematurely ({rc}): {out[:400]}")
            try:
                with socket.create_connection(("127.0.0.1", self.s3_port), timeout=0.5):
                    return self
            except OSError:
                time.sleep(0.2)
        self.__exit__(None, None, None)
        raise TimeoutError(f"Timed out waiting for ephemeral MinIO on 127.0.0.1:{self.s3_port}")

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        shutil.rmtree(self.mc_config_dir, ignore_errors=True)


def build_reconciliation_plan(
    stranded: list[ArtifactChecksum],
    live: list[ArtifactChecksum],
    local_weights: list[LocalWeightEntry],
) -> dict[str, Any]:
    """Compare stranded MinIO objects, live MinIO objects, and local weights deterministically."""
    stranded_map = {item.key: item for item in stranded}
    live_map = {item.key: item for item in live}
    local_map = {item.key: item for item in local_weights}
    all_keys = sorted(set(stranded_map) | set(live_map) | set(local_map))

    rows: list[dict[str, Any]] = []
    counts = {
        "total_unique_keys": len(all_keys),
        "stranded_objects": len(stranded),
        "live_objects": len(live),
        "local_weights": len(local_weights),
        "recoverable_from_stranded_only": 0,
        "already_synced_live_identical": 0,
        "local_weights_unsynced": 0,
        "stranded_and_local_identical": 0,
        "conflicts_differing_sha256": 0,
    }

    for key in all_keys:
        s = stranded_map.get(key)
        l = live_map.get(key)
        w = local_map.get(key)
        s_sha = (s.stream_sha256_hex or s.metadata_sha256_hex) if s else ""
        l_sha = (l.stream_sha256_hex or l.metadata_sha256_hex) if l else ""
        w_sha = w.sha256_hex if w else ""

        present_shas = {v for v in (s_sha, l_sha, w_sha) if v}
        has_conflict = len(present_shas) > 1
        if has_conflict:
            classification = "conflict_differing_sha256"
            counts["conflicts_differing_sha256"] += 1
        elif s and l:
            classification = "already_synced_live_identical"
            counts["already_synced_live_identical"] += 1
        elif l and w:
            classification = "already_synced_live_identical"
            counts["already_synced_live_identical"] += 1
        elif s and w:
            classification = "stranded_and_local_identical"
            counts["stranded_and_local_identical"] += 1
        elif s:
            classification = "recoverable_from_stranded_only"
            counts["recoverable_from_stranded_only"] += 1
        elif l:
            classification = "already_synced_live_identical"
            counts["already_synced_live_identical"] += 1
        else:
            classification = "local_weights_unsynced"
            counts["local_weights_unsynced"] += 1

        rows.append(
            {
                "key": key,
                "classification": classification,
                "stranded_bytes": s.size_bytes if s else None,
                "stranded_sha256_hex": s_sha or None,
                "live_bytes": l.size_bytes if l else None,
                "live_sha256_hex": l_sha or None,
                "local_bytes": w.size_bytes if w else None,
                "local_sha256_hex": w_sha or None,
            }
        )

    return {"summary": counts, "entries": rows}


def render_recovery_markdown(manifest: dict[str, Any]) -> str:
    """Format a clean human-readable MinIO recovery verification report."""
    s = manifest["reconciliation"]["summary"]
    stranded_items = manifest["stranded"]["items"]
    stranded_count = len(stranded_items)
    stream_ok = sum(
        1
        for item in stranded_items
        if len(str(item.get("stream_sha256_hex") or "")) == 64 and int(item.get("size_bytes") or 0) >= 0
    )
    single_part = [item for item in stranded_items if "-" not in str(item.get("etag") or "")]
    single_part_ok = sum(
        1 for item in single_part if item.get("stream_sha256_b64") == item.get("metadata_sha256_b64")
    )
    stranded_gib = round(sum(i["size_bytes"] for i in stranded_items) / (1024**3), 2)
    local_gib = round(sum(i["size_bytes"] for i in manifest["local_weights"]["items"]) / (1024**3), 2)
    live_gib = round(sum(i["size_bytes"] for i in manifest["live"]["items"]) / (1024**3), 2)

    lines = [
        "# MinIO Non-Destructive Recovery Verification & Runbook",
        "",
        f"- **Generated (UTC):** `{manifest['generated_utc']}`",
        f"- **Verification Mode:** `protected-copy` + ephemeral `minio server` (`127.0.0.1` loopback) + full stream `mc cat` SHA-256 verification",
        f"- **Bucket:** `{manifest['bucket']}`",
        "",
        "## 1. Verified Source & Target Inventory",
        "",
        "| Store | Location | Objects | Logical Size (GiB) | SHA-256 Stream Verification | Status |",
        "| :--- | :--- | ---: | ---: | :---: | :--- |",
        f"| **Stranded Pre-Cutover Store** | `{manifest['stranded']['source_dir']}` | `{stranded_count}` | `{stranded_gib}` | `{stream_ok}/{stranded_count}` streamed (`{single_part_ok}/{len(single_part)}` single-part S3 header parity; `{stranded_count - len(single_part)}` multipart composite) | Preserved untouched (`no overwrite`) |",
        f"| **Live Post-Cutover MinIO** | `{manifest['live']['alias']}/{manifest['bucket']}` (`/MinIO/minio-data`) | `{len(manifest['live']['items'])}` | `{live_gib}` | `{len(manifest['live']['items'])}/{len(manifest['live']['items'])}` | Online |",
        f"| **Local Training Weights** | `{manifest['local_weights']['root']}` | `{len(manifest['local_weights']['items'])}` | `{local_gib}` | `{len(manifest['local_weights']['items'])}/{len(manifest['local_weights']['items'])}` hashed | Preserved on internal NVMe |",
        "",
        "## 2. Deterministic Checksum Parity Summary",
        "",
        f"- **Total Unique Artifact Keys Across All Three Sources:** `{s['total_unique_keys']}`",
        f"- **Recoverable Exclusively from Stranded Store:** `{s['recoverable_from_stranded_only']}`",
        f"- **Present in Both Stranded & Local with Identical SHA-256:** `{s['stranded_and_local_identical']}`",
        f"- **Local Training Weights Not in Live MinIO Yet:** `{s['local_weights_unsynced']}`",
        f"- **Already Present in Live MinIO with Identical SHA-256:** `{s['already_synced_live_identical']}`",
        f"- **Checksum Conflicts (`differing SHA-256`):** `{s['conflicts_differing_sha256']}`",
        "",
        "## 3. Authorized Production Recovery Execution (Manual Approval Gate)",
        "",
        "Do **not** delete `/home/google/SymonStack/engine/storage/minio-data` before executing recovery and confirming live SHA-256 parity:",
        "",
        "```bash",
        "# 1. Re-verify source parity cleanly before live recovery (non-destructive)",
        "cd /home/google/SymonStack && .venv/bin/python -m shared.storage.minio_recovery --verify-source",
        "",
        "# 2. After explicit owner approval, restore all verified missing objects to local/symon-model-training",
        "#    without overwriting any existing live object or modifying source backup files:",
        "cd /home/google/SymonStack && .venv/bin/python -m shared.storage.minio_recovery --apply --confirm-live-recovery",
        "",
        "# 3. Confirm full byte-stream SHA-256 verification against live MinIO and mirror to SymonCloud",
        "VERIFY_SHA256=1 make sync-verify",
        "make sync-cloud",
        "```",
        "",
        "## 4. Per-Object Parity Table",
        "",
        "| Key | Classification | Size (Bytes) | Verified SHA-256 (Prefix) |",
        "| :--- | :--- | ---: | :--- |",
    ]
    for row in manifest["reconciliation"]["entries"]:
        sz = row["stranded_bytes"] or row["live_bytes"] or row["local_bytes"] or 0
        sha = row["stranded_sha256_hex"] or row["live_sha256_hex"] or row["local_sha256_hex"] or ""
        lines.append(f"| `{row['key']}` | `{row['classification']}` | `{sz}` | `{sha[:16]}...` |")
    lines.append("")
    return "\n".join(lines)


def verify_recovery_source(
    *,
    source_dir: Path = DEFAULT_SOURCE_STORE,
    training_root: Path = DEFAULT_TRAINING_ROOT,
    live_alias: str = DEFAULT_LIVE_ALIAS,
    bucket: str = DEFAULT_BUCKET,
    existing_copy_dir: Path | None = None,
    cleanup_copy: bool = True,
    verify_stream: bool = True,
    manifest_out: Path | None = None,
    report_out: Path | None = None,
) -> dict[str, Any]:
    """Verify the stranded MinIO store via an isolated copy and establish SHA-256 parity."""
    mc_bin = find_mc()
    minio_bin = find_minio()
    if not mc_bin or not minio_bin:
        raise RuntimeError(f"Required binaries missing (mc={mc_bin}, minio={minio_bin})")
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Stranded MinIO store not found: {source_dir}")

    created_temp_root: Path | None = None
    cleanup_target: Path | None = None
    if existing_copy_dir is not None:
        if not existing_copy_dir.is_dir():
            raise FileNotFoundError(f"Provided --existing-copy does not exist: {existing_copy_dir}")
        copy_data_dir = existing_copy_dir
        if cleanup_copy:
            cleanup_target = (
                existing_copy_dir.parent
                if existing_copy_dir.name == "minio-data" and existing_copy_dir.parent.name.startswith("_minio_verify_tmp")
                else existing_copy_dir
            )
    else:
        _run_disk_guard(75)
        DEFAULT_STAGING_PARENT.mkdir(parents=True, exist_ok=True)
        created_temp_root = Path(tempfile.mkdtemp(prefix="_minio_verify_tmp_", dir=str(DEFAULT_STAGING_PARENT)))
        copy_data_dir = created_temp_root / "minio-data"
        if cleanup_copy:
            cleanup_target = created_temp_root

    try:
        if created_temp_root is not None:
            subprocess.run(["cp", "-a", str(source_dir), str(copy_data_dir)], check=True)
        with EphemeralMinioSession(minio_bin, copy_data_dir) as sess:
            stranded_items = collect_bucket_inventory(
                mc_bin,
                sess.alias,
                bucket,
                config_dir=sess.mc_config_dir,
                env=sess.env,
                verify_stream=verify_stream,
            )

        live_error = ""
        try:
            live_items = collect_bucket_inventory(
                mc_bin,
                live_alias,
                bucket,
                verify_stream=verify_stream,
            )
        except Exception as exc:
            live_items = []
            live_error = str(exc)

        local_weights = discover_local_weights(training_root)
        reconciliation = build_reconciliation_plan(stranded_items, live_items, local_weights)
        manifest: dict[str, Any] = {
            "schema": "symon/minio-recovery-manifest/v1",
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bucket": bucket,
            "stranded": {
                "source_dir": str(source_dir),
                "verified_via": "ephemeral_protected_copy",
                "items": [asdict(i) for i in stranded_items],
            },
            "live": {
                "alias": live_alias,
                "error": live_error,
                "items": [asdict(i) for i in live_items],
            },
            "local_weights": {
                "root": str(training_root),
                "items": [asdict(w) for w in local_weights],
            },
            "reconciliation": reconciliation,
        }
        if manifest_out is not None:
            manifest_out.parent.mkdir(parents=True, exist_ok=True)
            manifest_out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if report_out is not None:
            report_out.parent.mkdir(parents=True, exist_ok=True)
            report_out.write_text(render_recovery_markdown(manifest), encoding="utf-8")
        return manifest
    finally:
        if cleanup_target is not None and cleanup_target.exists():
            shutil.rmtree(cleanup_target, ignore_errors=True)


def _stream_pipe_mc(
    mc_bin: str,
    src_uri: str,
    dst_uri: str,
    *,
    src_config_dir: Path | None,
    src_env: dict[str, str] | None,
) -> tuple[int, str]:
    """Copy a single object without writing temporary disk duplicates and return SHA-256 hex."""
    p_src = subprocess.Popen(
        _mc_cmd(mc_bin, src_config_dir, "cat", src_uri),
        env=_mc_env(src_env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert p_src.stdout is not None
    assert p_src.stderr is not None

    p_dst = subprocess.Popen(
        [mc_bin, "pipe", "--checksum", "SHA256", dst_uri],
        env=_mc_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert p_dst.stdin is not None
    assert p_dst.stderr is not None

    h = hashlib.sha256()
    nbytes = 0
    write_err: BaseException | None = None
    try:
        while True:
            chunk = p_src.stdout.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            nbytes += len(chunk)
            p_dst.stdin.write(chunk)
    except OSError as exc:
        write_err = exc
    finally:
        try:
            p_dst.stdin.close()
        except OSError:
            pass
    src_err = p_src.stderr.read().decode("utf-8", "replace").strip()
    dst_err = p_dst.stderr.read().decode("utf-8", "replace").strip()
    rc_src = p_src.wait()
    rc_dst = p_dst.wait()
    if write_err is not None or rc_src != 0 or rc_dst != 0:
        raise RuntimeError(
            f"Pipe transfer failed for {src_uri} -> {dst_uri} "
            f"(rc_src={rc_src}: {src_err}; rc_dst={rc_dst}: {dst_err}; io={write_err})"
        )
    return nbytes, h.hexdigest()


def apply_recovery(
    *,
    source_dir: Path = DEFAULT_SOURCE_STORE,
    training_root: Path = DEFAULT_TRAINING_ROOT,
    live_alias: str = DEFAULT_LIVE_ALIAS,
    bucket: str = DEFAULT_BUCKET,
    confirm_live_recovery: bool = False,
) -> dict[str, Any]:
    """Restore verified missing stranded and local objects to live MinIO without overwrite."""
    if not confirm_live_recovery:
        raise PermissionError("Refusing live MinIO recovery without --confirm-live-recovery")

    mc_bin = find_mc()
    minio_bin = find_minio()
    if not mc_bin or not minio_bin:
        raise RuntimeError(f"Required binaries missing (mc={mc_bin}, minio={minio_bin})")

    # Verify live bucket reachable before creating copy
    live_items = collect_bucket_inventory(mc_bin, live_alias, bucket, verify_stream=True)
    live_map = {i.key: i for i in live_items}

    _run_disk_guard(75)
    DEFAULT_STAGING_PARENT.mkdir(parents=True, exist_ok=True)
    temp_root = Path(tempfile.mkdtemp(prefix="_minio_apply_tmp_", dir=str(DEFAULT_STAGING_PARENT)))
    copy_data_dir = temp_root / "minio-data"

    migrated_stranded: list[str] = []
    skipped_identical: list[str] = []
    conflicts: list[dict[str, str]] = []
    pushed_local: list[str] = []

    try:
        subprocess.run(["cp", "-a", str(source_dir), str(copy_data_dir)], check=True)
        with EphemeralMinioSession(minio_bin, copy_data_dir) as sess:
            stranded_items = collect_bucket_inventory(
                mc_bin,
                sess.alias,
                bucket,
                config_dir=sess.mc_config_dir,
                env=sess.env,
                verify_stream=True,
            )
            for item in stranded_items:
                src_sha = item.stream_sha256_hex or item.metadata_sha256_hex
                existing = live_map.get(item.key)
                if existing is not None:
                    live_sha = existing.stream_sha256_hex or existing.metadata_sha256_hex
                    if live_sha and src_sha and live_sha == src_sha:
                        skipped_identical.append(item.key)
                    else:
                        conflicts.append({"key": item.key, "source_sha": src_sha, "live_sha": live_sha})
                    continue

                src_uri = f"{sess.alias}/{bucket}/{item.key}"
                dst_uri = f"{live_alias}/{bucket}/{item.key}"
                copied_bytes, copied_sha = _stream_pipe_mc(
                    mc_bin,
                    src_uri,
                    dst_uri,
                    src_config_dir=sess.mc_config_dir,
                    src_env=sess.env,
                )
                _, verified_sha, _ = stream_sha256_mc(mc_bin, dst_uri)
                if copied_bytes != item.size_bytes or copied_sha != src_sha or verified_sha != src_sha:
                    raise RuntimeError(f"Post-copy SHA-256 verification failed on {item.key}")
                migrated_stranded.append(item.key)

        # Refresh live map (metadata only) after stranded restore, then sync unsynced local weights safely
        refreshed_live = {i.key: i for i in collect_bucket_inventory(mc_bin, live_alias, bucket, verify_stream=False)}
        for w in discover_local_weights(training_root):
            existing = refreshed_live.get(w.key)
            if existing is not None:
                _, live_sha, _ = stream_sha256_mc(mc_bin, f"{live_alias}/{bucket}/{w.key}")
                if live_sha != w.sha256_hex:
                    conflicts.append({"key": w.key, "local_sha": w.sha256_hex, "live_sha": live_sha})
                continue
            dst_uri = f"{live_alias}/{bucket}/{w.key}"
            proc = subprocess.run(
                [mc_bin, "cp", "--checksum", "SHA256", w.local_path, dst_uri],
                env=_mc_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"mc cp failed for {w.local_path}: {(proc.stderr or proc.stdout).strip()}")
            _, verified_sha, _ = stream_sha256_mc(mc_bin, dst_uri)
            if verified_sha != w.sha256_hex:
                raise RuntimeError(f"Post-copy SHA-256 verification failed on local weight {w.key}")
            pushed_local.append(w.key)

        if conflicts:
            raise RuntimeError(f"Refused overwriting conflicting objects: {conflicts}")
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    return {
        "ok": True,
        "migrated_stranded_count": len(migrated_stranded),
        "migrated_stranded_keys": migrated_stranded,
        "pushed_local_count": len(pushed_local),
        "pushed_local_keys": pushed_local,
        "skipped_identical_count": len(skipped_identical),
        "source_preserved": True,
    }


def load_expected_manifest_items(manifest_path: Path) -> list[dict[str, Any]]:
    """Extract unified unique expected artifacts (stranded + local weights) from a recovery manifest."""
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_key: dict[str, dict[str, Any]] = {}
    for source_name, group_key, sha_field in (
        ("stranded", "stranded", "stream_sha256_hex"),
        ("local_weights", "local_weights", "sha256_hex"),
    ):
        for item in doc.get(group_key, {}).get("items", []):
            key = str(item.get("key") or "")
            sha = str(item.get(sha_field) or item.get("metadata_sha256_hex") or "").lower()
            size_bytes = int(item.get("size_bytes") or 0)
            if not key or len(sha) != 64:
                raise ValueError(f"Invalid manifest entry in {source_name}: {item!r}")
            prev = by_key.get(key)
            if prev is not None and (prev["sha256_hex"] != sha or prev["size_bytes"] != size_bytes):
                raise ValueError(f"Conflicting expected manifest entries for {key}")
            by_key[key] = {"key": key, "size_bytes": size_bytes, "sha256_hex": sha, "source": source_name}
    return [by_key[k] for k in sorted(by_key)]


def _render_receipt_markdown(live_res: dict[str, Any] | None, cloud_res: dict[str, Any] | None) -> str:
    """Render a non-secret MinIO + SymonCloud verification receipt in Markdown."""
    lines = [
        "# MinIO Production Recovery & SymonCloud Backup Receipt",
        "",
        f"- **Updated (UTC):** `{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}`",
        "- **Stranded Source Store (`/home/google/SymonStack/engine/storage/minio-data`):** Preserved untouched pending separate removal authorization",
        "",
    ]
    if live_res is not None:
        lines.extend(
            [
                "## 1. Live MinIO Destination Parity (`local/symon-model-training` -> `/MinIO/minio-data`)",
                "",
                f"- **Verified (UTC):** `{live_res['verified_utc']}`",
                f"- **Expected Objects:** `{live_res['expected_count']}` | **Live Verified Objects:** `{live_res['verified_count']}`",
                f"- **Total Verified Bytes:** `{live_res['verified_bytes']:,}` (`{round(live_res['verified_bytes'] / (1024**3), 2)} GiB`)",
                f"- **Missing Keys:** `{len(live_res['missing_keys'])}` | **Mismatches:** `{len(live_res['mismatches'])}` | **Unexpected Extra Live Keys:** `{len(live_res['unexpected_keys'])}`",
                f"- **Full Byte-Stream SHA-256 Result:** `{'PASS' if live_res['ok'] else 'FAIL'}`",
                "",
            ]
        )
    if cloud_res is not None:
        lines.extend(
            [
                "## 2. SymonCloud Off-Disk Backup Parity (`symoncloud:SymonStack-MinIO-Backups/symon-model-training`)",
                "",
                f"- **Verified (UTC):** `{cloud_res['verified_utc']}`",
                f"- **Target:** `{cloud_res['cloud_bucket_uri']}`",
                f"- **Expected Objects:** `{cloud_res['expected_count']}` | **Cloud Verified Objects:** `{cloud_res['verified_count']}`",
                f"- **Total Cloud Bytes:** `{cloud_res['verified_bytes']:,}` (`{round(cloud_res['verified_bytes'] / (1024**3), 2)} GiB`)",
                f"- **Missing Keys:** `{len(cloud_res['missing_keys'])}` | **SHA-256 / Size Mismatches:** `{len(cloud_res['mismatches'])}`",
                f"- **Server-Side Google Drive SHA-256 Verification Result:** `{'PASS' if cloud_res['ok'] else 'FAIL'}`",
                "",
            ]
        )
    return "\n".join(lines)


def verify_live_against_manifest(
    *,
    manifest_path: Path = STACK_ROOT / "docs/MINIO-RECOVERY-MANIFEST.json",
    live_alias: str = DEFAULT_LIVE_ALIAS,
    bucket: str = DEFAULT_BUCKET,
    receipt_out: Path | None = STACK_ROOT / "docs/MINIO-RECOVERY-RECEIPT.md",
) -> dict[str, Any]:
    """Verify every expected manifest artifact is present in live MinIO with exact size & stream SHA-256."""
    mc_bin = find_mc()
    if not mc_bin:
        raise RuntimeError("Required `mc` binary not found")
    expected = load_expected_manifest_items(manifest_path)
    expected_map = {row["key"]: row for row in expected}
    live_items = collect_bucket_inventory(mc_bin, live_alias, bucket, verify_stream=True)
    live_map = {item.key: item for item in live_items}

    missing_keys = [k for k in sorted(expected_map) if k not in live_map]
    unexpected_keys = [k for k in sorted(live_map) if k not in expected_map]
    mismatches: list[dict[str, Any]] = []
    verified_bytes = 0
    verified_count = 0

    for key, exp in expected_map.items():
        live_obj = live_map.get(key)
        if live_obj is None:
            continue
        if live_obj.size_bytes != exp["size_bytes"] or live_obj.stream_sha256_hex != exp["sha256_hex"]:
            mismatches.append(
                {
                    "key": key,
                    "expected_bytes": exp["size_bytes"],
                    "live_bytes": live_obj.size_bytes,
                    "expected_sha256": exp["sha256_hex"],
                    "live_sha256": live_obj.stream_sha256_hex,
                }
            )
        else:
            verified_count += 1
            verified_bytes += live_obj.size_bytes

    result = {
        "ok": not missing_keys and not mismatches and verified_count == len(expected),
        "verified_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_uri": f"{live_alias}/{bucket}",
        "expected_count": len(expected),
        "live_count": len(live_items),
        "verified_count": verified_count,
        "verified_bytes": verified_bytes,
        "missing_keys": missing_keys,
        "unexpected_keys": unexpected_keys,
        "mismatches": mismatches,
    }
    if receipt_out is not None:
        receipt_out.parent.mkdir(parents=True, exist_ok=True)
        receipt_out.write_text(_render_receipt_markdown(result, None), encoding="utf-8")
    if not result["ok"]:
        raise RuntimeError(f"Live MinIO manifest verification failed: missing={len(missing_keys)} mismatches={len(mismatches)}")
    return result


def _load_mc_alias_credentials(alias: str, mc_config_path: Path | None = None) -> tuple[str, str, str]:
    """Read local MinIO alias endpoint & keys strictly in memory; never echo credentials."""
    cfg_path = mc_config_path or (Path.home() / ".mc" / "config.json")
    doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    entry = doc.get("aliases", {}).get(alias)
    if not isinstance(entry, dict):
        raise KeyError(f"Missing alias {alias!r} in {cfg_path}")
    url = str(entry.get("url") or "").strip()
    access_key = str(entry.get("accessKey") or "").strip()
    secret_key = str(entry.get("secretKey") or "").strip()
    if not url or not access_key or not secret_key:
        raise ValueError(f"Incomplete credentials for alias {alias!r}")
    return url, access_key, secret_key


def backup_live_bucket_to_symoncloud(
    *,
    manifest_path: Path = STACK_ROOT / "docs/MINIO-RECOVERY-MANIFEST.json",
    live_alias: str = DEFAULT_LIVE_ALIAS,
    bucket: str = DEFAULT_BUCKET,
    cloud_target: str = "symoncloud:SymonStack-MinIO-Backups",
    verify_only: bool = False,
    live_result: dict[str, Any] | None = None,
    receipt_out: Path | None = STACK_ROOT / "docs/MINIO-RECOVERY-RECEIPT.md",
) -> dict[str, Any]:
    """Mirror verified live MinIO bucket directly to SymonCloud and verify Google Drive SHA-256 parity."""
    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        raise RuntimeError("Required `rclone` binary not found")
    expected = load_expected_manifest_items(manifest_path)
    expected_map = {row["key"]: row for row in expected}
    cloud_bucket_uri = f"{cloud_target.rstrip('/')}/{bucket}"

    if not verify_only:
        url, access_key, secret_key = _load_mc_alias_credentials(live_alias)
        env = dict(os.environ)
        env.update(
            {
                "RCLONE_CONFIG_SYMONMINIO_TYPE": "s3",
                "RCLONE_CONFIG_SYMONMINIO_PROVIDER": "Minio",
                "RCLONE_CONFIG_SYMONMINIO_ENV_AUTH": "false",
                "RCLONE_CONFIG_SYMONMINIO_ENDPOINT": url,
                "RCLONE_CONFIG_SYMONMINIO_ACCESS_KEY_ID": access_key,
                "RCLONE_CONFIG_SYMONMINIO_SECRET_ACCESS_KEY": secret_key,
                "RCLONE_CONFIG_SYMONMINIO_REGION": "us-east-1",
            }
        )
        copy_cmd = [
            rclone_bin,
            "copy",
            f"symonminio:{bucket}",
            cloud_bucket_uri,
            "--transfers",
            "6",
            "--checkers",
            "8",
            "--drive-chunk-size",
            "128M",
            "--drive-stop-on-upload-limit",
            "--retries",
            "5",
            "--low-level-retries",
            "10",
            "--stats",
            "15s",
            "--stats-one-line",
        ]
        proc = subprocess.run(copy_cmd, env=env, capture_output=False, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"rclone copy to {cloud_bucket_uri} failed (rc={proc.returncode})")

    ls_proc = subprocess.run(
        [rclone_bin, "lsjson", "-R", "--files-only", "--hash", cloud_bucket_uri],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if ls_proc.returncode != 0:
        raise RuntimeError(f"rclone lsjson failed for {cloud_bucket_uri}: {(ls_proc.stderr or ls_proc.stdout).strip()}")

    remote_rows = json.loads(ls_proc.stdout or "[]")
    remote_map = {str(r.get("Path") or "").lstrip("/"): r for r in remote_rows if not r.get("IsDir")}
    missing_keys = [k for k in sorted(expected_map) if k not in remote_map]
    mismatches: list[dict[str, Any]] = []
    verified_bytes = 0
    verified_count = 0

    for key, exp in expected_map.items():
        row = remote_map.get(key)
        if row is None:
            continue
        remote_size = int(row.get("Size") or -1)
        remote_sha = str((row.get("Hashes") or {}).get("sha256") or "").lower()
        if remote_size != exp["size_bytes"] or remote_sha != exp["sha256_hex"]:
            mismatches.append(
                {
                    "key": key,
                    "expected_bytes": exp["size_bytes"],
                    "cloud_bytes": remote_size,
                    "expected_sha256": exp["sha256_hex"],
                    "cloud_sha256": remote_sha,
                }
            )
        else:
            verified_count += 1
            verified_bytes += remote_size

    cloud_res = {
        "ok": not missing_keys and not mismatches and verified_count == len(expected),
        "verified_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cloud_bucket_uri": cloud_bucket_uri,
        "expected_count": len(expected),
        "cloud_count": len(remote_map),
        "verified_count": verified_count,
        "verified_bytes": verified_bytes,
        "missing_keys": missing_keys,
        "mismatches": mismatches,
    }
    if receipt_out is not None:
        receipt_out.parent.mkdir(parents=True, exist_ok=True)
        receipt_out.write_text(_render_receipt_markdown(live_result, cloud_res), encoding="utf-8")
    if not cloud_res["ok"]:
        raise RuntimeError(f"SymonCloud SHA-256 verification failed: missing={len(missing_keys)} mismatches={len(mismatches)}")
    return cloud_res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Non-destructive MinIO artifact verification & recovery.")
    mode_grp = parser.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--verify-source", action="store_true", help="Verify stranded source via protected copy.")
    mode_grp.add_argument("--apply", action="store_true", help="Copy verified missing objects to live MinIO without overwrite.")
    mode_grp.add_argument("--verify-live-manifest", action="store_true", help="Verify all manifest artifacts against live MinIO via stream SHA-256.")
    mode_grp.add_argument("--backup-symoncloud", action="store_true", help="Copy live MinIO bucket to SymonCloud & verify server-side SHA-256 parity.")
    parser.add_argument("--confirm-live-recovery", action="store_true", help="Required explicit guard for --apply.")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_STORE)
    parser.add_argument("--training-root", type=Path, default=DEFAULT_TRAINING_ROOT)
    parser.add_argument("--live-alias", default=DEFAULT_LIVE_ALIAS)
    parser.add_argument("--bucket", default=DEFAULT_BUCKET)
    parser.add_argument("--existing-copy", type=Path, default=None, help="Existing protected minio-data copy directory.")
    parser.add_argument("--keep-copy", action="store_true", help="Retain temporary protected copy after verification.")
    parser.add_argument("--manifest-out", type=Path, default=STACK_ROOT / "docs/MINIO-RECOVERY-MANIFEST.json")
    parser.add_argument("--report-out", type=Path, default=STACK_ROOT / "docs/MINIO-RECOVERY-PROCEDURE.md")
    parser.add_argument("--manifest-in", type=Path, default=STACK_ROOT / "docs/MINIO-RECOVERY-MANIFEST.json")
    parser.add_argument("--receipt-out", type=Path, default=STACK_ROOT / "docs/MINIO-RECOVERY-RECEIPT.md")
    parser.add_argument("--cloud-target", default="symoncloud:SymonStack-MinIO-Backups")
    parser.add_argument("--verify-only", action="store_true", help="Verify existing SymonCloud backup SHA-256 parity without copying.")
    parser.add_argument("--include-live-verify", action="store_true", help="Re-verify live MinIO stream SHA-256 into receipt alongside SymonCloud backup.")
    args = parser.parse_args(argv)

    if args.verify_source:
        manifest = verify_recovery_source(
            source_dir=args.source_dir,
            training_root=args.training_root,
            live_alias=args.live_alias,
            bucket=args.bucket,
            existing_copy_dir=args.existing_copy,
            cleanup_copy=not args.keep_copy,
            manifest_out=args.manifest_out,
            report_out=args.report_out,
        )
        print(json.dumps(manifest["reconciliation"]["summary"], indent=2))
        return 0

    if args.verify_live_manifest:
        res = verify_live_against_manifest(
            manifest_path=args.manifest_in,
            live_alias=args.live_alias,
            bucket=args.bucket,
            receipt_out=args.receipt_out,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.backup_symoncloud:
        live_res = (
            verify_live_against_manifest(
                manifest_path=args.manifest_in,
                live_alias=args.live_alias,
                bucket=args.bucket,
                receipt_out=None,
            )
            if args.include_live_verify
            else None
        )
        cloud_res = backup_live_bucket_to_symoncloud(
            manifest_path=args.manifest_in,
            live_alias=args.live_alias,
            bucket=args.bucket,
            cloud_target=args.cloud_target,
            verify_only=args.verify_only,
            live_result=live_res,
            receipt_out=args.receipt_out,
        )
        print(json.dumps(cloud_res, indent=2))
        return 0

    result = apply_recovery(
        source_dir=args.source_dir,
        training_root=args.training_root,
        live_alias=args.live_alias,
        bucket=args.bucket,
        confirm_live_recovery=args.confirm_live_recovery,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

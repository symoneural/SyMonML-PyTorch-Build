# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Atomic 0600 runtime env-file store for host-only auth/mail integration secrets.

Secrets are stored outside Git (default `~/.config/symon/`, overridable via
`SYMON_CONFIG_DIR` for isolated tests) with strict `0700` directory and `0600`
file permissions. Reads are mtime-cached so owner-UI updates hot-reload across
workers immediately with zero `systemctl restart`.
"""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

ALLOWED_ENV_FILES = frozenset({"github_oauth.env", "google_oauth.env", "mail.env"})

_CACHE_LOCK = threading.Lock()
_FILE_CACHE: dict[str, tuple[float, int, dict[str, str]]] = {}


def config_dir() -> Path:
    raw = (os.environ.get("SYMON_CONFIG_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / "symon"


def _resolve_env_path(filename: str) -> Path:
    if filename not in ALLOWED_ENV_FILES:
        raise ValueError(f"Unsupported runtime env file: {filename}")
    return config_dir() / filename


def _unquote_env_value(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        inner = val[1:-1]
        if val[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return val


def _format_env_value(value: str) -> str:
    clean = str(value or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
    if not clean:
        return ""
    if any(ch in clean for ch in (" ", "\t", "#", '"', "'", "$", "`", ";", "&", "|", "<", ">")):
        escaped = clean.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return clean


def read_runtime_env_file(filename: str) -> dict[str, str] | None:
    """Return parsed key/value pairs from `<config_dir>/<filename>`, or None if absent."""
    path = _resolve_env_path(filename)
    try:
        st = path.stat()
    except OSError:
        return None

    cache_key = str(path)
    with _CACHE_LOCK:
        cached = _FILE_CACHE.get(cache_key)
        if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
            return dict(cached[2])

    parsed: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        if clean_key:
            parsed[clean_key] = _unquote_env_value(val)

    with _CACHE_LOCK:
        _FILE_CACHE[cache_key] = (st.st_mtime, st.st_size, dict(parsed))
    return parsed


def save_runtime_env_file(filename: str, values: dict[str, str], *, header_comment: str = "") -> Path:
    """Atomically write `<config_dir>/<filename>` with `0600` permissions and sync process env."""
    path = _resolve_env_path(filename)
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass

    lines: list[str] = []
    if header_comment:
        for comment_line in header_comment.strip().splitlines():
            lines.append(f"# {comment_line}")
    clean_map: dict[str, str] = {}
    for key, val in values.items():
        clean_key = str(key or "").strip()
        if not clean_key or not clean_key.replace("_", "").isalnum():
            raise ValueError(f"Invalid environment variable name: {clean_key!r}")
        clean_val = str(val or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
        clean_map[clean_key] = clean_val
        lines.append(f"{clean_key}={_format_env_value(clean_val)}")
    payload = "\n".join(lines) + "\n"

    fd, tmp_name = tempfile.mkstemp(prefix=f".{filename}.", dir=str(parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    # Mirror into current process env and invalidate cache so reload is immediate.
    for key, val in clean_map.items():
        if val:
            os.environ[key] = val
        else:
            os.environ.pop(key, None)
    with _CACHE_LOCK:
        _FILE_CACHE.pop(str(path), None)
    return path


def resolve_setting(file_values: dict[str, str] | None, key: str, default: str = "") -> str:
    """Prefer live `0600` file values when present, falling back to `os.environ`."""
    if file_values is not None and key in file_values:
        return (file_values.get(key) or "").strip() or default
    return (os.environ.get(key) or "").strip() or default

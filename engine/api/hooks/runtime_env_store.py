# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Encrypted Symon Host Keyring-backed runtime store for host-only auth/mail integration secrets.

Secrets are stored outside Git (default `~/.config/symon/`, overridable via `SYMON_CONFIG_DIR`
for isolated tests) inside an atomic `0600` RFC 8439 ChaCha20-Poly1305 AEAD vault
(`keyring.vault`) bound to this machine via HKDF-SHA256 + `/etc/machine-id`.

Legacy plaintext `0600` `*.env` files are read transparently as a fallback so pre-existing
hosts keep working without interruption, and are automatically removed once saved into the
encrypted keyring.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from engine.api.hooks.symon_keyring import (
    keyring_status,
    read_keyring_namespace,
    write_keyring_namespace,
)

ALLOWED_ENV_FILES = frozenset({"github_oauth.env", "google_oauth.env", "mail.env"})
_FILE_TO_NAMESPACE = {
    "github_oauth.env": "github_oauth",
    "google_oauth.env": "google_oauth",
    "mail.env": "mail",
}

_CACHE_LOCK = threading.Lock()
_FILE_CACHE: dict[str, tuple[float, int, dict[str, str]]] = {}


def config_dir() -> Path:
    raw = (os.environ.get("SYMON_CONFIG_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / "symon"


def _resolve_namespace(filename: str) -> str:
    if filename not in ALLOWED_ENV_FILES:
        raise ValueError(f"Unsupported runtime secret namespace: {filename}")
    return _FILE_TO_NAMESPACE[filename]


def _resolve_legacy_env_path(filename: str) -> Path:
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


def _read_legacy_env_file(filename: str) -> dict[str, str] | None:
    """Fallback reader for pre-keyring host `0600` `*.env` files."""
    path = _resolve_legacy_env_path(filename)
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


def read_runtime_env_file(filename: str) -> dict[str, str] | None:
    """Read runtime integration settings from the encrypted Symon Host Keyring (or legacy fallback)."""
    namespace = _resolve_namespace(filename)
    from_keyring = read_keyring_namespace(config_dir(), namespace)
    if from_keyring is not None:
        return from_keyring
    return _read_legacy_env_file(filename)


def save_runtime_env_file(filename: str, values: dict[str, str], *, header_comment: str = "") -> Path:
    """Encrypt and atomically persist settings in Symon Host Keyring (`0600`), purging any legacy plaintext file."""
    del header_comment  # Encrypted AEAD vault stores structured JSON without plaintext comments.
    namespace = _resolve_namespace(filename)
    base_dir = config_dir()

    clean_map: dict[str, str] = {}
    for key, val in values.items():
        clean_key = str(key or "").strip()
        if not clean_key or not clean_key.replace("_", "").isalnum():
            raise ValueError(f"Invalid environment variable name: {clean_key!r}")
        clean_val = str(val or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
        clean_map[clean_key] = clean_val

    vault_path = write_keyring_namespace(base_dir, namespace, clean_map)

    # Remove any legacy plaintext *.env file for this namespace so secrets live ONLY in the encrypted vault.
    legacy_path = _resolve_legacy_env_path(filename)
    if legacy_path.exists():
        try:
            legacy_path.unlink()
        except OSError:
            pass

    # Mirror into current process env and invalidate legacy cache so reload is immediate.
    for key, val in clean_map.items():
        if val:
            os.environ[key] = val
        else:
            os.environ.pop(key, None)
    with _CACHE_LOCK:
        _FILE_CACHE.pop(str(legacy_path), None)
    return vault_path


def resolve_setting(file_values: dict[str, str] | None, key: str, default: str = "") -> str:
    """Prefer live encrypted keyring / config values when present, falling back to `os.environ`."""
    if file_values is not None and key in file_values:
        return (file_values.get(key) or "").strip() or default
    return (os.environ.get(key) or "").strip() or default


def runtime_keyring_status() -> dict[str, Any]:
    """Non-secret metadata for the owner Settings security status badge."""
    return keyring_status(config_dir())

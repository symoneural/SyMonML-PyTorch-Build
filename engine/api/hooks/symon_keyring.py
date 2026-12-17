# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Symon Host Keyring — zero-dependency RFC 8439 ChaCha20-Poly1305 + HKDF-SHA256 vault.

Replaces plaintext `.env` files for host-local runtime integration secrets (GitHub App OAuth,
Google OAuth, transactional email, etc.). Every namespace is authenticated-encrypted with a
unique 96-bit random nonce and a per-namespace 256-bit key derived via HKDF-SHA256 from:
  - A host-only 256-bit random master key (`<config_dir>/.keyring.key`, mode 0600)
  - The machine identity (`/etc/machine-id` when available, binding the vault to this host)

Zero third-party dependencies (pure Python stdlib). Atomic `0600` writes with `fsync`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

KEYRING_VERSION = 1
KEYRING_CIPHER = "chacha20-poly1305-hkdf-sha256"
KEYRING_VAULT_FILENAME = "keyring.vault"
KEYRING_KEY_FILENAME = ".keyring.key"

_VAULT_LOCK = threading.Lock()
_VAULT_CACHE: dict[str, tuple[float, int, dict[str, Any]]] = {}

_CHACHA_CONSTANTS = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
_U32 = 0xFFFFFFFF
_POLY1305_P = (1 << 130) - 5


class KeyringError(RuntimeError):
    """Raised when encrypted keyring authentication or structure verification fails."""


# --- RFC 8439 ChaCha20-Poly1305 AEAD (pure Python stdlib) ---

def _rotl32(v: int, c: int) -> int:
    return ((v << c) | (v >> (32 - c))) & _U32


def _quarter_round(s: list[int], a: int, b: int, c: int, d: int) -> None:
    s[a] = (s[a] + s[b]) & _U32
    s[d] = _rotl32(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & _U32
    s[b] = _rotl32(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b]) & _U32
    s[d] = _rotl32(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & _U32
    s[b] = _rotl32(s[b] ^ s[c], 7)


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 requires a 32-byte key and 12-byte nonce.")
    initial = [
        *_CHACHA_CONSTANTS,
        *struct.unpack("<8I", key),
        counter & _U32,
        *struct.unpack("<3I", nonce),
    ]
    working = list(initial)
    for _ in range(10):
        _quarter_round(working, 0, 4, 8, 12)
        _quarter_round(working, 1, 5, 9, 13)
        _quarter_round(working, 2, 6, 10, 14)
        _quarter_round(working, 3, 7, 11, 15)
        _quarter_round(working, 0, 5, 10, 15)
        _quarter_round(working, 1, 6, 11, 12)
        _quarter_round(working, 2, 7, 8, 13)
        _quarter_round(working, 3, 4, 9, 14)
    out = [(working[i] + initial[i]) & _U32 for i in range(16)]
    return struct.pack("<16I", *out)


def chacha20_xor(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    blk_idx = counter
    offset = 0
    total = len(data)
    while offset < total:
        stream = chacha20_block(key, blk_idx, nonce)
        blk_idx = (blk_idx + 1) & _U32
        chunk = data[offset : offset + 64]
        for i, byte in enumerate(chunk):
            out[offset + i] = byte ^ stream[i]
        offset += len(chunk)
    return bytes(out)


def poly1305_mac(one_time_key: bytes, msg: bytes) -> bytes:
    if len(one_time_key) != 32:
        raise ValueError("Poly1305 requires a 32-byte one-time key.")
    r = int.from_bytes(one_time_key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(one_time_key[16:32], "little")
    acc = 0
    for i in range(0, len(msg), 16):
        block = msg[i : i + 16]
        n = int.from_bytes(block + b"\x01", "little")
        acc = ((acc + n) * r) % _POLY1305_P
    tag_int = (acc + s) & ((1 << 128) - 1)
    return tag_int.to_bytes(16, "little")


def _pad16(data: bytes) -> bytes:
    rem = len(data) % 16
    return b"\x00" * ((16 - rem) % 16)


def aead_chacha20_poly1305_encrypt(
    key: bytes,
    nonce: bytes,
    plaintext: bytes,
    aad: bytes = b"",
) -> tuple[bytes, bytes]:
    otk = chacha20_block(key, 0, nonce)[:32]
    ciphertext = chacha20_xor(key, 1, nonce, plaintext)
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    tag = poly1305_mac(otk, mac_data)
    return ciphertext, tag


def aead_chacha20_poly1305_decrypt(
    key: bytes,
    nonce: bytes,
    ciphertext: bytes,
    tag: bytes,
    aad: bytes = b"",
) -> bytes:
    if len(tag) != 16:
        raise KeyringError("Invalid authentication tag length.")
    otk = chacha20_block(key, 0, nonce)[:32]
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    expected = poly1305_mac(otk, mac_data)
    if not hmac.compare_digest(expected, tag):
        raise KeyringError("Keyring entry failed AEAD integrity verification.")
    return chacha20_xor(key, 1, nonce, ciphertext)


# --- RFC 5869 HKDF-SHA256 ---

def hkdf_sha256(ikm: bytes, *, salt: bytes, info: bytes, length: int = 32) -> bytes:
    prk = hmac.new(salt or (b"\x00" * 32), ikm, hashlib.sha256).digest()
    okm = bytearray()
    prev = b""
    counter = 1
    while len(okm) < length:
        prev = hmac.new(prk, prev + info + bytes([counter]), hashlib.sha256).digest()
        okm.extend(prev)
        counter += 1
    return bytes(okm[:length])


# --- Host-bound Keyring Storage ---

def _read_machine_binding() -> bytes:
    for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            raw = Path(candidate).read_text(encoding="utf-8").strip()
            if raw:
                return raw.encode("utf-8")
        except OSError:
            continue
    return b"symon-local-host"


def _ensure_private_dir(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass


def _atomic_write_0600(path: Path, data: bytes) -> None:
    _ensure_private_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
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


def _load_or_create_master_key(base_dir: Path, *, create: bool) -> bytes | None:
    key_path = base_dir / KEYRING_KEY_FILENAME
    try:
        raw = key_path.read_text(encoding="ascii").strip()
        decoded = base64.b64decode(raw.encode("ascii"))
        if len(decoded) == 32:
            return decoded
    except OSError:
        if not create:
            return None
    except Exception:
        if not create:
            return None

    if not create:
        return None
    new_key = secrets.token_bytes(32)
    encoded = base64.b64encode(new_key) + b"\n"
    _atomic_write_0600(key_path, encoded)
    return new_key


def _derive_namespace_key(master_key: bytes, namespace: str) -> bytes:
    salt = hashlib.sha256(b"symon-host-salt:" + _read_machine_binding()).digest()
    info = f"symon-keyring-v{KEYRING_VERSION}:{namespace}".encode("utf-8")
    return hkdf_sha256(master_key, salt=salt, info=info, length=32)


def _read_raw_vault(base_dir: Path) -> dict[str, Any] | None:
    vault_path = base_dir / KEYRING_VAULT_FILENAME
    try:
        st = vault_path.stat()
    except OSError:
        return None
    cache_key = str(vault_path)
    with _VAULT_LOCK:
        cached = _VAULT_CACHE.get(cache_key)
        if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
            return cached[2]
    try:
        parsed = json.loads(vault_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("entries"), dict):
        return None
    with _VAULT_LOCK:
        _VAULT_CACHE[cache_key] = (st.st_mtime, st.st_size, parsed)
    return parsed


def read_keyring_namespace(base_dir: Path, namespace: str) -> dict[str, str] | None:
    """Decrypt and return the key/value dict stored under `namespace`, or None if absent."""
    clean_ns = (namespace or "").strip().lower()
    if not clean_ns:
        return None
    vault = _read_raw_vault(base_dir)
    if not vault:
        return None
    entry = vault.get("entries", {}).get(clean_ns)
    if not isinstance(entry, dict):
        return None
    master_key = _load_or_create_master_key(base_dir, create=False)
    if master_key is None:
        return None
    try:
        nonce = base64.b64decode(str(entry["nonce"]).encode("ascii"))
        ct = base64.b64decode(str(entry["ct"]).encode("ascii"))
        tag = base64.b64decode(str(entry["tag"]).encode("ascii"))
        ns_key = _derive_namespace_key(master_key, clean_ns)
        aad = f"symon-keyring-v{KEYRING_VERSION}:{clean_ns}".encode("utf-8")
        plain = aead_chacha20_poly1305_decrypt(ns_key, nonce, ct, tag, aad=aad)
        data = json.loads(plain.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        return {str(k): str(v) for k, v in data.items()}
    except Exception:
        return None


def write_keyring_namespace(base_dir: Path, namespace: str, values: dict[str, str]) -> Path:
    """Encrypt `values` under `namespace` inside `<base_dir>/keyring.vault` (atomic 0600)."""
    clean_ns = (namespace or "").strip().lower()
    if not clean_ns:
        raise ValueError("Keyring namespace is required.")
    vault_path = base_dir / KEYRING_VAULT_FILENAME
    with _VAULT_LOCK:
        master_key = _load_or_create_master_key(base_dir, create=True)
        assert master_key is not None
        vault: dict[str, Any] = {"version": KEYRING_VERSION, "cipher": KEYRING_CIPHER, "entries": {}}
        if vault_path.exists():
            try:
                loaded = json.loads(vault_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("entries"), dict):
                    vault["entries"] = dict(loaded["entries"])
            except Exception:
                pass

        ns_key = _derive_namespace_key(master_key, clean_ns)
        nonce = secrets.token_bytes(12)
        aad = f"symon-keyring-v{KEYRING_VERSION}:{clean_ns}".encode("utf-8")
        plaintext = json.dumps(values, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ct, tag = aead_chacha20_poly1305_encrypt(ns_key, nonce, plaintext, aad=aad)
        vault["entries"][clean_ns] = {
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
            "tag": base64.b64encode(tag).decode("ascii"),
            "updated_utc": datetime.now(timezone.utc).isoformat(),
        }
        serialized = (json.dumps(vault, indent=2, sort_keys=True) + "\n").encode("utf-8")
        _atomic_write_0600(vault_path, serialized)
        _VAULT_CACHE.pop(str(vault_path), None)
    return vault_path


def keyring_status(base_dir: Path) -> dict[str, Any]:
    """Return non-secret status metadata about the Symon Host Keyring."""
    vault = _read_raw_vault(base_dir)
    entries = sorted(vault["entries"].keys()) if vault and isinstance(vault.get("entries"), dict) else []
    return {
        "backend": "symon_keyring_aead",
        "cipher": "ChaCha20-Poly1305 (RFC 8439) + HKDF-SHA256",
        "machine_bound": True,
        "vault_initialized": bool(vault is not None),
        "namespaces": entries,
    }

"""AES-128 HLS decryption primitives, error classes, and token sanitization for Streamer."""

from __future__ import annotations

import re
import shutil
import subprocess

from .m3u import HlsSegment

OPENSSL = shutil.which("openssl")
MAX_SEGMENT_BYTES = 32 * 1024 * 1024
_TOKEN_OK = re.compile(r"[^A-Za-z0-9 ._:+/-]")


class StreamerError(Exception):
    """A session could not start or has failed. Messages are scrubbed before reaching here."""


class StreamerBusy(StreamerError):
    """Every slot is taken. Distinct from StreamerError so routes can return 503."""


def aes_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """Decrypt AES-128-CBC bytes via `cryptography` or OpenSSL CLI fallback."""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except Exception:  # pragma: no cover - packaging fallback
        if not OPENSSL:
            raise StreamerError(
                "this stream is AES-128 encrypted and the AES library is not installed on this machine"
            ) from None
        proc = subprocess.run(
            [OPENSSL, "enc", "-d", "-aes-128-cbc", "-nopad", "-K", key.hex(), "-iv", iv.hex()],
            input=data,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise StreamerError("AES-128 decryption failed")
        return proc.stdout
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return dec.update(data) + dec.finalize()


def strip_pkcs7(plain: bytes) -> bytes:
    """Leniently strip PKCS#7 padding when present without rejecting truncated live segments."""
    if not plain:
        return plain
    pad = plain[-1]
    if 1 <= pad <= 16 and len(plain) >= pad and plain[-pad:] == bytes([pad]) * pad:
        return plain[:-pad]
    return plain


def decrypt_segment(blob: bytes, key: bytes, iv: bytes) -> bytes:
    """Verify full AES block length and return decrypted HLS segment bytes."""
    if len(blob) % 16:
        raise StreamerError("an encrypted HLS segment was not a whole number of AES blocks")
    return strip_pkcs7(aes_cbc_decrypt(key, iv, blob))


def segment_iv(seg: HlsSegment) -> bytes:
    """Resolve explicit `#EXT-X-KEY` IV or fall back to RFC 8216 §5.2 media sequence IV."""
    raw = (seg.key.iv or "").strip().strip('"')
    if not raw:
        return seg.sequence.to_bytes(16, "big")
    if raw[:2].lower() == "0x":
        raw = raw[2:]
    try:
        iv = bytes.fromhex(raw)
    except ValueError:
        raise StreamerError("the HLS key IV is not hexadecimal") from None
    if len(iv) != 16:
        raise StreamerError(f"the HLS key IV is {len(iv)} bytes; AES-128-CBC needs 16")
    return iv


def safe_token(text: str) -> str:
    """Sanitize a playlist attribute token before including it in a user-facing error."""
    return _TOKEN_OK.sub("", (text or ""))[:40] or "(unnamed)"

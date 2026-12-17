# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Zero-dependency W3C WebAuthn Level 2 / FIDO2 Passkey authentication hook.

Stores ONLY public-key material (`credential_id`, `public_key_cose`, `alg`, `sign_count`)
and never stores passwords, private keys, or biometric data. Supports:
  - ES256 (COSE alg -7, NIST P-256 / secp256r1) — universal across Face ID, Touch ID,
    iCloud Keychain, Google Password Manager, Android, Windows Hello, and YubiKey.
  - RS256 (COSE alg -257, RSA PKCS#1 v1.5 SHA-256, >=2048-bit modulus).
  - Discoverable (1-tap usernameless) login and passwordless account signup (`password_hash = NULL`).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from datetime import datetime, timezone
from typing import Any

from engine.api.hooks.auth_crypto import normalize_email, sha256_hex
from engine.api.hooks.auth_schema import PASSKEY_CHALLENGE_TTL_SECONDS

COSE_ALG_ES256 = -7
COSE_ALG_RS256 = -257
SUPPORTED_COSE_ALGS = (COSE_ALG_ES256, COSE_ALG_RS256)

# NIST P-256 (secp256r1) curve constants (FIPS 186-5 / SEC 2)
_P256_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_P256_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_P256_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_P256_GX = 0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296
_P256_GY = 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5

# RFC 8017 §9.2 DER DigestInfo prefix for SHA-256
_SHA256_DIGEST_INFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class PasskeyError(ValueError):
    """Sanitized WebAuthn / Passkey protocol error safe to show in HTTP responses."""


# --- Base64url helpers ---

def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str, *, field_name: str = "value") -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise PasskeyError(f"Missing required passkey field: {field_name}.")
    clean = text.strip()
    pad = "=" * ((4 - (len(clean) % 4)) % 4)
    try:
        return base64.urlsafe_b64decode((clean + pad).encode("ascii"))
    except Exception as exc:
        raise PasskeyError(f"Invalid base64url encoding in {field_name}.") from exc


# --- Minimal RFC 8949 CBOR decoder ---

def _cbor_read_uint(buf: bytes, pos: int, ai: int) -> tuple[int, int]:
    if ai < 24:
        return ai, pos
    if ai == 24:
        if pos + 1 > len(buf):
            raise PasskeyError("Truncated CBOR 1-byte integer.")
        return buf[pos], pos + 1
    if ai == 25:
        if pos + 2 > len(buf):
            raise PasskeyError("Truncated CBOR 2-byte integer.")
        return struct.unpack(">H", buf[pos : pos + 2])[0], pos + 2
    if ai == 26:
        if pos + 4 > len(buf):
            raise PasskeyError("Truncated CBOR 4-byte integer.")
        return struct.unpack(">I", buf[pos : pos + 4])[0], pos + 4
    if ai == 27:
        if pos + 8 > len(buf):
            raise PasskeyError("Truncated CBOR 8-byte integer.")
        return struct.unpack(">Q", buf[pos : pos + 8])[0], pos + 8
    raise PasskeyError("Unsupported CBOR integer encoding.")


def cbor_decode_one(buf: bytes, pos: int = 0, *, depth: int = 0) -> tuple[Any, int]:
    """Decode one CBOR item starting at `pos` and return `(value, next_offset)`."""
    if depth > 16:
        raise PasskeyError("CBOR nesting depth exceeded.")
    if pos >= len(buf):
        raise PasskeyError("Unexpected end of CBOR data.")
    initial = buf[pos]
    pos += 1
    major = initial >> 5
    ai = initial & 0x1F

    if major == 0:
        val, pos = _cbor_read_uint(buf, pos, ai)
        return val, pos
    if major == 1:
        val, pos = _cbor_read_uint(buf, pos, ai)
        return -1 - val, pos
    if major == 2:
        length, pos = _cbor_read_uint(buf, pos, ai)
        if pos + length > len(buf):
            raise PasskeyError("Truncated CBOR byte string.")
        return buf[pos : pos + length], pos + length
    if major == 3:
        length, pos = _cbor_read_uint(buf, pos, ai)
        if pos + length > len(buf):
            raise PasskeyError("Truncated CBOR text string.")
        try:
            return buf[pos : pos + length].decode("utf-8"), pos + length
        except UnicodeDecodeError as exc:
            raise PasskeyError("Invalid UTF-8 in CBOR text string.") from exc
    if major == 4:
        count, pos = _cbor_read_uint(buf, pos, ai)
        if count > 256:
            raise PasskeyError("CBOR array too large.")
        items = []
        for _ in range(count):
            item, pos = cbor_decode_one(buf, pos, depth=depth + 1)
            items.append(item)
        return items, pos
    if major == 5:
        count, pos = _cbor_read_uint(buf, pos, ai)
        if count > 256:
            raise PasskeyError("CBOR map too large.")
        mapping: dict[Any, Any] = {}
        for _ in range(count):
            k, pos = cbor_decode_one(buf, pos, depth=depth + 1)
            v, pos = cbor_decode_one(buf, pos, depth=depth + 1)
            mapping[k] = v
        return mapping, pos
    if major == 6:
        # Semantic tag — skip tag number and decode inner value
        _, pos = _cbor_read_uint(buf, pos, ai)
        return cbor_decode_one(buf, pos, depth=depth + 1)
    if major == 7:
        if ai == 20:
            return False, pos
        if ai == 21:
            return True, pos
        if ai in (22, 23):
            return None, pos
        raise PasskeyError("Unsupported CBOR simple/float value.")
    raise PasskeyError("Unsupported CBOR major type.")


def cbor_decode(buf: bytes) -> Any:
    val, _ = cbor_decode_one(buf, 0)
    return val


# --- Pure-Python NIST P-256 (ES256) & RSA (RS256) verifiers ---

def _p256_on_curve(x: int, y: int) -> bool:
    if not (0 <= x < _P256_P and 0 <= y < _P256_P):
        return False
    return (y * y - (x * x * x - 3 * x + _P256_B)) % _P256_P == 0


def _p256_jac_double(pt: tuple[int, int, int] | None) -> tuple[int, int, int] | None:
    if pt is None:
        return None
    x1, y1, z1 = pt
    if y1 == 0 or z1 == 0:
        return None
    p = _P256_P
    delta = (z1 * z1) % p
    gamma = (y1 * y1) % p
    beta = (x1 * gamma) % p
    alpha = (3 * (x1 - delta) * (x1 + delta)) % p
    x3 = (alpha * alpha - 8 * beta) % p
    z3 = ((y1 + z1) * (y1 + z1) - gamma - delta) % p
    y3 = (alpha * (4 * beta - x3) - 8 * gamma * gamma) % p
    return (x3, y3, z3)


def _p256_jac_add(
    p1: tuple[int, int, int] | None,
    p2: tuple[int, int, int] | None,
) -> tuple[int, int, int] | None:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1, z1 = p1
    x2, y2, z2 = p2
    p = _P256_P
    z1z1 = (z1 * z1) % p
    z2z2 = (z2 * z2) % p
    u1 = (x1 * z2z2) % p
    u2 = (x2 * z1z1) % p
    s1 = (y1 * z2 * z2z2) % p
    s2 = (y2 * z1 * z1z1) % p
    if u1 == u2:
        if s1 == s2:
            return _p256_jac_double(p1)
        return None
    h = (u2 - u1) % p
    i = (4 * h * h) % p
    j = (h * i) % p
    r = (2 * (s2 - s1)) % p
    v = (u1 * i) % p
    x3 = (r * r - j - 2 * v) % p
    y3 = (r * (v - x3) - 2 * s1 * j) % p
    z3 = (((z1 + z2) * (z1 + z2) - z1z1 - z2z2) * h) % p
    return (x3, y3, z3)


def _p256_scalar_mul(k: int, affine_pt: tuple[int, int]) -> tuple[int, int, int] | None:
    k = k % _P256_N
    if k == 0:
        return None
    result: tuple[int, int, int] | None = None
    addend: tuple[int, int, int] | None = (affine_pt[0], affine_pt[1], 1)
    while k > 0:
        if k & 1:
            result = _p256_jac_add(result, addend)
        addend = _p256_jac_double(addend)
        k >>= 1
    return result


def parse_der_ecdsa_sig(sig: bytes) -> tuple[int, int]:
    """Parse ASN.1 DER SEQUENCE { INTEGER r, INTEGER s } used by WebAuthn ES256."""
    if not sig or len(sig) < 8 or sig[0] != 0x30:
        raise PasskeyError("Malformed ECDSA DER signature.")
    pos = 1
    seq_len = sig[pos]
    pos += 1
    if seq_len & 0x80:
        len_bytes = seq_len & 0x7F
        if len_bytes not in (1, 2) or pos + len_bytes > len(sig):
            raise PasskeyError("Malformed ECDSA DER length.")
        seq_len = int.from_bytes(sig[pos : pos + len_bytes], "big")
        pos += len_bytes
    if pos + seq_len != len(sig):
        raise PasskeyError("ECDSA DER signature length mismatch.")

    ints: list[int] = []
    for _ in range(2):
        if pos + 2 > len(sig) or sig[pos] != 0x02:
            raise PasskeyError("Malformed ECDSA DER integer.")
        pos += 1
        ilen = sig[pos]
        pos += 1
        if ilen == 0 or pos + ilen > len(sig):
            raise PasskeyError("Invalid ECDSA DER integer length.")
        raw = sig[pos : pos + ilen]
        pos += ilen
        if raw[0] & 0x80:
            raise PasskeyError("Negative ECDSA signature integer.")
        ints.append(int.from_bytes(raw, "big"))
    if pos != len(sig):
        raise PasskeyError("Trailing bytes in ECDSA DER signature.")
    return ints[0], ints[1]


def verify_es256_signature(x_bytes: bytes, y_bytes: bytes, message: bytes, der_sig: bytes) -> bool:
    """Verify an ECDSA SHA-256 signature on NIST P-256 (COSE alg -7)."""
    if len(x_bytes) != 32 or len(y_bytes) != 32:
        return False
    qx = int.from_bytes(x_bytes, "big")
    qy = int.from_bytes(y_bytes, "big")
    if not _p256_on_curve(qx, qy):
        return False
    try:
        r, s = parse_der_ecdsa_sig(der_sig)
    except PasskeyError:
        return False
    if not (1 <= r < _P256_N and 1 <= s < _P256_N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    s_inv = pow(s, -1, _P256_N)
    u1 = (z * s_inv) % _P256_N
    u2 = (r * s_inv) % _P256_N
    pt = _p256_jac_add(
        _p256_scalar_mul(u1, (_P256_GX, _P256_GY)),
        _p256_scalar_mul(u2, (qx, qy)),
    )
    if pt is None or pt[2] == 0:
        return False
    z_inv = pow(pt[2], -1, _P256_P)
    rx = (pt[0] * z_inv * z_inv) % _P256_P
    return (rx % _P256_N) == r


def verify_rs256_signature(n_bytes: bytes, e_bytes: bytes, message: bytes, sig: bytes) -> bool:
    """Verify an RSASSA-PKCS1-v1_5 SHA-256 signature (COSE alg -257, >=2048-bit key)."""
    n = int.from_bytes(n_bytes, "big")
    e = int.from_bytes(e_bytes, "big")
    if n.bit_length() < 2048 or e < 3 or (e % 2 == 0):
        return False
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    s_int = int.from_bytes(sig, "big")
    if s_int >= n:
        return False
    m_int = pow(s_int, e, n)
    em = m_int.to_bytes(k, "big")
    t = _SHA256_DIGEST_INFO_PREFIX + hashlib.sha256(message).digest()
    ps_len = k - len(t) - 3
    if ps_len < 8:
        return False
    expected = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def _validate_cose_public_key(cose_key: Any) -> int:
    """Validate COSE public key structure and parameters; return supported COSE alg."""
    if not isinstance(cose_key, dict):
        raise PasskeyError("Invalid COSE public key.")
    kty = cose_key.get(1)
    alg = cose_key.get(3)
    if alg == COSE_ALG_ES256:
        if kty != 2 or cose_key.get(-1) != 1:
            raise PasskeyError("Unsupported ES256 key parameters.")
        x = cose_key.get(-2)
        y = cose_key.get(-3)
        if not isinstance(x, bytes) or not isinstance(y, bytes) or len(x) != 32 or len(y) != 32:
            raise PasskeyError("Invalid P-256 public key coordinates.")
        if not _p256_on_curve(int.from_bytes(x, "big"), int.from_bytes(y, "big")):
            raise PasskeyError("Passkey public key point is not on NIST P-256.")
        return COSE_ALG_ES256
    if alg == COSE_ALG_RS256:
        if kty != 3:
            raise PasskeyError("Unsupported RS256 key parameters.")
        n_bytes = cose_key.get(-1)
        e_bytes = cose_key.get(-2)
        if not isinstance(n_bytes, bytes) or not isinstance(e_bytes, bytes):
            raise PasskeyError("Invalid RSA public key parameters.")
        n = int.from_bytes(n_bytes, "big")
        e = int.from_bytes(e_bytes, "big")
        if n.bit_length() < 2048 or e < 3 or (e % 2 == 0):
            raise PasskeyError("RSA passkey must be at least 2048 bits.")
        return COSE_ALG_RS256
    raise PasskeyError("Unsupported passkey algorithm (use ES256 or RS256).")


def verify_cose_signature(cose_key_bytes: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a WebAuthn assertion signature against stored COSE public key bytes."""
    cose_key = cbor_decode(cose_key_bytes)
    alg = _validate_cose_public_key(cose_key)
    if alg == COSE_ALG_ES256:
        return verify_es256_signature(cose_key[-2], cose_key[-3], message, signature)
    if alg == COSE_ALG_RS256:
        return verify_rs256_signature(cose_key[-1], cose_key[-2], message, signature)
    return False


# --- WebAuthn AuthenticatorData & ClientData parsing ---

def parse_authenticator_data(auth_data: bytes, *, expect_attested: bool = False) -> dict[str, Any]:
    if len(auth_data) < 37:
        raise PasskeyError("Authenticator data is truncated.")
    rp_id_hash = auth_data[:32]
    flags = auth_data[32]
    sign_count = struct.unpack(">I", auth_data[33:37])[0]
    up = bool(flags & 0x01)
    uv = bool(flags & 0x04)
    at = bool(flags & 0x40)
    out: dict[str, Any] = {
        "rp_id_hash": rp_id_hash,
        "flags": flags,
        "up": up,
        "uv": uv,
        "at": at,
        "sign_count": sign_count,
    }
    if expect_attested:
        if not at:
            raise PasskeyError("Authenticator did not include attested credential data.")
        if len(auth_data) < 55:
            raise PasskeyError("Attested credential data is truncated.")
        aaguid = auth_data[37:53]
        cred_id_len = struct.unpack(">H", auth_data[53:55])[0]
        if cred_id_len == 0 or cred_id_len > 1023 or 55 + cred_id_len >= len(auth_data):
            raise PasskeyError("Invalid credential ID length.")
        cred_id = auth_data[55 : 55 + cred_id_len]
        key_start = 55 + cred_id_len
        cose_key, key_end = cbor_decode_one(auth_data, key_start)
        alg = _validate_cose_public_key(cose_key)
        out["aaguid"] = aaguid
        out["credential_id"] = cred_id
        out["cose_key_bytes"] = auth_data[key_start:key_end]
        out["cose_key"] = cose_key
        out["alg"] = alg
    return out


def _parse_and_verify_client_data(
    client_data_bytes: bytes,
    *,
    expected_type: str,
    expected_origin: str,
) -> str:
    try:
        client_data = json.loads(client_data_bytes.decode("utf-8"))
    except Exception as exc:
        raise PasskeyError("Invalid clientDataJSON payload.") from exc
    if not isinstance(client_data, dict):
        raise PasskeyError("Invalid clientDataJSON object.")
    if client_data.get("type") != expected_type:
        raise PasskeyError("Passkey ceremony type mismatch.")
    if client_data.get("crossOrigin") is True:
        raise PasskeyError("Cross-origin passkey ceremony rejected.")
    origin = str(client_data.get("origin") or "").strip().rstrip("/")
    if not hmac.compare_digest(origin, expected_origin.rstrip("/")):
        raise PasskeyError("Passkey origin mismatch.")
    challenge = str(client_data.get("challenge") or "").strip()
    if len(challenge) < 20:
        raise PasskeyError("Missing passkey challenge.")
    return challenge


def resolve_rp_and_origin(*, scheme: str, host: str) -> tuple[str, str]:
    """Derive WebAuthn Relying Party ID (hostname) and exact expected origin."""
    clean_scheme = "https" if (scheme or "").strip().lower() == "https" else "http"
    clean_host = (host or "127.0.0.1:8000").split(",")[0].strip().lower()
    if clean_host.startswith("["):
        hostname = clean_host.split("]", 1)[0].lstrip("[")
    else:
        hostname = clean_host.split(":", 1)[0]
    rp_id = hostname or "localhost"
    if (clean_scheme == "https" and clean_host.endswith(":443")) or (
        clean_scheme == "http" and clean_host.endswith(":80")
    ):
        clean_host = hostname
    return rp_id, f"{clean_scheme}://{clean_host}"


def _clean_label(label: str | None) -> str:
    clean = " ".join((label or "").strip().split())[:64]
    return clean or "Passkey"


# --- Ceremony orchestration (SQLite minimal-storage state) ---

def begin_passkey_registration(
    auth_hook: Any,
    *,
    current_user: dict[str, Any] | None,
    signup_email: str = "",
    rp_id: str,
    expected_origin: str,
    rp_name: str = "SyMoNeuRaL",
) -> dict[str, Any]:
    """Start a WebAuthn registration ceremony for an existing user OR passwordless signup."""
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    challenge_b64 = b64u_encode(secrets.token_bytes(32))
    challenge_hash = sha256_hex(challenge_b64)

    with auth_hook._tx() as conn:
        conn.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now,))
        exclude_credentials: list[dict[str, Any]] = []
        if current_user is not None:
            uid = int(current_user["id"])
            email = str(current_user["email"])
            flow = "register_existing"
            user_handle = b64u_encode(f"symon-u-{uid}".encode("utf-8"))
            rows = conn.execute(
                "SELECT credential_id, transports FROM user_passkeys WHERE user_id = ?",
                (uid,),
            ).fetchall()
            for r in rows:
                entry: dict[str, Any] = {"type": "public-key", "id": str(r["credential_id"])}
                if r["transports"]:
                    entry["transports"] = [t for t in str(r["transports"]).split(",") if t]
                exclude_credentials.append(entry)
            conn.execute(
                """
                INSERT INTO webauthn_challenges (
                    challenge_hash, flow, user_id, email, rp_id, expected_origin, created_utc, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (challenge_hash, flow, uid, email, rp_id, expected_origin, now_iso, now + PASSKEY_CHALLENGE_TTL_SECONDS),
            )
        else:
            try:
                norm_email = normalize_email(signup_email)
            except ValueError as exc:
                raise PasskeyError("Enter a valid email address to create a passwordless account.") from exc
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if existing is not None:
                raise PasskeyError("An account with that email already exists. Sign in instead.")
            flow = "register_signup"
            email = norm_email
            user_handle = b64u_encode(secrets.token_bytes(16))
            conn.execute(
                """
                INSERT INTO webauthn_challenges (
                    challenge_hash, flow, user_id, email, rp_id, expected_origin, created_utc, expires_at
                )
                VALUES (?, ?, NULL, ?, ?, ?, ?, ?)
                """,
                (challenge_hash, flow, email, rp_id, expected_origin, now_iso, now + PASSKEY_CHALLENGE_TTL_SECONDS),
            )

    return {
        "challenge": challenge_b64,
        "rp": {"name": rp_name, "id": rp_id},
        "user": {
            "id": user_handle,
            "name": email,
            "displayName": email.split("@", 1)[0] or email,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": COSE_ALG_ES256},
            {"type": "public-key", "alg": COSE_ALG_RS256},
        ],
        "timeout": 120000,
        "attestation": "none",
        "excludeCredentials": exclude_credentials,
        "authenticatorSelection": {
            "residentKey": "preferred",
            "requireResidentKey": False,
            "userVerification": "preferred",
        },
    }


def finish_passkey_registration(
    auth_hook: Any,
    *,
    credential: dict[str, Any],
    label: str = "Passkey",
    rp_id: str,
    expected_origin: str,
    current_user_id: int | None = None,
    user_agent: str = "",
    ip_addr: str = "",
) -> dict[str, Any]:
    """Verify a WebAuthn registration response and store ONLY its public key."""
    response_obj = credential.get("response") if isinstance(credential, dict) else None
    if not isinstance(response_obj, dict):
        raise PasskeyError("Missing passkey attestation response.")

    client_data_bytes = b64u_decode(response_obj.get("clientDataJSON", ""), field_name="clientDataJSON")
    attestation_bytes = b64u_decode(response_obj.get("attestationObject", ""), field_name="attestationObject")
    challenge_b64 = _parse_and_verify_client_data(
        client_data_bytes,
        expected_type="webauthn.create",
        expected_origin=expected_origin,
    )
    challenge_hash = sha256_hex(challenge_b64)

    attestation = cbor_decode(attestation_bytes)
    if not isinstance(attestation, dict) or not isinstance(attestation.get("authData"), bytes):
        raise PasskeyError("Malformed WebAuthn attestationObject.")
    auth_info = parse_authenticator_data(attestation["authData"], expect_attested=True)

    if not hmac.compare_digest(auth_info["rp_id_hash"], hashlib.sha256(rp_id.encode("utf-8")).digest()):
        raise PasskeyError("Passkey RP ID mismatch.")
    if not auth_info["up"]:
        raise PasskeyError("User presence flag not set by authenticator.")

    cred_id_b64 = b64u_encode(auth_info["credential_id"])
    raw_id_str = str(credential.get("rawId") or credential.get("id") or "").strip()
    if raw_id_str and not hmac.compare_digest(b64u_encode(b64u_decode(raw_id_str, field_name="id")), cred_id_b64):
        raise PasskeyError("Passkey credential ID mismatch.")

    raw_transports = response_obj.get("transports")
    transports_str = ""
    if isinstance(raw_transports, list):
        allowed_t = {"internal", "hybrid", "usb", "nfc", "ble"}
        transports_str = ",".join(sorted({str(t).strip().lower() for t in raw_transports if str(t).strip().lower() in allowed_t}))

    clean_label = _clean_label(label)
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()

    with auth_hook._tx_immediate() as conn:
        conn.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now,))
        ch = conn.execute(
            "SELECT * FROM webauthn_challenges WHERE challenge_hash = ?",
            (challenge_hash,),
        ).fetchone()
        if not ch or ch["flow"] not in ("register_existing", "register_signup"):
            raise PasskeyError("Invalid or expired passkey registration challenge. Try again.")
        if ch["rp_id"] != rp_id or ch["expected_origin"] != expected_origin:
            raise PasskeyError("Passkey registration context mismatch.")
        conn.execute("DELETE FROM webauthn_challenges WHERE challenge_hash = ?", (challenge_hash,))

        dup = conn.execute("SELECT id FROM user_passkeys WHERE credential_id = ?", (cred_id_b64,)).fetchone()
        if dup is not None:
            raise PasskeyError("This passkey is already registered.")

        created_user = False
        raw_session: str | None = None
        if ch["flow"] == "register_existing":
            if current_user_id is None or int(current_user_id) != int(ch["user_id"]):
                raise PasskeyError("Your session changed while registering the passkey. Try again.")
            user_row = conn.execute("SELECT * FROM users WHERE id = ? AND active = 1", (int(ch["user_id"]),)).fetchone()
            if not user_row:
                raise PasskeyError("Account is disabled or missing.")
            uid = int(user_row["id"])
        else:
            norm_email = str(ch["email"])
            exists = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if exists is not None:
                raise PasskeyError("An account with that email already exists. Sign in instead.")
            cur = conn.execute(
                """
                INSERT INTO users (email, role, active, password_hash, created_utc, password_updated_utc)
                VALUES (?, 'customer', 1, NULL, ?, NULL)
                """,
                (norm_email, now_iso),
            )
            uid = int(cur.lastrowid)
            chat_route = conn.execute("SELECT id FROM routes WHERE slug = '/symonchat'").fetchone()
            if chat_route:
                conn.execute(
                    "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                    (uid, chat_route["id"]),
                )
            created_user = True
            user_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

        pk_cur = conn.execute(
            """
            INSERT INTO user_passkeys (
                user_id, credential_id, public_key_cose, alg, sign_count, transports, label, created_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                cred_id_b64,
                auth_info["cose_key_bytes"],
                int(auth_info["alg"]),
                int(auth_info["sign_count"]),
                transports_str,
                clean_label,
                now_iso,
            ),
        )
        pk_id = int(pk_cur.lastrowid)
        if created_user:
            raw_session, formatted_user = auth_hook._insert_session_in_tx(
                conn, user_row, user_agent=user_agent, ip_addr=ip_addr
            )
        else:
            formatted_user = auth_hook._format_user(conn, user_row)

    return {
        "passkey": {
            "id": pk_id,
            "label": clean_label,
            "alg": int(auth_info["alg"]),
            "transports": transports_str.split(",") if transports_str else [],
            "created_utc": now_iso,
            "last_used_utc": None,
        },
        "user": formatted_user,
        "created_user": created_user,
        "raw_session": raw_session,
    }


def begin_passkey_login(
    auth_hook: Any,
    *,
    email: str = "",
    rp_id: str,
    expected_origin: str,
) -> dict[str, Any]:
    """Start a WebAuthn assertion (login) ceremony — supports 1-tap discoverable passkeys."""
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    challenge_b64 = b64u_encode(secrets.token_bytes(32))
    challenge_hash = sha256_hex(challenge_b64)

    allow_credentials: list[dict[str, Any]] = []
    norm_email = ""
    if (email or "").strip():
        try:
            norm_email = normalize_email(email)
        except ValueError:
            norm_email = ""

    with auth_hook._tx() as conn:
        conn.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now,))
        if norm_email:
            rows = conn.execute(
                """
                SELECT pk.credential_id, pk.transports
                FROM user_passkeys pk
                JOIN users u ON u.id = pk.user_id
                WHERE u.email = ? AND u.active = 1
                """,
                (norm_email,),
            ).fetchall()
            for r in rows:
                entry: dict[str, Any] = {"type": "public-key", "id": str(r["credential_id"])}
                if r["transports"]:
                    entry["transports"] = [t for t in str(r["transports"]).split(",") if t]
                allow_credentials.append(entry)
        conn.execute(
            """
            INSERT INTO webauthn_challenges (
                challenge_hash, flow, user_id, email, rp_id, expected_origin, created_utc, expires_at
            )
            VALUES (?, 'login', NULL, ?, ?, ?, ?, ?)
            """,
            (challenge_hash, norm_email, rp_id, expected_origin, now_iso, now + PASSKEY_CHALLENGE_TTL_SECONDS),
        )

    return {
        "challenge": challenge_b64,
        "rpId": rp_id,
        "timeout": 120000,
        "userVerification": "preferred",
        "allowCredentials": allow_credentials,
    }


def finish_passkey_login(
    auth_hook: Any,
    *,
    credential: dict[str, Any],
    rp_id: str,
    expected_origin: str,
    user_agent: str = "",
    ip_addr: str = "",
) -> tuple[str, dict[str, Any]]:
    """Verify a WebAuthn assertion signature and mint a 7-day session cookie."""
    response_obj = credential.get("response") if isinstance(credential, dict) else None
    if not isinstance(response_obj, dict):
        raise PasskeyError("Missing passkey assertion response.")

    raw_cred_id = str(credential.get("rawId") or credential.get("id") or "").strip()
    cred_id_b64 = b64u_encode(b64u_decode(raw_cred_id, field_name="id"))
    client_data_bytes = b64u_decode(response_obj.get("clientDataJSON", ""), field_name="clientDataJSON")
    auth_data_bytes = b64u_decode(response_obj.get("authenticatorData", ""), field_name="authenticatorData")
    sig_bytes = b64u_decode(response_obj.get("signature", ""), field_name="signature")

    challenge_b64 = _parse_and_verify_client_data(
        client_data_bytes,
        expected_type="webauthn.get",
        expected_origin=expected_origin,
    )
    challenge_hash = sha256_hex(challenge_b64)
    auth_info = parse_authenticator_data(auth_data_bytes, expect_attested=False)

    if not hmac.compare_digest(auth_info["rp_id_hash"], hashlib.sha256(rp_id.encode("utf-8")).digest()):
        raise PasskeyError("Passkey RP ID mismatch.")
    if not auth_info["up"]:
        raise PasskeyError("User presence flag not set by authenticator.")

    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()

    with auth_hook._tx_immediate() as conn:
        conn.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now,))
        ch = conn.execute(
            "SELECT * FROM webauthn_challenges WHERE challenge_hash = ?",
            (challenge_hash,),
        ).fetchone()
        if not ch or ch["flow"] != "login":
            raise PasskeyError("Invalid or expired passkey login challenge. Try again.")
        if ch["rp_id"] != rp_id or ch["expected_origin"] != expected_origin:
            raise PasskeyError("Passkey login context mismatch.")
        conn.execute("DELETE FROM webauthn_challenges WHERE challenge_hash = ?", (challenge_hash,))

        pk_row = conn.execute(
            """
            SELECT pk.id AS pk_id, pk.user_id, pk.public_key_cose, pk.alg, pk.sign_count, u.active
            FROM user_passkeys pk
            JOIN users u ON u.id = pk.user_id
            WHERE pk.credential_id = ?
            """,
            (cred_id_b64,),
        ).fetchone()
        if not pk_row or not pk_row["active"]:
            raise PasskeyError("Passkey not recognized or account is disabled.")

        signed_payload = auth_data_bytes + hashlib.sha256(client_data_bytes).digest()
        if not verify_cose_signature(bytes(pk_row["public_key_cose"]), signed_payload, sig_bytes):
            raise PasskeyError("Passkey cryptographic verification failed.")

        prev_count = int(pk_row["sign_count"])
        new_count = int(auth_info["sign_count"])
        # Per W3C WebAuthn §7.2: synced passkeys (iCloud Keychain, Google Password Manager) report 0.
        if (prev_count > 0 or new_count > 0) and new_count <= prev_count:
            raise PasskeyError("Passkey sign counter did not advance (possible cloned credential).")

        conn.execute(
            "UPDATE user_passkeys SET sign_count = ?, last_used_utc = ? WHERE id = ?",
            (new_count, now_iso, pk_row["pk_id"]),
        )
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (pk_row["user_id"],)).fetchone()
        return auth_hook._insert_session_in_tx(conn, user_row, user_agent=user_agent, ip_addr=ip_addr)


def list_user_passkeys(auth_hook: Any, user_id: int) -> list[dict[str, Any]]:
    with auth_hook._tx() as conn:
        rows = conn.execute(
            """
            SELECT id, label, alg, transports, created_utc, last_used_utc
            FROM user_passkeys
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (int(user_id),),
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": int(r["id"]),
                    "label": str(r["label"]),
                    "alg": int(r["alg"]),
                    "transports": [t for t in str(r["transports"] or "").split(",") if t],
                    "created_utc": r["created_utc"],
                    "last_used_utc": r["last_used_utc"],
                }
            )
        return out


def delete_user_passkey(auth_hook: Any, user_id: int, passkey_id: int) -> bool:
    with auth_hook._tx_immediate() as conn:
        user_row = conn.execute("SELECT id, password_hash FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not user_row:
            raise PasskeyError("Account not found.")
        target = conn.execute(
            "SELECT id FROM user_passkeys WHERE id = ? AND user_id = ?",
            (int(passkey_id), int(user_id)),
        ).fetchone()
        if not target:
            return False
        remaining_pk = conn.execute(
            "SELECT COUNT(*) FROM user_passkeys WHERE user_id = ? AND id != ?",
            (int(user_id), int(passkey_id)),
        ).fetchone()[0]
        oauth_count = conn.execute(
            "SELECT COUNT(*) FROM oauth_identities WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()[0]
        if not user_row["password_hash"] and remaining_pk == 0 and oauth_count == 0:
            raise PasskeyError(
                "Add another passkey, link Google/GitHub, or set an optional password before removing your last sign-in method."
            )
        conn.execute(
            "DELETE FROM user_passkeys WHERE id = ? AND user_id = ?",
            (int(passkey_id), int(user_id)),
        )
        return True

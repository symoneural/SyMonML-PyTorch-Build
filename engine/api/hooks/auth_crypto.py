"""Pure-stdlib cryptographic hashing and canonical input validation for auth."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 256

_EMAIL_RE = re.compile(
    r"^(?=.{3,254}$)(?=.{1,64}@)[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_SLUG_RE = re.compile(r"^/[a-z0-9][a-z0-9/_-]{0,63}$")


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash any UTF-8 password verbatim (all characters, symbols, spaces, Unicode) with scrypt."""
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LEN} characters long.")
    if len(password) > MAX_PASSWORD_LEN:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LEN} characters long.")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    if not password or len(password) > MAX_PASSWORD_LEN:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


def normalize_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email address: {email}")
    local, domain = cleaned.split("@", 1)
    if local.startswith(".") or local.endswith(".") or ".." in local or ".." in domain:
        raise ValueError(f"Invalid email address: {email}")
    tld = domain.rsplit(".", 1)[-1]
    if len(tld) < 2 or not tld.isalpha():
        raise ValueError(f"Invalid email address: {email}")
    return cleaned


def normalize_route_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    cleaned = cleaned.rstrip("/") or "/"
    if cleaned != "/" and not _SLUG_RE.match(cleaned):
        raise ValueError(f"Invalid route path '{slug}' (use lowercase letters, digits, -, _, /).")
    return cleaned

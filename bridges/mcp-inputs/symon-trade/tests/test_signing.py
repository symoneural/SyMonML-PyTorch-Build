"""Verify the KALSHI-ACCESS-* signing against freshly generated keys.

We sign a request, then independently reconstruct the exact signed string
(timestamp + METHOD + path) and verify the signature with the public key — for
both Ed25519 and RSA-PSS. This is the one piece that *must* be byte-exact.
"""
import asyncio
import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from symon_trade.auth.keysigner import KalshiKeySigner


def _ed25519_pem():
    key = ed25519.Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return key, pem


def _rsa_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,  # PKCS#1 'BEGIN RSA PRIVATE KEY'
        serialization.NoEncryption(),
    )
    return key, pem


def test_canonical_path():
    assert KalshiKeySigner.canonical_path("/markets?foo=1&bar=2") == "/trade-api/v2/markets"
    assert KalshiKeySigner.canonical_path("/portfolio/balance") == "/trade-api/v2/portfolio/balance"
    assert KalshiKeySigner.canonical_path("/trade-api/v2/exchange/status") == "/trade-api/v2/exchange/status"


def test_ed25519_signature_verifies():
    key, pem = _ed25519_pem()
    signer = KalshiKeySigner("KEYID", pem)
    assert signer.key_kind == "ed25519"
    headers = asyncio.run(signer.headers("GET", "/trade-api/v2/portfolio/balance"))
    assert headers["KALSHI-ACCESS-KEY"] == "KEYID"
    ts = headers["KALSHI-ACCESS-TIMESTAMP"]
    msg = f"{ts}GET/trade-api/v2/portfolio/balance".encode()
    sig = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
    key.public_key().verify(sig, msg)  # raises InvalidSignature on mismatch


def test_rsa_pss_signature_verifies():
    key, pem = _rsa_pem()
    signer = KalshiKeySigner("KEYID", pem)
    assert signer.key_kind == "rsa"
    headers = asyncio.run(signer.headers("POST", "/portfolio/events/orders"))
    ts = headers["KALSHI-ACCESS-TIMESTAMP"]
    msg = f"{ts}POST/trade-api/v2/portfolio/events/orders".encode()
    sig = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
    key.public_key().verify(
        sig, msg,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=hashes.SHA256().digest_size),
        hashes.SHA256(),
    )


def test_logout_disables_signing():
    _, pem = _ed25519_pem()
    signer = KalshiKeySigner("KEYID", pem)
    assert signer.is_authenticated
    asyncio.run(signer.logout())
    assert not signer.is_authenticated
    with pytest.raises(RuntimeError):
        asyncio.run(signer.headers("GET", "/trade-api/v2/portfolio/balance"))


def test_rejects_unknown_key_type():
    with pytest.raises(Exception):
        KalshiKeySigner("KEYID", "-----BEGIN PRIVATE KEY-----\nnotakey\n-----END PRIVATE KEY-----\n")

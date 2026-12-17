# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""End-to-end cryptographic and HTTP verification for:
  1. Symon Host Keyring (RFC 8439 ChaCha20-Poly1305 AEAD official vector + host vault + legacy purge).
  2. W3C WebAuthn / FIDO2 Passkeys (ES256 NIST P-256 & RS256 cross-verified against live OpenSSL 3).
  3. Passwordless Email Sign-In Links (auto-provision customer with password_hash=NULL, single-use replay guard).
  4. Password Erasure (DELETE /api/auth/password with self-lockout guard) + full-character optional passwords.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import engine.api.app as api_app
from engine.api.hooks import auth_crypto, email_hook, passkey_auth as pk, runtime_env_store, symon_keyring as kr
from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import BillingLedgerHook


def _cbor_uint(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([(major << 5) | value])
    if value < 256:
        return bytes([(major << 5) | 24, value])
    if value < 65536:
        return bytes([(major << 5) | 25]) + struct.pack(">H", value)
    return bytes([(major << 5) | 26]) + struct.pack(">I", value)


def _cbor_encode(val) -> bytes:
    if isinstance(val, int):
        if val >= 0:
            return _cbor_uint(0, val)
        return _cbor_uint(1, -1 - val)
    if isinstance(val, bytes):
        return _cbor_uint(2, len(val)) + val
    if isinstance(val, str):
        raw = val.encode("utf-8")
        return _cbor_uint(3, len(raw)) + raw
    if isinstance(val, dict):
        out = bytearray(_cbor_uint(5, len(val)))
        for k, v in val.items():
            out.extend(_cbor_encode(k))
            out.extend(_cbor_encode(v))
        return bytes(out)
    raise TypeError(f"Unsupported CBOR test type: {type(val)}")


def _openssl_generate_p256(tmp_dir: Path) -> tuple[Path, bytes, bytes]:
    priv = tmp_dir / "p256.pem"
    subprocess.run(
        ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(priv)],
        check=True,
        capture_output=True,
    )
    txt = subprocess.run(
        ["openssl", "ec", "-in", str(priv), "-text", "-noout"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r"pub:\s*((?:[0-9a-fA-F]{2}:?\s*)+)", txt)
    assert m is not None, txt
    hex_bytes = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", m.group(1)))
    assert len(hex_bytes) == 65 and hex_bytes[0] == 0x04
    return priv, hex_bytes[1:33], hex_bytes[33:65]


def _openssl_generate_rsa2048(tmp_dir: Path) -> tuple[Path, bytes, bytes]:
    priv = tmp_dir / "rsa2048.pem"
    subprocess.run(
        ["openssl", "genrsa", "-out", str(priv), "2048"],
        check=True,
        capture_output=True,
    )
    mod_hex = subprocess.run(
        ["openssl", "rsa", "-in", str(priv), "-modulus", "-noout"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip().split("=", 1)[1]
    n_bytes = bytes.fromhex(mod_hex)
    e_bytes = (65537).to_bytes(3, "big")
    return priv, n_bytes, e_bytes


def _openssl_sign_sha256(priv_pem: Path, message: bytes) -> bytes:
    proc = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(priv_pem)],
        input=message,
        check=True,
        capture_output=True,
    )
    return proc.stdout


class SymonKeyringCryptoTests(unittest.TestCase):
    def test_01_rfc8439_section_2_8_2_official_aead_vector(self) -> None:
        """Exact IETF RFC 8439 §2.8.2 ChaCha20-Poly1305 AEAD test vector."""
        key = bytes.fromhex("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f")
        nonce = bytes.fromhex("070000004041424344454647")
        aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
        pt = (
            b"Ladies and Gentlemen of the class of '99: "
            b"If I could offer you only one tip for the future, sunscreen would be it."
        )
        expected_ct = bytes.fromhex(
            "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6"
            "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36"
            "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc"
            "3ff4def08e4b7a9de576d26586cec64b6116"
        )
        expected_tag = bytes.fromhex("1ae10b594f09e26a7e902ecbd0600691")

        ct, tag = kr.aead_chacha20_poly1305_encrypt(key, nonce, pt, aad=aad)
        self.assertEqual(ct, expected_ct)
        self.assertEqual(tag, expected_tag)
        self.assertEqual(kr.aead_chacha20_poly1305_decrypt(key, nonce, ct, tag, aad=aad), pt)

        # Tampered tag or AAD MUST fail closed
        bad_tag = bytes([tag[0] ^ 0xFF]) + tag[1:]
        with self.assertRaises(kr.KeyringError):
            kr.aead_chacha20_poly1305_decrypt(key, nonce, ct, bad_tag, aad=aad)
        with self.assertRaises(kr.KeyringError):
            kr.aead_chacha20_poly1305_decrypt(key, nonce, ct, tag, aad=aad + b"x")

    def test_02_keyring_encrypts_secrets_and_purges_legacy_plaintext_env(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "symon-cfg"
            cfg_dir.mkdir()
            legacy_file = cfg_dir / "github_oauth.env"
            legacy_file.write_text("SYMON_GITHUB_OAUTH_CLIENT_ID=old\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"SYMON_CONFIG_DIR": str(cfg_dir)}, clear=False):
                secret_val = "ghs_vault_only_secret_987654321"
                vault_path = runtime_env_store.save_runtime_env_file(
                    "github_oauth.env",
                    {
                        "SYMON_GITHUB_OAUTH_CLIENT_ID": "Iv23liKeyringTest",
                        "SYMON_GITHUB_OAUTH_CLIENT_SECRET": secret_val,
                    },
                )
                self.assertEqual(vault_path.name, "keyring.vault")
                self.assertEqual(vault_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual((cfg_dir / ".keyring.key").stat().st_mode & 0o777, 0o600)
                self.assertFalse(legacy_file.exists(), "Legacy plaintext .env file must be removed on keyring save")
                self.assertNotIn(secret_val, vault_path.read_text(encoding="utf-8"))

                loaded = runtime_env_store.read_runtime_env_file("github_oauth.env")
                self.assertIsNotNone(loaded)
                self.assertEqual(loaded["SYMON_GITHUB_OAUTH_CLIENT_ID"], "Iv23liKeyringTest")
                self.assertEqual(loaded["SYMON_GITHUB_OAUTH_CLIENT_SECRET"], secret_val)

                st = runtime_env_store.runtime_keyring_status()
                self.assertEqual(st["backend"], "symon_keyring_aead")
                self.assertTrue(st["vault_initialized"])
                self.assertIn("github_oauth", st["namespaces"])


class PasswordlessAuthEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.auth_db = self.tmp_dir / "auth.sqlite3"
        self.billing_db = self.tmp_dir / "billing.sqlite3"
        self.orig_auth = api_app.auth_hook
        self.orig_billing = api_app.billing_hook
        api_app.auth_hook = AuthAccessHook(db_path=self.auth_db)
        api_app.billing_hook = BillingLedgerHook(db_path=self.billing_db)
        self.client = TestClient(api_app.app)

    def tearDown(self) -> None:
        api_app.auth_hook = self.orig_auth
        api_app.billing_hook = self.orig_billing
        self._tmp.cleanup()

    def _build_attestation(self, rp_id: str, cred_id: bytes, cose_key: dict, sign_count: int = 1) -> bytes:
        rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
        flags = bytes([0x41])  # UP | AT
        count = struct.pack(">I", sign_count)
        aaguid = b"\x00" * 16
        cred_len = struct.pack(">H", len(cred_id))
        cose_bytes = _cbor_encode(cose_key)
        auth_data = rp_hash + flags + count + aaguid + cred_len + cred_id + cose_bytes
        return _cbor_encode({"fmt": "none", "attStmt": {}, "authData": auth_data})

    def test_01_passkey_es256_passwordless_signup_login_and_replay_guard(self) -> None:
        priv_pem, x_bytes, y_bytes = _openssl_generate_p256(self.tmp_dir)
        headers = {"X-Forwarded-Proto": "https", "Host": "symoneural.com"}
        origin = "https://symoneural.com"
        rp_id = "symoneural.com"
        cred_id = b"symon-es256-cred-001"
        cose_key = {1: 2, 3: -7, -1: 1, -2: x_bytes, -3: y_bytes}

        # 1. Start passwordless signup with Passkey (zero password ever provided)
        opt = self.client.post(
            "/api/auth/passkeys/register/options",
            json={"email": "zero.pw@example.test"},
            headers=headers,
        )
        self.assertEqual(opt.status_code, 200, opt.text)
        opts = opt.json()["options"]
        self.assertEqual(opts["rp"]["id"], rp_id)
        self.assertEqual(opts["attestation"], "none")

        client_data = json.dumps(
            {"type": "webauthn.create", "challenge": opts["challenge"], "origin": origin, "crossOrigin": False}
        ).encode("utf-8")
        att_obj = self._build_attestation(rp_id, cred_id, cose_key, sign_count=1)

        reg = self.client.post(
            "/api/auth/passkeys/register/verify",
            json={
                "label": "iPhone Face ID",
                "credential": {
                    "id": pk.b64u_encode(cred_id),
                    "rawId": pk.b64u_encode(cred_id),
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": pk.b64u_encode(client_data),
                        "attestationObject": pk.b64u_encode(att_obj),
                        "transports": ["internal", "hybrid"],
                    },
                },
            },
            headers=headers,
        )
        self.assertEqual(reg.status_code, 200, reg.text)
        body = reg.json()
        self.assertTrue(body["created_user"])
        self.assertFalse(body["user"]["has_password"], "Passkey signup must store ZERO password")
        self.assertEqual(body["user"]["passkey_count"], 1)
        self.assertIn(SESSION_COOKIE_NAME, reg.cookies)

        # 2. Discoverable 1-tap Passkey sign-in verified against real OpenSSL P-256 signature
        lopt = self.client.post("/api/auth/passkeys/login/options", json={}, headers=headers)
        self.assertEqual(lopt.status_code, 200)
        lchallenge = lopt.json()["options"]["challenge"]

        login_cd = json.dumps(
            {"type": "webauthn.get", "challenge": lchallenge, "origin": origin, "crossOrigin": False}
        ).encode("utf-8")
        auth_data = hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([0x05]) + struct.pack(">I", 2)
        sig = _openssl_sign_sha256(priv_pem, auth_data + hashlib.sha256(login_cd).digest())

        lres = self.client.post(
            "/api/auth/passkeys/login/verify",
            json={
                "credential": {
                    "id": pk.b64u_encode(cred_id),
                    "rawId": pk.b64u_encode(cred_id),
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": pk.b64u_encode(login_cd),
                        "authenticatorData": pk.b64u_encode(auth_data),
                        "signature": pk.b64u_encode(sig),
                    },
                }
            },
            headers=headers,
        )
        self.assertEqual(lres.status_code, 200, lres.text)
        self.assertEqual(lres.json()["user"]["email"], "zero.pw@example.test")
        self.assertIn(SESSION_COOKIE_NAME, lres.cookies)

        # 3. Single-use challenge replay MUST be rejected
        replay = self.client.post(
            "/api/auth/passkeys/login/verify",
            json={
                "credential": {
                    "id": pk.b64u_encode(cred_id),
                    "rawId": pk.b64u_encode(cred_id),
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": pk.b64u_encode(login_cd),
                        "authenticatorData": pk.b64u_encode(auth_data),
                        "signature": pk.b64u_encode(sig),
                    },
                }
            },
            headers=headers,
        )
        self.assertEqual(replay.status_code, 401)

        # 4. Cloned sign_count regression (2 -> 2) MUST be rejected
        lopt2 = self.client.post("/api/auth/passkeys/login/options", json={}, headers=headers)
        cd2 = json.dumps(
            {"type": "webauthn.get", "challenge": lopt2.json()["options"]["challenge"], "origin": origin}
        ).encode("utf-8")
        ad_stale = hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([0x05]) + struct.pack(">I", 2)
        sig2 = _openssl_sign_sha256(priv_pem, ad_stale + hashlib.sha256(cd2).digest())
        clone_attempt = self.client.post(
            "/api/auth/passkeys/login/verify",
            json={
                "credential": {
                    "id": pk.b64u_encode(cred_id),
                    "response": {
                        "clientDataJSON": pk.b64u_encode(cd2),
                        "authenticatorData": pk.b64u_encode(ad_stale),
                        "signature": pk.b64u_encode(sig2),
                    },
                }
            },
            headers=headers,
        )
        self.assertEqual(clone_attempt.status_code, 401)
        self.assertIn("counter", clone_attempt.json()["detail"].lower())

        # 5. Cannot delete last passkey when no password or OAuth link exists (self-lockout guard)
        sess_cookie = {SESSION_COOKIE_NAME: lres.cookies[SESSION_COOKIE_NAME]}
        pks = self.client.get("/api/auth/passkeys", cookies=sess_cookie).json()["passkeys"]
        self.assertEqual(len(pks), 1)
        del_last = self.client.delete(f"/api/auth/passkeys/{pks[0]['id']}", cookies=sess_cookie)
        self.assertEqual(del_last.status_code, 400)

    def test_02_passkey_rs256_cross_verified_against_openssl(self) -> None:
        priv_pem, n_bytes, e_bytes = _openssl_generate_rsa2048(self.tmp_dir)
        msg = b"symon-webauthn-rs256-challenge-payload"
        sig = _openssl_sign_sha256(priv_pem, msg)
        cose_bytes = _cbor_encode({1: 3, 3: -257, -1: n_bytes, -2: e_bytes})
        self.assertTrue(pk.verify_cose_signature(cose_bytes, msg, sig))
        self.assertFalse(pk.verify_cose_signature(cose_bytes, msg + b"!", sig))

    def test_03_magic_link_passwordless_signup_and_single_use(self) -> None:
        sent_urls: list[str] = []
        clean_env = {
            "SYMON_CONFIG_DIR": str(self.tmp_dir / "cfg"),
            "SYMON_RESEND_API_KEY": "re_test_magic_link_key",
            "SYMON_PUBLIC_BASE_URL": "https://symoneural.com",
        }
        with mock.patch.dict(os.environ, clean_env, clear=False):
            with mock.patch.object(
                email_hook,
                "_send_via_resend",
                side_effect=lambda cfg, **kw: sent_urls.append(kw["text_body"]),
            ):
                req = self.client.post(
                    "/api/auth/magic-link/request",
                    json={"email": "magic.user@example.test", "next_path": "/symonchat/"},
                )
                self.assertEqual(req.status_code, 200, req.text)
                self.assertEqual(len(sent_urls), 1)
                m = re.search(r"token=([A-Za-z0-9_\-]+)", sent_urls[0])
                self.assertIsNotNone(m, sent_urls[0])
                token = m.group(1)

                # Redeem via 1-click GET redirect
                red = self.client.get(
                    f"/api/auth/magic-link/verify?token={token}",
                    follow_redirects=False,
                )
                self.assertEqual(red.status_code, 303)
                self.assertEqual(red.headers["location"], "/symonchat/")
                self.assertIn(SESSION_COOKIE_NAME, red.cookies)

                me = self.client.get("/api/auth/me", cookies={SESSION_COOKIE_NAME: red.cookies[SESSION_COOKIE_NAME]}).json()
                self.assertTrue(me["authenticated"])
                self.assertEqual(me["user"]["email"], "magic.user@example.test")
                self.assertFalse(me["user"]["has_password"])

                # Replay of same magic link must fail
                replay = self.client.post("/api/auth/magic-link/verify", json={"token": token})
                self.assertEqual(replay.status_code, 401)

    def test_04_password_removal_and_every_character_optional_password(self) -> None:
        # 1. Start with a passworded account and verify lockout guard blocks removal with no alternative method
        raw_tok, user = api_app.auth_hook.register_customer("chars@example.test", "InitialPass!1")
        hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={raw_tok}"}
        with mock.patch.dict(os.environ, {"SYMON_CONFIG_DIR": str(self.tmp_dir / "emptycfg"), "SYMON_RESEND_API_KEY": "", "SYMON_SMTP_HOST": ""}, clear=False):
            blocked = self.client.delete("/api/auth/password", headers=hdr)
            self.assertEqual(blocked.status_code, 400)

        # 2. Register a Passkey for this user -> now DELETE /api/auth/password succeeds and wipes password_hash!
        priv_pem, x_bytes, y_bytes = _openssl_generate_p256(self.tmp_dir)
        pk_hdr = {**hdr, "X-Forwarded-Proto": "https", "Host": "symoneural.com"}
        opt = self.client.post("/api/auth/passkeys/register/options", json={}, headers=pk_hdr).json()["options"]
        cd = json.dumps({"type": "webauthn.create", "challenge": opt["challenge"], "origin": "https://symoneural.com"}).encode("utf-8")
        att = self._build_attestation("symoneural.com", b"cred-remove-pw", {1: 2, 3: -7, -1: 1, -2: x_bytes, -3: y_bytes})
        r = self.client.post(
            "/api/auth/passkeys/register/verify",
            json={"label": "Mac", "credential": {"id": pk.b64u_encode(b"cred-remove-pw"), "response": {"clientDataJSON": pk.b64u_encode(cd), "attestationObject": pk.b64u_encode(att)}}},
            headers=pk_hdr,
        )
        self.assertEqual(r.status_code, 200, r.text)

        rem = self.client.delete("/api/auth/password", headers=hdr)
        self.assertEqual(rem.status_code, 200, rem.text)
        self.assertTrue(rem.json()["removed"])
        self.assertFalse(rem.json()["user"]["has_password"])

        # 3. Optional password capability: passwordless user sets a password with EVERY character type
        #    (leading/trailing spaces, every ASCII punctuation symbol, quotes, backslashes, Unicode & emoji)
        every_char_pw = "  !@#$%^&*()_+-=[]{}|;':\",./<>?`~\\ 09Az 🔐αβγ🚀  "
        set_pw = self.client.post(
            "/api/auth/change-password",
            json={"current_password": "", "new_password": every_char_pw},
            headers=hdr,
        )
        self.assertEqual(set_pw.status_code, 200, set_pw.text)

        # Exact verbatim match logs in; stripped/mutated variant fails!
        ok_login = self.client.post("/api/auth/login", json={"email": "chars@example.test", "password": every_char_pw})
        self.assertEqual(ok_login.status_code, 200, ok_login.text)
        stripped_login = self.client.post("/api/auth/login", json={"email": "chars@example.test", "password": every_char_pw.strip()})
        self.assertEqual(stripped_login.status_code, 401)

        # Oversized DoS password (>256 chars) is rejected cleanly
        with self.assertRaises(ValueError):
            auth_crypto.hash_password("A" * 257)


if __name__ == "__main__":
    unittest.main(verbosity=2)

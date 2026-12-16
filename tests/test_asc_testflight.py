#!/usr/bin/env python3
"""Offline unit tests for scripts/asc_testflight.py using ephemeral throwaway keys & mocked HTTP."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import asc_testflight as asc  # noqa: E402


class _FakeResp:
    def __init__(self, status_code: int = 200, body: Any = None) -> None:
        self.status_code = status_code
        self._body = body
        self.content = b"" if body is None else json.dumps(body).encode("utf-8")
        self.text = self.content.decode("utf-8")

    def json(self) -> Any:
        return self._body


class AscTestFlightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_dir = Path(self.tmp.name)
        self.priv_key = self.tmp_dir / "AuthKey_TESTKEY123.p8"
        self.pub_key = self.tmp_dir / "pub.pem"
        subprocess.run(
            ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(self.priv_key)],
            check=True,
            capture_output=True,
        )
        os.chmod(self.priv_key, 0o600)
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.priv_key), "-pubout", "-out", str(self.pub_key)],
            check=True,
            capture_output=True,
        )
        self.creds = asc.AscCredentials(
            issuer_id="11111111-2222-3333-4444-555555555555",
            key_id="TESTKEY123",
            private_key_path=self.priv_key,
        )

    def test_es256_jwt_structure_and_p1363_signature_length(self) -> None:
        tok = asc.sign_es256_jwt(self.creds, now=1765800000, ttl_seconds=600)
        parts = tok.split(".")
        self.assertEqual(len(parts), 3)

        def _dec(s: str) -> bytes:
            return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

        hdr = json.loads(_dec(parts[0]))
        body = json.loads(_dec(parts[1]))
        sig = _dec(parts[2])
        self.assertEqual(hdr, {"alg": "ES256", "kid": "TESTKEY123", "typ": "JWT"})
        self.assertEqual(body["iss"], self.creds.issuer_id)
        self.assertEqual(body["aud"], "appstoreconnect-v1")
        self.assertEqual(body["exp"] - body["iat"], 600)
        self.assertEqual(len(sig), 64)

        # Re-wrap IEEE P1363 R||S into DER and verify cryptographically with OpenSSL against pub_key
        def _der_int(raw32: bytes) -> bytes:
            stripped = raw32.lstrip(b"\x00") or b"\x00"
            if stripped[0] & 0x80:
                stripped = b"\x00" + stripped
            return bytes([0x02, len(stripped)]) + stripped

        der_body = _der_int(sig[:32]) + _der_int(sig[32:])
        der_sig = bytes([0x30, len(der_body)]) + der_body
        sig_file = self.tmp_dir / "sig.der"
        sig_file.write_bytes(der_sig)
        verify = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(self.pub_key), "-signature", str(sig_file)],
            input=f"{parts[0]}.{parts[1]}".encode("ascii"),
            capture_output=True,
            check=False,
        )
        self.assertEqual(verify.returncode, 0, verify.stderr.decode())

    def test_resolve_credentials_refuses_insecure_key_permissions(self) -> None:
        env_file = self.tmp_dir / "asc.env"
        env_file.write_text(
            f"ASC_ISSUER_ID=iss-1\nASC_KEY_ID=KEY1\nASC_PRIVATE_KEY_PATH={self.priv_key}\n",
            encoding="utf-8",
        )
        os.chmod(self.priv_key, 0o644)
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in ("ASC_ISSUER_ID", "ASC_KEY_ID", "ASC_PRIVATE_KEY_PATH"):
                os.environ.pop(k, None)
            with self.assertRaises(asc.AscError) as ctx:
                asc.resolve_credentials(env_file)
        self.assertIn("insecure permissions", str(ctx.exception))

        os.chmod(self.priv_key, 0o600)
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in ("ASC_ISSUER_ID", "ASC_KEY_ID", "ASC_PRIVATE_KEY_PATH"):
                os.environ.pop(k, None)
            loaded = asc.resolve_credentials(env_file)
        self.assertEqual(loaded.key_id, "KEY1")

    def test_upload_status_and_crashes_mocked_rest_flow(self) -> None:
        ipa = self.tmp_dir / "SymonControl.ipa"
        ipa.write_bytes(b"PK\x03\x04fake-ipa-payload-bytes-0123456789")
        calls: list[tuple[str, str]] = []

        class _FakeSession:
            def request(self, method: str, url: str, **kwargs: Any) -> _FakeResp:
                calls.append((method, url))
                if method == "POST" and url.endswith("/v1/buildUploads"):
                    return _FakeResp(201, {"data": {"id": "up-1", "attributes": {"state": {"state": "AWAITING_UPLOAD"}}}})
                if method == "POST" and url.endswith("/v1/buildUploadFiles"):
                    return _FakeResp(
                        201,
                        {
                            "data": {
                                "id": "file-1",
                                "attributes": {
                                    "uploadOperations": [
                                        {
                                            "method": "PUT",
                                            "url": "https://upload.example.test/part0",
                                            "offset": 0,
                                            "length": ipa.stat().st_size,
                                            "requestHeaders": [{"name": "Content-Type", "value": "application/octet-stream"}],
                                        }
                                    ]
                                },
                            }
                        },
                    )
                if method == "PUT" and url == "https://upload.example.test/part0":
                    self.uploaded_bytes = kwargs.get("data")
                    return _FakeResp(200, None)
                if method == "PATCH" and url.endswith("/v1/buildUploadFiles/file-1"):
                    return _FakeResp(200, {"data": {"id": "file-1", "attributes": {"uploaded": True}}})
                if method == "GET" and url.endswith("/v1/buildUploads/up-1"):
                    return _FakeResp(200, {"data": {"id": "up-1", "attributes": {"state": {"state": "COMPLETE"}}}})
                if method == "GET" and url.endswith("/v1/builds"):
                    return _FakeResp(
                        200,
                        {
                            "data": [
                                {
                                    "id": "bld-42",
                                    "attributes": {"version": "7", "processingState": "VALID", "expired": False},
                                    "relationships": {
                                        "betaAppReviewSubmission": {"data": {"type": "betaAppReviewSubmissions", "id": "rev-1"}},
                                        "buildBetaDetail": {"data": {"type": "buildBetaDetails", "id": "det-1"}},
                                    },
                                }
                            ],
                            "included": [
                                {"type": "betaAppReviewSubmissions", "id": "rev-1", "attributes": {"betaReviewState": "APPROVED"}},
                                {"type": "buildBetaDetails", "id": "det-1", "attributes": {"internalBuildState": "IN_BETA_TESTING", "externalBuildState": "READY_FOR_BETA_SUBMISSION"}},
                            ],
                        },
                    )
                if method == "GET" and url.endswith("/v1/builds/bld-42/diagnosticSignatures"):
                    return _FakeResp(200, {"data": [{"id": "sig-9", "attributes": {"diagnosticType": "CRASH", "signature": "EXC_BAD_ACCESS", "weight": 85.0}}]})
                if method == "GET" and url.endswith("/v1/diagnosticSignatures/sig-9/logs"):
                    return _FakeResp(200, {"productData": [{"signatureId": "sig-9", "diagnosticLogs": [{"callStackTree": []}]}]})
                if method == "GET" and url.endswith("/v1/builds/bld-42/betaFeedbackCrashSubmissions"):
                    return _FakeResp(200, {"data": [{"id": "fb-1", "attributes": {"deviceModel": "iPhone17,1", "osVersion": "18.4"}}]})
                raise AssertionError(f"Unexpected HTTP call: {method} {url}")

        sess = _FakeSession()
        client = asc.AppStoreConnectClient(self.creds, session=sess)  # type: ignore[arg-type]

        up = client.upload_ipa(
            app_id="6700000001",
            ipa_path=ipa,
            cf_bundle_short_version="1.0",
            cf_bundle_version="7",
            poll_interval_s=0.0,
        )
        self.assertEqual(up["build_upload_id"], "up-1")
        self.assertEqual(up["upload_state"]["state"], "COMPLETE")
        self.assertEqual(sess.uploaded_bytes, ipa.read_bytes())

        statuses = client.list_build_status(app_id="6700000001")
        self.assertEqual(len(statuses), 1)
        self.assertEqual(statuses[0]["processing_state"], "VALID")
        self.assertEqual(statuses[0]["beta_review_state"], "APPROVED")

        crashes = client.fetch_crash_reports(build_id="bld-42")
        self.assertEqual(crashes["diagnostic_crash_signatures"][0]["signature"], "EXC_BAD_ACCESS")
        self.assertEqual(len(crashes["diagnostic_crash_signatures"][0]["logs"]), 1)
        self.assertEqual(crashes["beta_feedback_crash_submissions"][0]["deviceModel"], "iPhone17,1")


if __name__ == "__main__":
    unittest.main()

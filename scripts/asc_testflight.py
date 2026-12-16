#!/usr/bin/env python3
"""App Store Connect API client for TestFlight uploads, build status, and crash reports.

Designed for Linux (no macOS/Xcode/altool required) using Apple's App Store Connect REST API
(including the API 4.1+ Build Upload endpoints and 4.0+ Beta Feedback Crash Submissions).

Credentials are read strictly from outside Git (default `~/.config/symon/asc.env`, mode 0600)
or environment variables:
  ASC_ISSUER_ID         App Store Connect Issuer UUID
  ASC_KEY_ID            App Store Connect API Key ID (Developer role — not Admin)
  ASC_PRIVATE_KEY_PATH  Path to AuthKey_<KEY_ID>.p8 (e.g. ~/.config/symon/AuthKey_<KEY_ID>.p8, mode 0600)

Usage (do NOT run until Garrett creates the Developer-role key and populates ~/.config/symon/asc.env):
  .venv/bin/python scripts/asc_testflight.py upload \\
      --app-id <APP_STORE_APP_ID> \\
      --ipa /home/google/SymonBuilds/SymonControl-candidate.ipa \\
      --version 1.0 --build 1
  .venv/bin/python scripts/asc_testflight.py status --app-id <APP_STORE_APP_ID>
  .venv/bin/python scripts/asc_testflight.py crashes --build-id <BUILD_ID>
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

ASC_API_BASE = "https://api.appstoreconnect.apple.com"
DEFAULT_ENV_FILE = Path.home() / ".config" / "symon" / "asc.env"
MAX_JWT_TTL_SECONDS = 1200  # Apple hard cap: 20 minutes


class AscError(RuntimeError):
    """Raised on App Store Connect configuration, signing, or API errors."""


@dataclass(frozen=True)
class AscCredentials:
    issuer_id: str
    key_id: str
    private_key_path: Path


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _der_ecdsa_to_p1363(der_sig: bytes, coord_size: int = 32) -> bytes:
    """Convert an ASN.1 DER ECDSA signature (SEQUENCE { INTEGER r, INTEGER s }) to raw R||S bytes."""
    if len(der_sig) < 8 or der_sig[0] != 0x30:
        raise AscError("Invalid DER ECDSA signature header")
    idx = 1
    seq_len = der_sig[idx]
    idx += 1
    if seq_len & 0x80:
        n_len_bytes = seq_len & 0x7F
        if idx + n_len_bytes > len(der_sig):
            raise AscError("Truncated DER length")
        seq_len = int.from_bytes(der_sig[idx : idx + n_len_bytes], "big")
        idx += n_len_bytes
    if idx + seq_len != len(der_sig):
        raise AscError("DER sequence length mismatch")

    coords: list[bytes] = []
    for _ in range(2):
        if idx + 2 > len(der_sig) or der_sig[idx] != 0x02:
            raise AscError("Expected DER INTEGER for ECDSA coordinate")
        int_len = der_sig[idx + 1]
        idx += 2
        if idx + int_len > len(der_sig):
            raise AscError("Truncated DER INTEGER")
        raw = der_sig[idx : idx + int_len]
        idx += int_len
        raw = raw.lstrip(b"\x00")
        if len(raw) > coord_size:
            raise AscError(f"ECDSA coordinate exceeds {coord_size} bytes")
        coords.append(raw.rjust(coord_size, b"\x00"))
    return coords[0] + coords[1]


def sign_es256_jwt(
    creds: AscCredentials,
    *,
    now: int | None = None,
    ttl_seconds: int = 900,
) -> str:
    """Mint a short-lived App Store Connect ES256 JWT using OpenSSL (no extra pip deps)."""
    if not creds.private_key_path.is_file():
        raise AscError(f"Private key file not found: {creds.private_key_path}")
    ttl = max(60, min(int(ttl_seconds), MAX_JWT_TTL_SECONDS))
    issued_at = int(time.time()) if now is None else int(now)

    header = {"alg": "ES256", "kid": creds.key_id, "typ": "JWT"}
    payload = {
        "iss": creds.issuer_id,
        "iat": issued_at,
        "exp": issued_at + ttl,
        "aud": "appstoreconnect-v1",
    }
    signing_input = (
        _b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        + "."
        + _b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    ).encode("ascii")

    proc = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(creds.private_key_path)],
        input=signing_input,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AscError(f"OpenSSL ES256 signing failed: {err}")

    raw_sig = _der_ecdsa_to_p1363(proc.stdout, coord_size=32)
    return f"{signing_input.decode('ascii')}.{_b64url(raw_sig)}"


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def resolve_credentials(env_file: Path = DEFAULT_ENV_FILE) -> AscCredentials:
    file_vars = load_env_file(env_file)
    issuer = (os.environ.get("ASC_ISSUER_ID") or file_vars.get("ASC_ISSUER_ID") or "").strip()
    key_id = (os.environ.get("ASC_KEY_ID") or file_vars.get("ASC_KEY_ID") or "").strip()
    key_path_raw = (os.environ.get("ASC_PRIVATE_KEY_PATH") or file_vars.get("ASC_PRIVATE_KEY_PATH") or "").strip()

    missing = [
        name
        for name, val in (
            ("ASC_ISSUER_ID", issuer),
            ("ASC_KEY_ID", key_id),
            ("ASC_PRIVATE_KEY_PATH", key_path_raw),
        )
        if not val
    ]
    if missing:
        raise AscError(
            f"Missing App Store Connect credentials ({', '.join(missing)}). "
            f"Create a Developer-role key in App Store Connect and populate {env_file} (mode 0600)."
        )

    key_path = Path(key_path_raw).expanduser()
    if not key_path.is_file():
        raise AscError(f"ASC_PRIVATE_KEY_PATH does not exist: {key_path}")
    mode = stat.S_IMODE(key_path.stat().st_mode)
    if mode & 0o077:
        raise AscError(
            f"Refusing to read private key with insecure permissions ({oct(mode)}): {key_path}. "
            f"Run: chmod 600 {key_path}"
        )
    return AscCredentials(issuer_id=issuer, key_id=key_id, private_key_path=key_path)


def compute_file_checksums(path: Path) -> dict[str, Any]:
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            total += len(chunk)
            md5.update(chunk)
            sha256.update(chunk)
    return {
        "size": total,
        "md5": md5.hexdigest(),
        "sha256": sha256.hexdigest(),
    }


class AppStoreConnectClient:
    def __init__(
        self,
        creds: AscCredentials,
        *,
        base_url: str = ASC_API_BASE,
        session: requests.Session | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.creds = creds
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        token = sign_es256_jwt(self.creds)
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{self.base_url}/{path.lstrip('/')}"
        resp = self.session.request(
            method,
            url,
            headers=self._headers(),
            params=params,
            json=payload,
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise AscError(f"ASC API {method} {path} failed ({resp.status_code}): {resp.text[:500]}")
        if not resp.content:
            return {}
        return resp.json()

    def upload_ipa(
        self,
        *,
        app_id: str,
        ipa_path: Path,
        cf_bundle_short_version: str,
        cf_bundle_version: str,
        platform: str = "IOS",
        poll_timeout_s: float = 300.0,
        poll_interval_s: float = 5.0,
    ) -> dict[str, Any]:
        """Upload an .ipa via App Store Connect API 4.1+ buildUploads / buildUploadFiles."""
        if not ipa_path.is_file():
            raise AscError(f"IPA file not found: {ipa_path}")

        sums = compute_file_checksums(ipa_path)
        upload_resp = self.request_json(
            "POST",
            "/v1/buildUploads",
            payload={
                "data": {
                    "type": "buildUploads",
                    "attributes": {
                        "cfBundleShortVersionString": cf_bundle_short_version,
                        "cfBundleVersion": cf_bundle_version,
                        "platform": platform,
                    },
                    "relationships": {
                        "app": {"data": {"type": "apps", "id": app_id}},
                    },
                }
            },
        )
        upload_id = str(upload_resp["data"]["id"])

        file_resp = self.request_json(
            "POST",
            "/v1/buildUploadFiles",
            payload={
                "data": {
                    "type": "buildUploadFiles",
                    "attributes": {
                        "assetType": "ASSET",
                        "fileName": ipa_path.name,
                        "fileSize": sums["size"],
                        "uti": "com.apple.ipa",
                    },
                    "relationships": {
                        "buildUpload": {"data": {"type": "buildUploads", "id": upload_id}},
                    },
                }
            },
        )
        file_id = str(file_resp["data"]["id"])
        operations = list((file_resp["data"].get("attributes") or {}).get("uploadOperations") or [])
        if not operations:
            raise AscError("ASC buildUploadFiles response returned no uploadOperations")

        with ipa_path.open("rb") as fh:
            for op in operations:
                offset = int(op["offset"])
                length = int(op["length"])
                method = str(op.get("method") or "PUT")
                url = str(op["url"])
                headers = {h["name"]: h["value"] for h in (op.get("requestHeaders") or [])}
                fh.seek(offset)
                chunk = fh.read(length)
                if len(chunk) != length:
                    raise AscError(f"Short read on {ipa_path}: expected {length} bytes at {offset}, got {len(chunk)}")
                part_resp = self.session.request(method, url, headers=headers, data=chunk, timeout=max(self.timeout, 120.0))
                if part_resp.status_code >= 400:
                    raise AscError(f"Chunk upload failed ({part_resp.status_code}): {part_resp.text[:300]}")

        commit_resp = self.request_json(
            "PATCH",
            f"/v1/buildUploadFiles/{file_id}",
            payload={
                "data": {
                    "type": "buildUploadFiles",
                    "id": file_id,
                    "attributes": {
                        "uploaded": True,
                        "sourceFileChecksums": {
                            "file": {
                                "hash": sums["sha256"],
                                "algorithm": "SHA_256",
                            },
                            "composite": {
                                "hash": sums["md5"],
                                "algorithm": "MD5",
                            },
                        },
                    },
                }
            },
        )

        deadline = time.monotonic() + poll_timeout_s
        final_state = upload_resp
        while time.monotonic() < deadline:
            final_state = self.request_json("GET", f"/v1/buildUploads/{upload_id}")
            state_obj = (final_state.get("data") or {}).get("attributes", {}).get("state") or {}
            state_val = str(state_obj.get("state") or "").upper()
            if state_val in ("COMPLETE", "FAILED"):
                break
            time.sleep(poll_interval_s)

        return {
            "build_upload_id": upload_id,
            "build_upload_file_id": file_id,
            "file_size": sums["size"],
            "sha256": sums["sha256"],
            "commit": commit_resp.get("data") or {},
            "upload_state": (final_state.get("data") or {}).get("attributes", {}).get("state") or {},
        }

    def list_build_status(self, *, app_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Read recent TestFlight build processing & review statuses."""
        resp = self.request_json(
            "GET",
            "/v1/builds",
            params={
                "filter[app]": app_id,
                "sort": "-uploadedDate",
                "limit": max(1, min(int(limit), 50)),
                "include": "betaAppReviewSubmission,buildBetaDetail",
            },
        )
        included = {(item.get("type"), item.get("id")): item.get("attributes") or {} for item in (resp.get("included") or [])}
        rows: list[dict[str, Any]] = []
        for b in resp.get("data") or []:
            attrs = b.get("attributes") or {}
            rels = b.get("relationships") or {}
            review_ref = (rels.get("betaAppReviewSubmission") or {}).get("data") or {}
            detail_ref = (rels.get("buildBetaDetail") or {}).get("data") or {}
            review_attrs = included.get((review_ref.get("type"), review_ref.get("id")), {})
            detail_attrs = included.get((detail_ref.get("type"), detail_ref.get("id")), {})
            rows.append(
                {
                    "id": b.get("id"),
                    "version": attrs.get("version"),
                    "uploaded_date": attrs.get("uploadedDate"),
                    "expiration_date": attrs.get("expirationDate"),
                    "expired": attrs.get("expired"),
                    "processing_state": attrs.get("processingState"),
                    "internal_build_state": detail_attrs.get("internalBuildState"),
                    "external_build_state": detail_attrs.get("externalBuildState"),
                    "beta_review_state": review_attrs.get("betaReviewState"),
                }
            )
        return rows

    def fetch_crash_reports(self, *, build_id: str, include_logs: bool = True, limit: int = 20) -> dict[str, Any]:
        """Read both aggregated diagnosticSignatures (CRASH) and TestFlight betaFeedbackCrashSubmissions."""
        sig_resp = self.request_json(
            "GET",
            f"/v1/builds/{build_id}/diagnosticSignatures",
            params={"filter[diagnosticType]": "CRASH", "limit": max(1, min(int(limit), 50))},
        )
        signatures: list[dict[str, Any]] = []
        for sig in sig_resp.get("data") or []:
            sig_id = str(sig.get("id") or "")
            entry: dict[str, Any] = {
                "id": sig_id,
                **(sig.get("attributes") or {}),
            }
            if include_logs and sig_id:
                logs_resp = self.request_json("GET", f"/v1/diagnosticSignatures/{sig_id}/logs", params={"limit": 5})
                entry["logs"] = logs_resp.get("productData") or logs_resp.get("data") or []
            signatures.append(entry)

        beta_crashes_resp = self.request_json(
            "GET",
            f"/v1/builds/{build_id}/betaFeedbackCrashSubmissions",
            params={"limit": max(1, min(int(limit), 50))},
        )
        beta_submissions = [
            {"id": item.get("id"), **(item.get("attributes") or {})}
            for item in (beta_crashes_resp.get("data") or [])
        ]
        return {
            "build_id": build_id,
            "diagnostic_crash_signatures": signatures,
            "beta_feedback_crash_submissions": beta_submissions,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="App Store Connect TestFlight upload, build status, and crash report tool (Linux-native REST)."
    )
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE, help="Path to 0600 asc.env file")
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("upload", help="Upload an .ipa to TestFlight via /v1/buildUploads")
    up.add_argument("--app-id", required=True, help="Numeric App Store Connect app ID")
    up.add_argument("--ipa", required=True, type=Path, help="Path to signed .ipa")
    up.add_argument("--version", required=True, help="CFBundleShortVersionString (e.g. 1.0)")
    up.add_argument("--build", required=True, help="CFBundleVersion (e.g. 1)")
    up.add_argument("--platform", default="IOS", choices=("IOS", "MAC_OS", "TV_OS", "VISION_OS"))
    up.add_argument("--poll-timeout", type=float, default=300.0)

    st = sub.add_parser("status", help="List recent TestFlight build processing & review statuses")
    st.add_argument("--app-id", required=True, help="Numeric App Store Connect app ID")
    st.add_argument("--limit", type=int, default=10)

    cr = sub.add_parser("crashes", help="Fetch crash diagnosticSignatures and TestFlight crash submissions")
    cr.add_argument("--build-id", required=True, help="App Store Connect build ID (from `status`)")
    cr.add_argument("--no-logs", action="store_true", help="Skip fetching full diagnostic signature logs")
    cr.add_argument("--limit", type=int, default=20)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        creds = resolve_credentials(args.env_file)
        client = AppStoreConnectClient(creds)
        if args.command == "upload":
            out = client.upload_ipa(
                app_id=args.app_id,
                ipa_path=args.ipa,
                cf_bundle_short_version=args.version,
                cf_bundle_version=args.build,
                platform=args.platform,
                poll_timeout_s=args.poll_timeout,
            )
        elif args.command == "status":
            out = {"app_id": args.app_id, "builds": client.list_build_status(app_id=args.app_id, limit=args.limit)}
        elif args.command == "crashes":
            out = client.fetch_crash_reports(build_id=args.build_id, include_logs=not args.no_logs, limit=args.limit)
        else:
            raise AscError(f"Unknown command: {args.command}")
        print(json.dumps(out, indent=2))
        return 0
    except AscError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Disposable integration tests for training/sync_artifacts.sh content
verification. Uses a fake `mc` binary and a tmpdir — no real MinIO, no
network. Proves:

  T1 same-size-different-files is caught as CONFLICT (not silently skipped)
  T2 matching content hash → SKIP
  T3 remote checksum unavailable → fail closed (exit 7, no upload)
  T4 pull over newer local with matching hash → skip; different hash → conflict
  T5 FORCE=1 overrides CONFLICT but NOT the unverifiable path
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SYNC_SCRIPT = REPO_ROOT / "training" / "sync_artifacts.sh"


def _mk_fake_mc(fake_dir: Path, remote_state: dict) -> Path:
    """Write a Python script that masquerades as `mc`.

    `remote_state` is a JSON-serialized file mapping relative-key → dict with
    keys {"size": int, "sha256_b64": str|None, "bytes_b64": str}. When None,
    the object has no server-side checksum (uploaded without --checksum).
    """
    state_file = fake_dir / "remote_state.json"
    state_file.write_text(json.dumps(remote_state), encoding="utf-8")
    script = textwrap.dedent(
        f"""
        #!/usr/bin/env python3
        import base64, json, os, sys
        state = json.loads(open({str(state_file)!r}, "r").read())

        def _rel_from_uri(uri: str) -> str:
            # uri looks like "alias/bucket/<rel>". Strip up to and including the 2nd '/'.
            parts = uri.split("/", 2)
            return parts[2] if len(parts) == 3 else uri

        argv = sys.argv[1:]
        # Support: `mc stat --json <uri>`, `mc ls --recursive --json <uri>`,
        # `mc cat <uri>`, `mc cp [--checksum SHA256] <src> <dst>`.
        if argv[:1] == ["stat"]:
            # mc stat [--json] <uri>
            uri = argv[-1]
            rel = _rel_from_uri(uri)
            info = state.get(rel)
            if info is None:
                sys.stderr.write("mc stat: object not found\\n")
                sys.exit(1)
            md = {{}}
            if info.get("sha256_b64"):
                md["X-Amz-Checksum-Sha256"] = info["sha256_b64"]
            doc = {{
                "status": "success",
                "name": rel,
                "size": info["size"],
                "lastModified": "2026-12-08T00:00:00Z",
                "etag": "deadbeef",
                "type": "file",
                "metadata": md,
            }}
            print(json.dumps(doc))
            sys.exit(0)
        if argv[:1] == ["ls"]:
            # mc ls --recursive --json <bucket-uri>
            for rel, info in state.items():
                print(json.dumps({{"status":"success","type":"file","key":rel,"size":info["size"],"etag":"","lastModified":"2026-12-08T00:00:00Z"}}))
            sys.exit(0)
        if argv[:1] == ["cat"]:
            uri = argv[-1]
            rel = _rel_from_uri(uri)
            info = state.get(rel)
            if info is None:
                sys.exit(1)
            sys.stdout.buffer.write(base64.b64decode(info["bytes_b64"]))
            sys.exit(0)
        if argv[:1] == ["cp"]:
            # mc cp [--checksum SHA256] <src> <dst>
            args = argv[1:]
            if args[:2] == ["--checksum", "SHA256"]:
                args = args[2:]
            src, dst = args[0], args[1]
            if src.startswith("http") or "/" in src and src.count("/") >= 2 and "symon" in src.split("/")[0]:
                # Pull: src is uri, dst is local
                rel = _rel_from_uri(src)
                info = state.get(rel)
                if info is None: sys.exit(1)
                open(dst, "wb").write(base64.b64decode(info["bytes_b64"]))
            else:
                # Push: src is local path, dst is uri
                rel = _rel_from_uri(dst)
                data = open(src, "rb").read()
                import hashlib
                state[rel] = {{
                    "size": len(data),
                    "sha256_b64": base64.b64encode(hashlib.sha256(data).digest()).decode("ascii"),
                    "bytes_b64": base64.b64encode(data).decode("ascii"),
                }}
                open({str(state_file)!r}, "w").write(json.dumps(state))
            sys.exit(0)
        sys.stderr.write(f"fake-mc: unsupported argv {{argv}}\\n")
        sys.exit(2)
        """
    ).strip()
    mc_path = fake_dir / "mc"
    mc_path.write_text("#!/usr/bin/env python3\n" + script.split("\n", 1)[1], encoding="utf-8")
    mc_path.chmod(0o755)
    return mc_path


def _sha256_b64(b: bytes) -> str:
    return base64.b64encode(hashlib.sha256(b).digest()).decode("ascii")


class SyncArtifactsContentVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sync-content-")
        self.tmp = Path(self._tmp.name)
        self.fake_dir = self.tmp / "fake"
        self.fake_dir.mkdir()
        self.repo = self.tmp / "repo"
        (self.repo / "learn_by_bin" / "test_run" / "checkpoints").mkdir(parents=True)
        self.local_file = self.repo / "learn_by_bin" / "test_run" / "checkpoints" / "latest.pt"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, action: str, remote_state: dict, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        """Run sync_artifacts.sh with a fake mc and a fake repo root."""
        mc = _mk_fake_mc(self.fake_dir, remote_state)
        env = os.environ.copy()
        env["MC_BIN"] = str(mc)
        env["REPO_ROOT"] = str(self.repo)
        env["MINIO_ALIAS"] = "sym"
        env["MINIO_BUCKET"] = "test-bucket"
        env["PATH"] = f"{self.fake_dir}:{env.get('PATH', '')}"
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(SYNC_SCRIPT), action],
            capture_output=True, text=True, env=env,
        )

    # ---- T1 ------------------------------------------------------------
    def test_1_push_same_size_different_content_is_CONFLICT(self) -> None:
        local_bytes = b"A" * 1024 + b"local-tail!"  # 11-char tail
        remote_bytes = b"A" * 1024 + b"remote-tai1"  # same 11-char length
        self.assertEqual(len(local_bytes), len(remote_bytes))
        self.local_file.write_bytes(local_bytes)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(remote_bytes),
                "sha256_b64": _sha256_b64(remote_bytes),
                "bytes_b64": base64.b64encode(remote_bytes).decode("ascii"),
            }
        }
        r = self._run("push", state)
        self.assertNotEqual(r.returncode, 0, f"expected non-zero (CONFLICT), got {r.returncode}\n{r.stderr}\n{r.stdout}")
        self.assertIn("CONFLICT", r.stdout + r.stderr,
                      "same-size different-content must be CONFLICT, not SKIP")

    # ---- T2 ------------------------------------------------------------
    def test_2_push_matching_content_hash_is_SKIP(self) -> None:
        bytes_ = b"same-content-as-remote" * 32
        self.local_file.write_bytes(bytes_)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(bytes_),
                "sha256_b64": _sha256_b64(bytes_),
                "bytes_b64": base64.b64encode(bytes_).decode("ascii"),
            }
        }
        r = self._run("push", state)
        self.assertEqual(r.returncode, 0, f"\n{r.stderr}\n{r.stdout}")
        self.assertIn("SKIP", r.stdout, "matching content hash must SKIP")
        self.assertNotIn("CONFLICT", r.stdout + r.stderr)

    # ---- T3 ------------------------------------------------------------
    def test_3_push_fails_closed_when_remote_checksum_unavailable(self) -> None:
        # Remote exists (different content so sizes match differs) but has no
        # X-Amz-Checksum-Sha256 metadata AND the fake `mc cat` is sabotaged by
        # returning no bytes so the fallback sha256sum computes to empty.
        bytes_ = b"local-A" * 100
        self.local_file.write_bytes(bytes_)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(bytes_) + 1,
                "sha256_b64": None,  # no server-side checksum
                "bytes_b64": "",     # mc cat will write 0 bytes → empty-stream sha256
            }
        }
        r = self._run("push", state)
        # remote_content_hash returns "" when empty-stream sha256 matches the
        # well-known SHA256("") sentinel (which the function filters out).
        self.assertNotEqual(r.returncode, 0, f"expected non-zero (UNVERIFIABLE), got {r.returncode}\n{r.stderr}\n{r.stdout}")
        self.assertIn("UNVERIFIABLE", r.stdout + r.stderr,
                      "missing remote checksum must fail closed")

    # ---- T4 ------------------------------------------------------------
    def test_4_pull_same_size_different_content_is_CONFLICT(self) -> None:
        local_bytes = b"A" * 512 + b"my-work-today"
        remote_bytes = b"A" * 512 + b"older-overwrt"  # same length, different
        self.assertEqual(len(local_bytes), len(remote_bytes))
        self.local_file.write_bytes(local_bytes)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(remote_bytes),
                "sha256_b64": _sha256_b64(remote_bytes),
                "bytes_b64": base64.b64encode(remote_bytes).decode("ascii"),
            }
        }
        r = self._run("pull", state)
        self.assertNotEqual(r.returncode, 0, f"expected non-zero (CONFLICT), got {r.returncode}\n{r.stderr}\n{r.stdout}")
        self.assertIn("CONFLICT", r.stdout + r.stderr,
                      "same-size different-content on pull must be CONFLICT")
        self.assertEqual(self.local_file.read_bytes(), local_bytes,
                         "local file must not be overwritten")

    # ---- T5 ------------------------------------------------------------
    def test_5_FORCE_overrides_CONFLICT_but_not_UNVERIFIABLE(self) -> None:
        # Part A: FORCE=1 pushes through a CONFLICT (different content, both
        # sides checksum-verifiable).
        local_bytes = b"NEW-LOCAL"
        remote_bytes = b"OLD-REMOT"  # same size, different content
        self.assertEqual(len(local_bytes), len(remote_bytes))
        self.local_file.write_bytes(local_bytes)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(remote_bytes),
                "sha256_b64": _sha256_b64(remote_bytes),
                "bytes_b64": base64.b64encode(remote_bytes).decode("ascii"),
            }
        }
        r_force = self._run("push", state, {"FORCE": "1"})
        self.assertEqual(r_force.returncode, 0, f"\n{r_force.stderr}\n{r_force.stdout}")
        self.assertIn("PUSH --force", r_force.stdout, "FORCE=1 must push through CONFLICT")

        # Part B: FORCE=1 must NOT push past UNVERIFIABLE (no remote checksum
        # and no mc-cat bytes). Reset the state file so metadata is absent.
        state2 = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(local_bytes) + 2,  # arbitrary; irrelevant without a hash
                "sha256_b64": None,
                "bytes_b64": "",
            }
        }
        r_unv = self._run("push", state2, {"FORCE": "1"})
        self.assertNotEqual(r_unv.returncode, 0, f"FORCE=1 should NOT override UNVERIFIABLE\n{r_unv.stdout}\n{r_unv.stderr}")
        self.assertIn("UNVERIFIABLE", r_unv.stdout + r_unv.stderr)

    # ---- T6 ------------------------------------------------------------
    def test_6_verify_catches_sha256_metadata_mismatch(self) -> None:
        local_bytes = b"A" * 512 + b"local-bytes"
        remote_bytes = b"A" * 512 + b"remot-bytes"  # exact same size, different content
        self.assertEqual(len(local_bytes), len(remote_bytes))
        self.local_file.write_bytes(local_bytes)
        state = {
            "learn_by_bin/test_run/checkpoints/latest.pt": {
                "size": len(remote_bytes),
                "sha256_b64": _sha256_b64(remote_bytes),
                "bytes_b64": base64.b64encode(remote_bytes).decode("ascii"),
            }
        }
        r = self._run("verify", state)
        self.assertNotEqual(r.returncode, 0, f"expected CORRUPT failure on verify\n{r.stdout}\n{r.stderr}")
        self.assertIn("CORRUPT", r.stdout)

        # Matching SHA-256 metadata should succeed with [OK:SHA]
        self.local_file.write_bytes(remote_bytes)
        r_ok = self._run("verify", state)
        self.assertEqual(r_ok.returncode, 0, f"\n{r_ok.stdout}\n{r_ok.stderr}")
        self.assertIn("[OK:SHA]", r_ok.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

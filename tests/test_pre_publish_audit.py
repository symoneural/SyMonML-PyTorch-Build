#!/usr/bin/env python3
"""tools/pre-publish-audit.sh blocks what must never reach the public origin, and passes clean pushes.

Fake secrets are assembled at runtime so this file itself never contains one (the audit's --tree mode
scans it too).
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AUDIT = REPO_ROOT / "tools" / "pre-publish-audit.sh"


def fake(*parts: str) -> str:
    return "".join(parts)


class PrePublishAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
        self.env = env
        self.git("init", "-q", "-b", "main")
        (self.repo / "README.md").write_text("clean\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("branch", "base")
        # The audit script lives in the real repo; run it against the temp repo by copying it in.
        tools = self.repo / "tools"
        tools.mkdir()
        for name in ("pre-publish-audit.sh", "pre_publish_audit.py"):
            (tools / name).write_bytes((REPO_ROOT / "tools" / name).read_bytes())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "add audit")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def audit(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", "tools/pre-publish-audit.sh", "--range", "base..HEAD", *args],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def commit(self, files: dict[str, bytes | str], message: str = "change") -> None:
        for rel, content in files.items():
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def test_clean_push_passes(self) -> None:
        self.commit({"src/app.py": "print('hello')\npassword = 'StrongPass!123'  # fixture\n"})
        out = self.audit()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("OK to push", out.stdout)

    def test_secrets_are_blocked_and_masked(self) -> None:
        stripe = fake("sk_", "live_", "4eC39HqLyjWDarjtT1zdp7dc")
        ghtok = fake("gh", "p_", "a" * 36)
        pem = fake("-----BEGIN ", "RSA PRIVATE KEY-----")
        self.commit({"conf/settings.py": f"STRIPE = '{stripe}'\nTOKEN = '{ghtok}'\n{pem}\n"})
        out = self.audit()
        self.assertEqual(out.returncode, 1, out.stdout)
        for label in ("Stripe live secret key", "GitHub token", "private key block"):
            self.assertIn(label, out.stdout)
        self.assertNotIn(stripe, out.stdout, "secret values are never printed in full")

    def test_forbidden_files_and_big_files_are_blocked(self) -> None:
        self.commit({
            ".env": "X=1\n",
            "engine/api/data/auth.sqlite3": b"SQLite format 3\x00",
            "models/blob.bin": b"\x00" * (12 * 1024 * 1024),
            ".env.example": "X=\n",
            "platform/mcp/foo.env.template": "KEY=\n",
        })
        out = self.audit()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn(".env: forbidden file", out.stdout)
        self.assertIn(".env.example: forbidden file", out.stdout)
        self.assertIn("foo.env.template: forbidden file", out.stdout)
        self.assertIn("auth.sqlite3: forbidden file", out.stdout)
        self.assertIn("models/blob.bin: file is 12.0 MB", out.stdout)

    def test_commit_messages_are_checked_and_allow_marker_works(self) -> None:
        aws = fake("AKIA", "ABCDEFGHIJKLMNOP")
        self.commit({"a.txt": "x\n"}, message=f"rotate key {aws}")
        out = self.audit()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("message line 1", out.stdout)
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.commit({"fixtures.py": f"FAKE = '{aws}'  # pre-publish-audit: allow\n"})
        self.assertEqual(self.audit().returncode, 0)


if __name__ == "__main__":
    unittest.main()

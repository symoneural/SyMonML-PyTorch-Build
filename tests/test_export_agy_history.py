#!/usr/bin/env python3
"""Unit and integrity tests for scripts/export_agy_history.py."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.export_agy_history import (
    deduplicate_and_order,
    load_all_sessions,
    redact_secrets,
    write_export,
)


def _varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_varint(fn: int, val: int) -> bytes:
    return _varint((fn << 3) | 0) + _varint(val)


def _pb_bytes(fn: int, data: bytes) -> bytes:
    return _varint((fn << 3) | 2) + _varint(len(data)) + data


def _make_step_db(db_path: Path, rows: list[tuple[int, int, int, int, str, str, str]]) -> None:
    """Create a synthetic Antigravity conversation `.db` with protobuf step rows."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE steps (idx integer PRIMARY KEY, step_type integer NOT NULL DEFAULT 0, "
        "status integer NOT NULL DEFAULT 0, has_subtrajectory numeric NOT NULL DEFAULT 0, "
        "metadata blob, error_details blob, permissions blob, task_details blob, "
        "render_info blob, step_payload blob, step_format integer NOT NULL DEFAULT 0)"
    )
    for idx, st, status, sec, origin_cid, text, err in rows:
        ts_msg = _pb_varint(1, sec)
        origin_msg = _pb_bytes(4, origin_cid.encode())
        meta = _pb_bytes(1, ts_msg) + _pb_bytes(20, origin_msg)
        if st == 14:
            payload = _pb_bytes(5, meta) + _pb_bytes(19, _pb_bytes(2, text.encode()))
        elif st == 15:
            payload = _pb_bytes(5, meta) + _pb_bytes(20, _pb_bytes(3, b"plan note") + _pb_bytes(8, text.encode()))
        elif st == 132:
            payload = _pb_bytes(5, meta) + _pb_bytes(140, _pb_bytes(2, _pb_bytes(1, text.encode())))
        elif st == 17:
            payload = _pb_bytes(5, meta) + _pb_bytes(24, _pb_bytes(3, _pb_bytes(2, err.encode())))
        else:
            payload = _pb_bytes(5, meta) + _pb_bytes(114, _pb_bytes(1, text.encode()))
        conn.execute(
            "INSERT INTO steps(idx, step_type, status, metadata, error_details, step_payload) VALUES (?, ?, ?, ?, NULL, ?)",
            (idx, st, status, meta, payload),
        )
    conn.commit()
    conn.close()


class ExportAgyHistoryTests(unittest.TestCase):
    def test_01_secret_redaction(self) -> None:
        raw = (
            "key=sk_live_1234567890abcd "
            "whsec=whsec_abcdef123456_... "
            "tok=ya29.a0AfB1234567890abcdefghij\n"
            "-----BEGIN EC PRIVATE KEY-----\n"
            "MHcCAQEEIBm19Bk1BVQokdiDHZ4xUPTdmhgPKHU90C\n"
            "truncated line without end"
        )
        cleaned, count = redact_secrets(raw)
        self.assertEqual(count, 4)
        self.assertNotIn("sk_live_1234567890abcd", cleaned)
        self.assertNotIn("whsec_abcdef123456", cleaned)
        self.assertNotIn("ya29.a0AfB1234567890abcdefghij", cleaned)
        self.assertNotIn("MHcCAQEEIBm19Bk1BVQokdiDHZ4xUPTdmhgPKHU90C", cleaned)
        self.assertIn("truncated line without end", cleaned)

    def test_02_chronological_export_dedup_splitting_and_fence_safety(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gemini = root / ".gemini"
            ag = gemini / "antigravity"
            cli = gemini / "antigravity-cli"

            # Canonical session A (steps 0..2, plus code fence with backticks and secret)
            _make_step_db(
                ag / "conversations" / "aaaa1111-0000-0000-0000-000000000001.db",
                [
                    (0, 14, 3, 1796532000, "aaaa1111-0000-0000-0000-000000000001", "First user request", ""),
                    (1, 15, 3, 1796532010, "aaaa1111-0000-0000-0000-000000000001", "Response text here", ""),
                    (2, 132, 3, 1796532020, "aaaa1111-0000-0000-0000-000000000001", "whsec_secretvalue999\n```code```\n" + ("X" * 900), ""),
                ],
            )
            # Branched session B sharing steps 0..1 with A and diverging on step 2
            _make_step_db(
                cli / "conversations" / "bbbb2222-0000-0000-0000-000000000002.db",
                [
                    (0, 14, 3, 1796532000, "aaaa1111-0000-0000-0000-000000000001", "First user request", ""),
                    (1, 15, 3, 1796532010, "aaaa1111-0000-0000-0000-000000000001", "Response with ```code``` fence", ""),
                    (2, 14, 3, 1796539000, "aaaa1111-0000-0000-0000-000000000001", "Diverged branch prompt", ""),
                ],
            )
            # Exact duplicate clone C of session A
            _make_step_db(
                cli / "conversations" / "cccc3333-0000-0000-0000-000000000003.db",
                [
                    (0, 14, 3, 1796532000, "aaaa1111-0000-0000-0000-000000000001", "First user request", ""),
                    (1, 15, 3, 1796532010, "aaaa1111-0000-0000-0000-000000000001", "Response text here", ""),
                    (2, 132, 3, 1796532020, "aaaa1111-0000-0000-0000-000000000001", "whsec_secretvalue999\n```code```\n" + ("X" * 900), ""),
                ],
            )
            # Standalone empty session DB
            _make_step_db(cli / "conversations" / "dddd4444-0000-0000-0000-000000000004.db", [])

            sessions, empty_ids = load_all_sessions(gemini)
            self.assertEqual(empty_ids, ["dddd4444-0000-0000-0000-000000000004"])
            ordered = deduplicate_and_order(sessions)

            out_dir = root / "out"
            zpath = root / "out.zip"
            manifest = write_export(ordered, empty_ids, out_dir, zip_path=zpath, max_part_bytes=1200)

            self.assertEqual(manifest["exported_session_count"], 2)
            self.assertGreaterEqual(manifest["markdown_file_count"], 3)
            self.assertEqual(len(manifest["exact_duplicates"]), 1)
            self.assertEqual(manifest["exact_duplicates"][0]["duplicate_of"], "aaaa1111-0000-0000-0000-000000000001")
            self.assertGreaterEqual(manifest["redactions"], 1)

            index_md = (out_dir / "000_SESSION_INDEX.md").read_text(encoding="utf-8")
            self.assertIn("aaaa1111-0000-0000-0000-000000000001", index_md)
            self.assertIn("bbbb2222-0000-0000-0000-000000000002", index_md)
            self.assertIn("cccc3333-0000-0000-0000-000000000003", index_md)

            joined_md = "\n".join(p.read_text(encoding="utf-8") for p in sorted(out_dir.glob("00*.md")) if p.name != "000_SESSION_INDEX.md")
            self.assertIn("First user request", joined_md)
            self.assertIn("Diverged branch prompt", joined_md)
            self.assertNotIn("whsec_secretvalue999", joined_md)
            self.assertIn("````text", joined_md)

            with zipfile.ZipFile(zpath, "r") as zf:
                names = zf.namelist()
                self.assertIn("out/000_SESSION_INDEX.md", names)
                self.assertIn("out/manifest.json", names)


if __name__ == "__main__":
    unittest.main(verbosity=2)

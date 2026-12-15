#!/usr/bin/env python3
"""The JSON-table eval harness scores replies strictly and runs end to end (against a fake chat server)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tests" / "benchmarks"))

import eval_json_table as ev  # noqa: E402

FIXTURE = json.loads((REPO_ROOT / "tests" / "benchmarks" / "evals" / "json_table_v1.json").read_text())
KEY = FIXTURE["answer"]
GOOD = '{"total_gib":22.876,"gpu_gib":18.212,"cpu_fraction":0.2039,"largest_id":"b","fits_in_16gib":false}'


class ScoringTests(unittest.TestCase):
    def test_exact_single_line_json(self) -> None:
        s = ev.score_reply(GOOD, KEY)
        self.assertTrue(s["parsed"] and s["exact"], s)

    def test_fence_prose_and_multiline_fail_the_parse_rate(self) -> None:
        for reply in (f"```json\n{GOOD}\n```", f"Here you go: {GOOD}", GOOD.replace(",", ",\n")):
            s = ev.score_reply(reply, KEY)
            self.assertFalse(s["parsed"], reply)
            self.assertFalse(s["exact"], reply)

    def test_wrong_fields_are_counted_and_types_are_strict(self) -> None:
        wrong = json.loads(GOOD) | {"gpu_gib": 18.21, "fits_in_16gib": "false", "largest_id": "c"}
        s = ev.score_reply(json.dumps(wrong, separators=(",", ":")), KEY)
        self.assertTrue(s["parsed"])
        self.assertEqual(sorted(s["field_failures"]), ["fits_in_16gib", "gpu_gib", "largest_id"])

    def test_fixture_answer_key_is_right(self) -> None:
        rows = {"a": (17, 412000000, True), "b": (23, 388500000, True), "c": (11, 455250000, False), "d": (9, 401750000, True)}
        gib = 1073741824
        total = {k: n * b for k, (n, b, _) in rows.items()}
        all_b = sum(total.values())
        gpu_b = sum(v for k, v in total.items() if rows[k][2])
        self.assertEqual(KEY, {"total_gib": round(all_b / gib, 3), "gpu_gib": round(gpu_b / gib, 3),
                               "cpu_fraction": round((all_b - gpu_b) / all_b, 4),
                               "largest_id": max(total, key=total.get), "fits_in_16gib": round(gpu_b / gib, 3) <= 15.54})


class EndToEndTests(unittest.TestCase):
    """Runs the CLI against a fake /v1/chat/completions that answers right, fenced, then right again."""

    def test_cli_runs_scores_and_saves(self) -> None:
        replies = [GOOD, f"```json\n{GOOD}\n```", GOOD]
        seen: list[dict] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append({"auth": self.headers.get("Authorization"), **body})
                content = replies[(len(seen) - 1) % len(replies)]
                doc = {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 300, "completion_tokens": 40}}
                raw = json.dumps(doc).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as td:
            token_file = Path(td) / "key"
            token_file.write_text("fixture-key\n")
            results_before = set((REPO_ROOT / "tests" / "benchmarks" / "evals" / "results").glob("*"))
            out = subprocess.run(
                [sys.executable, "tests/benchmarks/eval_json_table.py", "--label", "selftest", "--runs", "3",
                 "--token-file", str(token_file), "--base", f"http://127.0.0.1:{server.server_port}"],
                cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        server.shutdown()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("parse rate        : 2/3", out.stdout)
        self.assertIn("exact match       : 2/3", out.stdout)
        self.assertNotIn("fixture-key", out.stdout + out.stderr, "the key is never printed")
        self.assertEqual(seen[0]["auth"], "Bearer fixture-key")
        self.assertEqual((seen[0]["use_open_mcp"], seen[0]["mcp_privacy_mode"], seen[0]["temperature"]), (False, "offline", 0))
        self.assertEqual(seen[0]["messages"][0]["content"], FIXTURE["prompt"], "prompt sent verbatim")
        new = set((REPO_ROOT / "tests" / "benchmarks" / "evals" / "results").glob("*")) - results_before
        self.assertEqual(len(new), 1)
        saved = json.loads(next(iter(new)).read_text())
        self.assertNotIn("fixture-key", json.dumps(saved))
        next(iter(new)).unlink()


if __name__ == "__main__":
    unittest.main()

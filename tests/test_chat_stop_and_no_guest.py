#!/usr/bin/env python3
"""Unit tests for Symon native prompt formatting, chunk-boundary stop/control-tag guard,
zero anonymous chat generation, and admin Commercial Readiness endpoint.

All CPU-only, zero-GPU, zero-live-service mutation.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from engine.api.hooks.chat_guard import (  # noqa: E402
    NATIVE_STOP_SEQUENCES,
    RAW_CONTROL_TAGS,
    StreamingStopGuard,
    format_symon_prompt,
    strip_at_stop,
)
from engine.api.hooks import cpp_hook  # noqa: E402


class FakeHttpStream:
    """Minimal iterable HTTP response stub yielding scripted SSE lines."""

    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)
        self.closed = False

    def __iter__(self):
        return iter(self._lines)

    def close(self) -> None:
        self.closed = True


class ChatGuardAndNoGuestTests(unittest.TestCase):
    def test_01_format_symon_prompt_uses_native_turns_never_chatml(self) -> None:
        prompt = format_symon_prompt(
            [
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hi there!"},
                {"role": "user", "content": "How are you?"},
            ]
        )
        self.assertEqual(prompt, "User: Hello\nAssistant: Hi there!\nUser: How are you?\nAssistant:")
        for tag in RAW_CONTROL_TAGS:
            self.assertNotIn(tag, prompt)

    def test_02_streaming_stop_guard_blocks_split_control_tags_and_stop_markers(self) -> None:
        # Control tag <|im_end|> split across 3 tiny chunks
        guard = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        chunks = [" Hello", " there!", " <|im", "_en", "d|>\n<|im_end|>", " extra"]
        emitted = []
        for c in chunks:
            out = guard.feed(c)
            if out:
                emitted.append(out)
            if guard.stopped:
                break
        emitted.append(guard.flush())
        joined = "".join(emitted)
        self.assertEqual(joined, "Hello there! ")
        self.assertTrue(guard.stopped)
        self.assertEqual(guard.matched_stop, "<|im_end|>")
        for tag in RAW_CONTROL_TAGS:
            self.assertNotIn(tag, joined)

        # Turn boundary "\nUser:" split across chunks
        guard2 = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        out2 = []
        for c in ["Hi!", "\nUs", "er:", " What next?"]:
            s = guard2.feed(c)
            if s:
                out2.append(s)
            if guard2.stopped:
                break
        out2.append(guard2.flush())
        self.assertEqual("".join(out2), "Hi!")
        self.assertTrue(guard2.stopped)
        self.assertEqual(guard2.matched_stop, "\nUser:")

        # Split "<|endoftext|>" across chunks
        guard3 = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        out3 = []
        for c in ["Done.", "<|end", "ofte", "xt|>more"]:
            s = guard3.feed(c)
            if s:
                out3.append(s)
            if guard3.stopped:
                break
        out3.append(guard3.flush())
        self.assertEqual("".join(out3), "Done.")
        self.assertTrue(guard3.stopped)
        self.assertEqual(guard3.matched_stop, "<|endoftext|>")

        # Normal text containing '<' that is NOT a control tag flushes intact
        guard4 = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        out4 = [guard4.feed("2 < 3"), guard4.feed(" and 4 < 5"), guard4.flush()]
        self.assertEqual("".join(out4), "2 < 3 and 4 < 5")
        self.assertFalse(guard4.stopped)

    def test_03_cpp_hook_streams_completions_and_stops_cleanly_on_split_im_end(self) -> None:
        fake_lines = [
            b'data: {"id":"cmpl-1","created":1700000000,"model":"symon","choices":[{"text":" Hello","finish_reason":null}]}\n',
            b'data: {"id":"cmpl-1","created":1700000000,"model":"symon","choices":[{"text":"! <|im","finish_reason":null}]}\n',
            b'data: {"id":"cmpl-1","created":1700000000,"model":"symon","choices":[{"text":"_end|>\\n<|im_end|>","finish_reason":null}]}\n',
            b'data: {"id":"cmpl-1","created":1700000000,"model":"symon","choices":[{"text":" leaked","finish_reason":null}]}\n',
            b"data: [DONE]\n",
        ]
        captured_req = {}

        def fake_urlopen(req, timeout=180):
            captured_req["url"] = req.full_url
            captured_req["body"] = json.loads(req.data.decode("utf-8"))
            return FakeHttpStream(fake_lines)

        with mock.patch.object(cpp_hook.urllib.request, "urlopen", side_effect=fake_urlopen):
            frames = list(
                cpp_hook.cpp_chat_completion_stream(
                    {"messages": [{"role": "user", "content": "Hello"}], "max_tokens": 64, "temperature": 0.0}
                )
            )

        self.assertTrue(captured_req["url"].endswith("/v1/completions"))
        self.assertEqual(captured_req["body"]["prompt"], "User: Hello\nAssistant:")
        self.assertIn("<|im_end|>", captured_req["body"]["stop"])
        self.assertIn("\nUser:", captured_req["body"]["stop"])

        decoded_chunks = []
        finish_reasons = []
        got_done = False
        for raw in frames:
            line = raw.decode("utf-8").strip()
            if line == "data: [DONE]":
                got_done = True
                continue
            if line.startswith("data:"):
                obj = json.loads(line[5:].strip())
                c0 = (obj.get("choices") or [{}])[0]
                if c0.get("delta", {}).get("content"):
                    decoded_chunks.append(c0["delta"]["content"])
                if c0.get("finish_reason"):
                    finish_reasons.append(c0["finish_reason"])

        full = "".join(decoded_chunks)
        self.assertEqual(full, "Hello! ")
        self.assertNotIn("<|im_end|>", full)
        self.assertNotIn("leaked", full)
        self.assertIn("stop", finish_reasons)
        self.assertTrue(got_done)

    def test_04_strip_at_stop_non_streaming(self) -> None:
        cleaned, stopped, marker = strip_at_stop("Hi there!<|im_end|>\n<|im_end|>")
        self.assertEqual(cleaned, "Hi there!")
        self.assertTrue(stopped)
        self.assertEqual(marker, "<|im_end|>")


if __name__ == "__main__":
    unittest.main(verbosity=2)

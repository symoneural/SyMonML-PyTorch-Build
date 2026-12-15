#!/usr/bin/env python3
"""Disposable local Engine API runner with a CPU-only stubbed streaming model.

Used exclusively by tests/test_graphite_browser_checks.py:
  - Forces SYMON_AUTOLOAD=0 and CUDA_VISIBLE_DEVICES="" (zero GPU / zero live model).
  - Points AuthAccessHook and BillingLedgerHook at caller-supplied temp SQLite DBs.
  - Replaces app.model_hook with a deterministic stub stream so wallet debit & 402
    enforcement can be tested without touching a live model, live wallet, or Stripe.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Iterator

os.environ["SYMON_AUTOLOAD"] = "0"
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "pytorch"

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import uvicorn  # noqa: E402
from engine.api import app as api_module  # noqa: E402


class StubStreamingModelHook:
    """Deterministic zero-GPU streaming model stub for wallet/UI tests."""

    def __init__(self, prompt_tokens: int = 12, completion_tokens: int = 8) -> None:
        self.model = object()  # non-None sentinel so /v1/chat/completions runs
        self.model_id = "stub-stream-fixture"
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens

    def status(self) -> dict[str, Any]:
        return {
            "loaded": False,
            "model_id": None,
            "device": "stub-cpu",
            "vram_allocated_mb": 0,
            "stub": True,
        }

    def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int = 160,
        temperature: float = 0.7,
        top_p: float = 0.9,
    ) -> Iterator[dict[str, Any]]:
        # Env-tunable inter-chunk delay lets the streaming test (tests/test_stream_progressive.py)
        # assert that chunks arrive progressively (non-zero spread) end-to-end.
        delay_ms = int(os.environ.get("SYMON_STUB_DELTA_DELAY_MS", "0"))
        deltas = ("Stubbed ", "stream ", "reply.")
        for i, text in enumerate(deltas):
            if i > 0 and delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
            yield {"type": "delta", "text": text}
        yield {
            "type": "done",
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "tok_per_sec": 100.0,
        }

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int = 160,
        temperature: float = 0.7,
        top_p: float = 0.9,
    ) -> dict[str, Any]:
        return {
            "text": "Stubbed reply.",
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "tok_per_sec": 100.0,
        }

    def unload_checkpoint(self) -> dict[str, Any]:
        return self.status()

    def discover_local_checkpoints(self) -> list[dict]:
        """No local .pt checkpoints in the stub (the real hook scans the training root)."""
        return []


def main() -> None:
    port = int(os.environ["API_PORT"])
    prompt_tok = int(os.environ.get("SYMON_STUB_PROMPT_TOKENS", "12"))
    comp_tok = int(os.environ.get("SYMON_STUB_COMPLETION_TOKENS", "8"))
    api_module.model_hook = StubStreamingModelHook(prompt_tok, comp_tok)
    # Optional test-only local read-only Kalshi connector fixture (never set in production)
    kalshi_fixture = os.environ.get("SYMON_TEST_KALSHI_FIXTURE", "").strip().lower()
    if kalshi_fixture == "connected":
        api_module.connector_hook.set_session_connector(
            "default",
            "kalshi_mcp",
            "connected",
            evidence="local_readonly_fixture:verified",
            allowlisted_tools=["get_exchange_status"],
            handler=lambda tool, args: {
                "summary": "Exchange active, trading_active=true (local read-only fixture)"
            },
        )
    elif kalshi_fixture in ("needs_sign_in", "unavailable"):
        api_module.connector_hook.set_session_connector(
            "default",
            "kalshi_mcp",
            kalshi_fixture,
            evidence=f"local_readonly_fixture:{kalshi_fixture}",
        )
    uvicorn.run(api_module.app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()

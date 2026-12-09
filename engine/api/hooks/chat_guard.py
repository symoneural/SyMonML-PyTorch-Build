"""
engine/api/hooks/chat_guard.py — Native Symon Prompt Formatting & Streaming Stop Guard
======================================================================================
Symon 322M models use OpenAI GPT-2 BPE (tiktoken `gpt2`, vocab 50,257, single special
EOS token `<|endoftext|>` = 50256) and are trained/served with plain `User: ...\nAssistant:`
turns. They are NOT trained on ChatML (`<|im_start|>` / `<|im_end|>`), where those tags
split into ordinary multi-token subwords and can loop when injected by llama-server's
fallback Qwen3 chat template.

This module provides:
  1. `format_symon_prompt(messages)` — canonical native prompt formatting
  2. `NATIVE_STOP_SEQUENCES` — turn-boundary + raw control-tag stop markers
  3. `strip_at_stop(text)` — deterministic non-streaming stop trimming
  4. `StreamingStopGuard` — chunk-boundary-safe streaming filter that holds back any
     trailing partial prefix of a stop marker or raw control tag across arbitrary chunk
     splits, preventing tag leaks and stopping generation cleanly.
"""

from __future__ import annotations

from typing import Iterable, Mapping, Sequence

NATIVE_STOP_SEQUENCES: tuple[str, ...] = (
    "\nUser:",
    "\nHuman:",
    "\nSystem:",
    "<|endoftext|>",
    "<|im_end|>",
    "<|im_start|>",
)

RAW_CONTROL_TAGS: tuple[str, ...] = (
    "<|endoftext|>",
    "<|im_end|>",
    "<|im_start|>",
)


def format_symon_prompt(messages: Sequence[Mapping[str, str]]) -> str:
    """Format OpenAI-style message dicts into Symon's native `Role: content` prompt."""
    lines: list[str] = []
    for m in messages:
        role_raw = str(m.get("role") or "user").strip().lower()
        role = role_raw.title() if role_raw in ("system", "user", "assistant") else "User"
        content = str(m.get("content") or "")
        lines.append(f"{role}: {content}")
    return "\n".join(lines) + "\nAssistant:"


def strip_at_stop(
    text: str,
    stops: Iterable[str] = NATIVE_STOP_SEQUENCES,
) -> tuple[str, bool, str | None]:
    """Trim `text` before the earliest stop sequence or raw control tag."""
    stop_list = tuple(s for s in stops if s)
    earliest_idx: int | None = None
    matched: str | None = None
    for marker in stop_list:
        idx = text.find(marker)
        if idx != -1 and (earliest_idx is None or idx < earliest_idx):
            earliest_idx = idx
            matched = marker
    if earliest_idx is not None:
        return text[:earliest_idx], True, matched
    return text, False, None


class StreamingStopGuard:
    """Chunk-boundary-safe stop-sequence and control-tag guard for SSE streams.

    Holds back any suffix that could be the start of a stop sequence or raw control
    tag (e.g. `"<|im_"` followed by `"end|>"` in the next chunk) so split tags never
    leak to the caller. Once any marker matches, emits only the text strictly before
    it, sets `stopped = True`, and ignores any further input.
    """

    def __init__(
        self,
        stops: Iterable[str] = NATIVE_STOP_SEQUENCES,
        *,
        strip_leading_space: bool = True,
    ) -> None:
        self.stops: tuple[str, ...] = tuple(dict.fromkeys(s for s in stops if s))
        self._max_hold: int = max((len(s) - 1 for s in self.stops), default=0)
        self._buf: str = ""
        self._strip_leading_space: bool = strip_leading_space
        self._emitted_any: bool = False
        self.stopped: bool = False
        self.matched_stop: str | None = None

    def _trailing_prefix_len(self, text: str) -> int:
        if not text or self._max_hold <= 0:
            return 0
        max_k = min(len(text), self._max_hold)
        for k in range(max_k, 0, -1):
            suffix = text[-k:]
            for marker in self.stops:
                if len(marker) > k and marker.startswith(suffix):
                    return k
        return 0

    def _emit_clean(self, chunk: str) -> str:
        if not chunk:
            return ""
        if not self._emitted_any and self._strip_leading_space:
            chunk = chunk.lstrip(" ")
            if not chunk:
                return ""
        self._emitted_any = True
        return chunk

    def feed(self, delta: str) -> str:
        """Consume the next text chunk and return only safe, stop-free text."""
        if self.stopped or not delta:
            return ""
        combined = self._buf + delta
        trimmed, hit, marker = strip_at_stop(combined, self.stops)
        if hit:
            self.stopped = True
            self.matched_stop = marker
            self._buf = ""
            return self._emit_clean(trimmed)

        hold = self._trailing_prefix_len(combined)
        if hold > 0:
            emit = combined[:-hold]
            self._buf = combined[-hold:]
        else:
            emit = combined
            self._buf = ""
        return self._emit_clean(emit)

    def flush(self) -> str:
        """Flush buffered text at natural stream end (returns '' if already stopped)."""
        if self.stopped or not self._buf:
            self._buf = ""
            return ""
        trimmed, hit, marker = strip_at_stop(self._buf, self.stops)
        self._buf = ""
        if hit:
            self.stopped = True
            self.matched_stop = marker
        return self._emit_clean(trimmed)

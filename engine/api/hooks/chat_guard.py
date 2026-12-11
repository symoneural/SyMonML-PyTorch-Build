"""
engine/api/hooks/chat_guard.py — Native Symon Prompt Formatting & Streaming Stop Guard
======================================================================================
Symon 322M models use OpenAI GPT-2 BPE (tiktoken `gpt2`, vocab 50,257, single special
EOS token `<|endoftext|>` = 50256) and are trained/served with plain `User: ...\nAssistant:`
turns. They are NOT trained on ChatML (`<|im_start|>` / `<|im_end|>`), where those tags
split into ordinary multi-token subwords and can loop when injected by llama-server's
fallback ChatML chat template.

This module provides:
  1. `format_symon_prompt(messages)` — canonical native prompt formatting
  2. `NATIVE_STOP_SEQUENCES` — turn-boundary, role-echo, and raw control-tag stop markers
  3. `strip_at_stop(text)` — deterministic non-streaming stop & invented-speaker trimming
  4. `StreamingStopGuard` — chunk-boundary-safe streaming filter that holds back any
     trailing partial prefix of a stop marker, raw control tag, or newline invented
     speaker label (`\nKalshi: `, `\nMachine: `, `\nAssistant: `) across arbitrary chunk
     splits, preventing leaks and stopping generation cleanly.
  5. `contains_unverified_tool_claim(text)` — detects ungrounded claims in free-text
     model prose that a Google/web search or external MCP/account access occurred when
     no verified server tool execution took place.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping, Sequence

NATIVE_STOP_SEQUENCES: tuple[str, ...] = (
    "\nUser:",
    "\n- User:",
    "\nHuman:",
    "\nSystem:",
    "\nAssistant:",
    "\nAssist:",
    "\nBot:",
    "\nAI:",
    "\nQ:",
    "\nA:",
    "<|endoftext|>",
    "<|im_end|>",
    "<|im_start|>",
)

RAW_CONTROL_TAGS: tuple[str, ...] = (
    "<|endoftext|>",
    "<|im_end|>",
    "<|im_start|>",
)

# Common prose/code/data labels that can legitimately start a line followed by ": "
_ALLOWED_LINE_LABELS: frozenset[str] = frozenset(
    {
        "Note",
        "Notes",
        "Example",
        "Examples",
        "Summary",
        "Tip",
        "Tips",
        "Warning",
        "Caution",
        "Result",
        "Results",
        "Output",
        "Input",
        "Answer",
        "Step",
        "Location",
        "Area",
        "Population",
        "Capital",
        "Usage",
        "Status",
        "Reason",
        "Details",
        "Error",
        "Red",
        "Blue",
        "Yellow",
        "Green",
        "Orange",
        "Purple",
        "French",
        "English",
        "Python",
        "JavaScript",
        "Return",
        "Returns",
        "Args",
        "Parameters",
    }
)

# Matches a newline-started dialogue transcript speaker like "\nKalshi: " or "\nMachine: "
_INVENTED_SPEAKER_RE = re.compile(r"\n([A-Z][A-Za-z0-9_-]{1,20}):[ \t]")
# Potential incomplete speaker prefix at end of stream buffer, e.g. "\nKalsh" or "\nKalshi:"
_TRAILING_SPEAKER_PREFIX_RE = re.compile(r"\n[A-Z][A-Za-z0-9_-]{0,20}:?$")

# Detects unverified model prose claiming a live web search or external connector ran
_UNVERIFIED_TOOL_CLAIM_RE = re.compile(
    r"\b("
    r"i\s+(?:did|ran|performed|just\s+did|just\s+ran)\s+(?:a\s+)?(?:google|web|internet|online)\s+search|"
    r"i\s+(?:searched|googled)\s+(?:google|the\s+web|online|for\s+that)|"
    r"according\s+to\s+(?:my|a)\s+(?:google|web)\s+search|"
    r"i\s+(?:checked|accessed|read|connected\s+to)\s+your\s+(?:kalshi|mcp|email|inbox|gmail|calendar|portfolio|account)|"
    r"i\s+can\s+see\s+your\s+kalshi\s+mcp"
    r")\b",
    re.IGNORECASE,
)

UNVERIFIED_TOOL_CLAIM_NOTICE = (
    "Symon cannot run web searches or access external connectors from free-text chat "
    "unless a verified server connector executes the request."
)


def contains_unverified_tool_claim(text: str) -> bool:
    """Return True if free-text model prose claims an external search/tool/account ran."""
    return bool(text and _UNVERIFIED_TOOL_CLAIM_RE.search(text))


def format_symon_prompt(
    messages: Sequence[Mapping[str, str]],
    *,
    include_eot_between_turns: bool = False,
) -> str:
    """Format OpenAI-style message dicts into Symon's native `Role: content` prompt.

    When `include_eot_between_turns=True`, mirrors `train_sft.py`'s exact training
    format (`User: ...\nAssistant: ...<|endoftext|>\nUser: ...\nAssistant:`).
    """
    lines: list[str] = []
    for m in messages:
        role_raw = str(m.get("role") or "user").strip().lower()
        role = role_raw.title() if role_raw in ("system", "user", "assistant") else "User"
        content = str(m.get("content") or "")
        if include_eot_between_turns and role == "Assistant":
            lines.append(f"{role}: {content}<|endoftext|>")
        else:
            lines.append(f"{role}: {content}")
    return "\n".join(lines) + "\nAssistant:"


def _find_invented_speaker(text: str) -> tuple[int, str] | None:
    """Return `(index, label)` of the first invented transcript speaker line outside fenced code."""
    in_code = False
    pos = 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code and pos > 0:
            # Check whether this line starts with `Speaker: ` right after `\n`
            m = re.match(r"^([A-Z][A-Za-z0-9_-]{1,20}):[ \t]", line)
            if m:
                label = m.group(1)
                if label not in _ALLOWED_LINE_LABELS:
                    # Cut at the preceding newline (`pos - 1`)
                    return (pos - 1, f"\n{label}:")
        pos += len(line)
    return None


def strip_at_stop(
    text: str,
    stops: Iterable[str] = NATIVE_STOP_SEQUENCES,
    *,
    stop_on_invented_speaker: bool = True,
) -> tuple[str, bool, str | None]:
    """Trim `text` before the earliest stop sequence, raw control tag, or invented speaker."""
    stop_list = tuple(s for s in stops if s)
    earliest_idx: int | None = None
    matched: str | None = None
    for marker in stop_list:
        idx = text.find(marker)
        if idx != -1 and (earliest_idx is None or idx < earliest_idx):
            earliest_idx = idx
            matched = marker

    if stop_on_invented_speaker:
        inv = _find_invented_speaker(text)
        if inv is not None and (earliest_idx is None or inv[0] < earliest_idx):
            earliest_idx, matched = inv

    if earliest_idx is not None:
        return text[:earliest_idx], True, matched
    return text, False, None


class StreamingStopGuard:
    """Chunk-boundary-safe stop-sequence, control-tag, and speaker-invention guard for SSE streams.

    Holds back any suffix that could be the start of a stop sequence, raw control tag
    (e.g. `"<|im_"` followed by `"end|>"`), or newline speaker label (`"\\nKalshi"`
    followed by `": "`) so split markers never leak to the caller. Once any marker
    matches, emits only the text strictly before it, sets `stopped = True`, and ignores
    any further input.
    """

    def __init__(
        self,
        stops: Iterable[str] = NATIVE_STOP_SEQUENCES,
        *,
        strip_leading_space: bool = True,
        stop_on_invented_speaker: bool = True,
    ) -> None:
        self.stops: tuple[str, ...] = tuple(dict.fromkeys(s for s in stops if s))
        self._max_hold: int = max((len(s) - 1 for s in self.stops), default=0)
        self._buf: str = ""
        self._strip_leading_space: bool = strip_leading_space
        self._stop_on_invented_speaker: bool = stop_on_invented_speaker
        self._emitted_any: bool = False
        self._in_code_fence: bool = False
        self.stopped: bool = False
        self.matched_stop: str | None = None

    def _trailing_prefix_len(self, text: str) -> int:
        hold = 0
        if text and self._max_hold > 0:
            max_k = min(len(text), self._max_hold)
            for k in range(max_k, 0, -1):
                suffix = text[-k:]
                for marker in self.stops:
                    if len(marker) > k and marker.startswith(suffix):
                        hold = max(hold, k)
                        break
                if hold == k:
                    break

        if self._stop_on_invented_speaker and not self._in_code_fence and text:
            # Hold back trailing "\n" or "\nSpeakerName" or "\nSpeakerName:" until space/non-label arrives
            if text.endswith("\n"):
                hold = max(hold, 1)
            else:
                m = _TRAILING_SPEAKER_PREFIX_RE.search(text)
                if m:
                    candidate_word = m.group(0).lstrip("\n").rstrip(":")
                    if candidate_word not in _ALLOWED_LINE_LABELS:
                        hold = max(hold, len(m.group(0)))
        return hold

    def _update_code_fence_state(self, emitted: str) -> None:
        if "```" in emitted:
            if emitted.count("```") % 2 == 1:
                self._in_code_fence = not self._in_code_fence

    def _emit_clean(self, chunk: str) -> str:
        if not chunk:
            return ""
        if not self._emitted_any and self._strip_leading_space:
            chunk = chunk.lstrip(" ")
            if not chunk:
                return ""
        self._emitted_any = True
        self._update_code_fence_state(chunk)
        return chunk

    def feed(self, delta: str) -> str:
        """Consume the next text chunk and return only safe, stop-free text."""
        if self.stopped or not delta:
            return ""
        combined = self._buf + delta
        trimmed, hit, marker = strip_at_stop(
            combined,
            self.stops,
            stop_on_invented_speaker=self._stop_on_invented_speaker and not self._in_code_fence,
        )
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
        trimmed, hit, marker = strip_at_stop(
            self._buf,
            self.stops,
            stop_on_invented_speaker=self._stop_on_invented_speaker and not self._in_code_fence,
        )
        self._buf = ""
        if hit:
            self.stopped = True
            self.matched_stop = marker
        return self._emit_clean(trimmed)

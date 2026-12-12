"""
engine/api/hooks/queue_guard.py — Fair Inference Queue, Burst Cooldown & Lounge Telemetry
===========================================================================================
Protects single-GPU Symon 27B (:9200, CPP_PARALLEL=2) from multi-user thundering herds:
  1. Enforces fair FIFO admission across at most `SYMON_MAX_CONCURRENT_CHATS` GPU slots.
  2. Guards against rapid-fire spam bursts per user/API-key via sliding-window limiter.
  3. Streams non-billing live `queue` progress + rotating tips over SSE while waiting so
     browsers keep the connection alive smoothly and entertain waiting users.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

MAX_CONCURRENT_DEFAULT = max(1, int(os.environ.get("SYMON_MAX_CONCURRENT_CHATS", "2") or 2))
MAX_ULTRA_CONCURRENT_DEFAULT = max(1, int(os.environ.get("SYMON_MAX_ULTRA_CONCURRENT", "1") or 1))
MAX_QUEUE_DEPTH_DEFAULT = max(4, int(os.environ.get("SYMON_QUEUE_MAX_DEPTH", "24") or 24))
BURST_WINDOW_SEC = float(os.environ.get("SYMON_BURST_WINDOW_SEC", "30.0") or 30.0)
BURST_MAX_REQS = max(4, int(os.environ.get("SYMON_BURST_MAX_REQS", "18") or 18))

LOUNGE_TIPS: tuple[str, ...] = (
    "Switch to Sigils mode in the composer to craft custom geometric SVG emblems you can download directly.",
    "Need production UI fast? Code mode HTML blocks include a Live Preview button that runs in an isolated canvas.",
    "Use Reasoning: Off for instant ~0.16s answers, or High / Ultra when debugging tricky architecture tradeoffs.",
    "Symon 27B runs 64 hybrid Gated DeltaNet + Attention layers on dedicated local GPU hardware.",
    "Open + Tools to filter Agents, Plugins, MCPs, and Connectors — built-in gateway tools work right away.",
)


class QueueBusyError(Exception):
    """Raised when queue depth or per-user burst limit is exceeded."""

    def __init__(self, message: str, *, status_code: int = 429, retry_after: int = 4) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass
class QueueTicket:
    ticket_id: str
    user_key: str
    entered_at: float
    guard: "ChatQueueGuard"
    lane: str = "standard"
    cond: threading.Condition = field(default_factory=threading.Condition)
    granted: bool = False
    released: bool = False
    cancelled: bool = False

    def snapshot(self) -> dict[str, Any]:
        return self.guard.ticket_snapshot(self)

    def wait_slice(self, timeout_sec: float = 1.0) -> bool:
        """Wait up to `timeout_sec` for GPU slot admission; returns True once granted."""
        with self.guard._lock:
            self.guard._promote_locked()
            if self.granted:
                return True
            if self.cancelled or self.released:
                return False
        deadline = time.monotonic() + max(0.05, float(timeout_sec))
        while True:
            with self.guard._lock:
                self.guard._promote_locked()
                if self.granted:
                    return True
                if self.cancelled or self.released:
                    return False
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return False
                self.guard._cv.wait(timeout=rem)

    def release(self) -> None:
        self.guard.release_ticket(self)


class ChatQueueGuard:
    """Thread-safe FIFO GPU admission queue + per-caller sliding-window burst guard."""

    def __init__(
        self,
        *,
        max_concurrent: int = MAX_CONCURRENT_DEFAULT,
        max_ultra_concurrent: int = MAX_ULTRA_CONCURRENT_DEFAULT,
        max_queue_depth: int = MAX_QUEUE_DEPTH_DEFAULT,
        burst_window_sec: float = BURST_WINDOW_SEC,
        burst_max_reqs: int = BURST_MAX_REQS,
    ) -> None:
        self.max_concurrent = max(1, int(max_concurrent))
        self.max_ultra_concurrent = max(1, int(max_ultra_concurrent))
        self.max_queue_depth = max(1, int(max_queue_depth))
        self.burst_window_sec = float(burst_window_sec)
        self.burst_max_reqs = max(1, int(burst_max_reqs))
        self.ultra_anti_starve_sec = 25.0

        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._active: dict[str, QueueTicket] = {}
        self._waiting: deque[QueueTicket] = deque()
        self._user_hits: dict[str, deque[float]] = {}
        self._recent_durations: deque[float] = deque([6.5, 8.0], maxlen=20)
        self._pause_depth = 0
        self._completed_turns = 0
        self._rejected_burst = 0
        self._rejected_full = 0
        self._peak_active = 0
        self._peak_waiting = 0

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._pause_depth > 0

    def pause_admissions(self) -> None:
        """Pause promotion of waiting chat turns while exclusive GPU work (e.g. SSD-1B swap) runs."""
        with self._lock:
            self._pause_depth += 1
            self._cv.notify_all()

    def resume_admissions(self) -> None:
        """Resume queued chat turn promotion and wake waiting workers."""
        with self._lock:
            if self._pause_depth > 0:
                self._pause_depth -= 1
            self._promote_locked()
            self._cv.notify_all()

    def wait_until_idle(self, timeout_sec: float = 25.0) -> bool:
        """Wait until all currently active GPU chat lanes finish (or timeout)."""
        deadline = time.monotonic() + max(0.1, float(timeout_sec))
        with self._lock:
            while self._active:
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    return False
                self._cv.wait(timeout=rem)
            return True

    def _promote_locked(self) -> None:
        if self._pause_depth > 0:
            return
        now = time.monotonic()
        # Clean cancelled/released entries at head first
        while self._waiting and (self._waiting[0].cancelled or self._waiting[0].released):
            self._waiting.popleft()

        while self._waiting and len(self._active) < self.max_concurrent:
            active_ultra = sum(1 for t in self._active.values() if t.lane == "ultra")
            chosen_idx: int | None = None
            # Anti-starvation: if oldest Ultra ticket waited >= 25s and ultra slot is free, promote it first
            if active_ultra < self.max_ultra_concurrent:
                for idx, item in enumerate(self._waiting):
                    if item.cancelled or item.released:
                        continue
                    if item.lane == "ultra" and (now - item.entered_at) >= self.ultra_anti_starve_sec:
                        chosen_idx = idx
                        break
            if chosen_idx is None:
                for idx, item in enumerate(self._waiting):
                    if item.cancelled or item.released:
                        continue
                    if item.lane == "ultra" and active_ultra >= self.max_ultra_concurrent:
                        continue
                    chosen_idx = idx
                    break
            if chosen_idx is None:
                break
            nxt = self._waiting[chosen_idx]
            del self._waiting[chosen_idx]
            nxt.granted = True
            self._active[nxt.ticket_id] = nxt
            if len(self._active) > self._peak_active:
                self._peak_active = len(self._active)
            self._cv.notify_all()

    def _avg_turn_sec_locked(self) -> float:
        if not self._recent_durations:
            return 7.0
        return max(3.0, min(45.0, sum(self._recent_durations) / len(self._recent_durations)))

    def enter(self, user_key: str, *, enforce_burst: bool = True, lane: str = "standard") -> QueueTicket:
        now = time.monotonic()
        clean_lane = "ultra" if str(lane or "standard").strip().lower() == "ultra" else "standard"
        with self._lock:
            if enforce_burst:
                hits = self._user_hits.setdefault(user_key, deque())
                cutoff = now - self.burst_window_sec
                while hits and hits[0] < cutoff:
                    hits.popleft()
                if len(hits) >= self.burst_max_reqs:
                    oldest = hits[0] if hits else now
                    wait_s = max(2, int(round((oldest + self.burst_window_sec) - now)))
                    self._rejected_burst += 1
                    raise QueueBusyError(
                        f"Easy there — Symon is catching up on your bursts. Try again in {wait_s}s.",
                        status_code=429,
                        retry_after=wait_s,
                    )
                hits.append(now)

            if len(self._waiting) >= self.max_queue_depth:
                self._rejected_full += 1
                est = int(round((len(self._waiting) / max(1, self.max_concurrent)) * self._avg_turn_sec_locked()))
                raise QueueBusyError(
                    f"Symon's GPU lanes are currently full ({len(self._waiting)} waiting). Please try again in ~{max(5, est)}s.",
                    status_code=503,
                    retry_after=max(5, min(30, est)),
                )

            t = QueueTicket(
                ticket_id=f"q_{uuid.uuid4().hex[:10]}",
                user_key=user_key,
                entered_at=now,
                guard=self,
                lane=clean_lane,
            )
            self._waiting.append(t)
            if len(self._waiting) > self._peak_waiting:
                self._peak_waiting = len(self._waiting)
            self._promote_locked()
            return t

    def ticket_snapshot(self, ticket: QueueTicket) -> dict[str, Any]:
        with self._lock:
            self._promote_locked()
            pos = 0
            if not ticket.granted and not ticket.released and not ticket.cancelled:
                for idx, item in enumerate(self._waiting, start=1):
                    if item.ticket_id == ticket.ticket_id:
                        pos = idx
                        break
            avg = self._avg_turn_sec_locked()
            est_wait = 0 if pos == 0 else max(2, int(round((pos / max(1, self.max_concurrent)) * avg)))
            tip_idx = int((time.monotonic() // 5) + pos) % len(LOUNGE_TIPS)
            return {
                "ticket_id": ticket.ticket_id,
                "position": pos,
                "ahead": max(0, pos - 1),
                "active": len(self._active),
                "queued": len(self._waiting),
                "max_concurrent": self.max_concurrent,
                "est_wait_sec": est_wait,
                "tip": LOUNGE_TIPS[tip_idx],
            }

    def release_ticket(self, ticket: QueueTicket) -> None:
        with self._lock:
            if ticket.released:
                return
            ticket.released = True
            ticket.cancelled = True
            if ticket.ticket_id in self._active:
                self._active.pop(ticket.ticket_id, None)
                self._completed_turns += 1
                dur = max(0.5, time.monotonic() - ticket.entered_at)
                if dur < 180.0:
                    self._recent_durations.append(dur)
            else:
                try:
                    self._waiting.remove(ticket)
                except ValueError:
                    pass
            self._promote_locked()
            self._cv.notify_all()

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._promote_locked()
            q = len(self._waiting)
            a = len(self._active)
            active_ultra = sum(1 for t in self._active.values() if t.lane == "ultra")
            queued_ultra = sum(1 for t in self._waiting if t.lane == "ultra" and not t.cancelled)
            avg = self._avg_turn_sec_locked()
            est_wait = 0 if (a < self.max_concurrent and self._pause_depth == 0) else max(2, int(round(((q + 1) / max(1, self.max_concurrent)) * avg)))
            return {
                "active": a,
                "active_ultra": active_ultra,
                "queued": q,
                "queued_ultra": queued_ultra,
                "paused": self._pause_depth > 0,
                "max_concurrent": self.max_concurrent,
                "max_ultra_concurrent": self.max_ultra_concurrent,
                "max_queue_depth": self.max_queue_depth,
                "est_wait_sec": est_wait,
                "avg_turn_sec": round(avg, 2),
                "completed_turns": self._completed_turns,
                "rejected_burst": self._rejected_burst,
                "rejected_full": self._rejected_full,
                "peak_active": self._peak_active,
                "peak_waiting": self._peak_waiting,
                "busy": a >= self.max_concurrent or self._pause_depth > 0,
            }

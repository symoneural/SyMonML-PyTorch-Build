#!/usr/bin/env python3
"""Tests for ChatQueueGuard FIFO concurrency admission, burst rate-limiting, and SSE lounge."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.gpu_changer import DiscSlot, GpuDiscChanger  # noqa: E402
from engine.api.hooks.queue_guard import ChatQueueGuard, QueueBusyError  # noqa: E402


class ChatQueueGuardTests(unittest.TestCase):
    def test_gpu_disc_changer_cpu_bypass_and_hot_swap(self) -> None:
        changer = GpuDiscChanger()
        cpu_res = changer.acquire_disc("sigils-cutout")
        self.assertFalse(cpu_res["swapped"])
        self.assertEqual(cpu_res["active_disc"], "symon-27b")

        changer.register_disc(
            DiscSlot(
                disc_id="symon-uninstalled-test",
                label="Uninstalled Slot",
                kind="diffusion",
                est_vram_mib=9200,
                installed=False,
                device="gpu",
            )
        )
        with self.assertRaises(RuntimeError):
            changer.acquire_disc("symon-uninstalled-test")

        changer.register_disc(
            DiscSlot(
                disc_id="symon-imager",
                label="Symon Imager",
                kind="diffusion",
                est_vram_mib=5120,
                installed=True,
                device="gpu",
            )
        )
        events = []
        swap_res = changer.acquire_disc(
            "symon-imager",
            drain_fn=lambda: events.append("drain"),
            eject_fn=lambda prev: events.append(f"eject:{prev}"),
            load_fn=lambda nxt: events.append(f"load:{nxt}"),
        )
        self.assertTrue(swap_res["swapped"])
        self.assertEqual(events, ["drain", "eject:symon-27b", "load:symon-imager"])
        st = changer.status()
        self.assertEqual(st["active_disc"], "symon-imager")
        self.assertEqual(st["swap_count"], 1)

    def test_fifo_admission_lounge_snapshot_and_burst_limit(self) -> None:
        g = ChatQueueGuard(max_concurrent=2, max_queue_depth=4, burst_window_sec=30.0, burst_max_reqs=6)
        t1 = g.enter("u1")
        t2 = g.enter("u2")
        self.assertTrue(t1.granted)
        self.assertTrue(t2.granted)

        t3 = g.enter("u3")
        self.assertFalse(t3.granted)
        snap = t3.snapshot()
        self.assertEqual(snap["position"], 1)
        self.assertEqual(snap["active"], 2)
        self.assertGreaterEqual(snap["est_wait_sec"], 2)
        self.assertTrue(bool(snap["tip"]))

        # Releasing t1 immediately promotes FIFO waiter t3
        t1.release()
        self.assertTrue(t3.wait_slice(timeout_sec=0.5))
        self.assertTrue(t3.granted)

        t2.release()
        t3.release()
        st = g.status()
        self.assertEqual(st["active"], 0)
        self.assertEqual(st["queued"], 0)

        # Rapid-fire burst limit triggers polite Retry-After 429
        tickets = []
        for _ in range(6):
            tk = g.enter("spammer")
            tk.release()
            tickets.append(tk)
        with self.assertRaises(QueueBusyError) as ctx:
            g.enter("spammer")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertGreaterEqual(ctx.exception.retry_after, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

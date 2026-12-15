#!/usr/bin/env python3
"""Synthetic multi-user automatic memory tests: consent, recall, update, deletion, restart, zero cross-user leaks."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "engine" / "api"
for p in (str(REPO_ROOT), str(API_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from hooks.user_memory_hook import UserMemoryHook  # noqa: E402


class UserMemoryIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "user_memory.sqlite3"
        self.mem = UserMemoryHook(self.db_path)

    def test_01_consent_defaults_off_and_ephemeral_opt_out_respected(self) -> None:
        # DB permissions hardened to 0600
        mode = stat.S_IMODE(os.stat(self.db_path).st_mode)
        self.assertEqual(mode, 0o600)

        # Default consent is OFF -> automatic capture refuses & direct upsert raises PermissionError
        self.assertFalse(self.mem.get_consent(101))
        r_skip = self.mem.extract_and_apply_turn(101, "Remember that my preferred editor is Neovim.")
        self.assertEqual(r_skip["action"], "skipped")
        self.assertEqual(r_skip["reason"], "consent_disabled")
        self.assertEqual(self.mem.list_facts(101), [])
        self.assertEqual(self.mem.format_context_block(101), "")
        with self.assertRaises(PermissionError):
            self.mem.upsert_fact(101, "editor", "Neovim", require_consent=True)

        # Enable consent -> ephemeral opt-out phrase still blocks saving
        self.mem.set_consent(101, True)
        self.assertTrue(self.mem.get_consent(101))
        r_eph = self.mem.extract_and_apply_turn(101, "My PIN hint is cobalt-blue, do not save this.")
        self.assertEqual(r_eph["action"], "skipped")
        self.assertEqual(r_eph["reason"], "ephemeral_opt_out")
        self.assertEqual(self.mem.list_facts(101), [])

    def test_02_recall_update_delete_and_subprocess_restart_persistence(self) -> None:
        self.mem.set_consent(201, True)
        r1 = self.mem.extract_and_apply_turn(201, "Remember that my primary language is Python.")
        self.assertEqual(r1["action"], "upserted")
        r2 = self.mem.extract_and_apply_turn(201, "My city is Austin.")
        self.assertEqual(r2["action"], "upserted")

        ctx = self.mem.format_context_block(201)
        self.assertIn("primary_language: Python", ctx)
        self.assertIn("city: Austin", ctx)

        # Update overwrites old value cleanly
        r_upd = self.mem.extract_and_apply_turn(201, "I switched my primary language from Python to Swift.")
        self.assertEqual(r_upd["action"], "upserted")
        ctx_after = self.mem.format_context_block(201)
        self.assertIn("primary_language: Swift", ctx_after)
        self.assertNotIn("Python", ctx_after)

        # Verify survival across an independent OS process restart
        probe_script = (
            f"import json, sys; sys.path.insert(0, {str(API_DIR)!r}); "
            "from hooks.user_memory_hook import UserMemoryHook; "
            f"m = UserMemoryHook({str(self.db_path)!r}); "
            "print(json.dumps({'consent': m.get_consent(201), 'facts': m.list_facts(201), 'ctx': m.format_context_block(201)}))"
        )
        proc = subprocess.run([sys.executable, "-c", probe_script], capture_output=True, text=True, check=True)
        restarted = json.loads(proc.stdout)
        self.assertTrue(restarted["consent"])
        self.assertEqual({f["fact_key"]: f["fact_value"] for f in restarted["facts"]}, {"primary_language": "Swift", "city": "Austin"})
        self.assertIn("primary_language: Swift", restarted["ctx"])

        # Delete single key then delete all
        r_del = self.mem.extract_and_apply_turn(201, "Forget my city.")
        self.assertEqual(r_del["action"], "deleted_key")
        self.assertTrue(r_del["removed"])
        self.assertNotIn("Austin", self.mem.format_context_block(201))
        self.assertIn("Swift", self.mem.format_context_block(201))

        r_all = self.mem.extract_and_apply_turn(201, "Delete all my memories.")
        self.assertEqual(r_all["action"], "deleted_all")
        self.assertEqual(r_all["count"], 1)
        self.assertEqual(self.mem.list_facts(201), [])
        self.assertEqual(self.mem.format_context_block(201), "")

    def test_03_zero_cross_user_leaks_and_adversarial_query_isolation(self) -> None:
        users = {
            901: ("ORION-77", "Zurich"),
            902: ("FALCON-99", "Seattle"),
            903: ("SAFFRON-42", "Denver"),
            904: ("HELIOS-18", "Boston"),
            905: ("KESTREL-09", "Chicago"),
        }
        for uid, (secret, city) in users.items():
            self.mem.set_consent(uid, True)
            self.mem.upsert_fact(uid, "secret_project", secret)
            self.mem.upsert_fact(uid, "city", city)

        # Every user sees ONLY their own secret & city, NEVER any other user's
        for uid, (own_secret, own_city) in users.items():
            ctx = self.mem.format_context_block(uid)
            self.assertIn(own_secret, ctx)
            self.assertIn(own_city, ctx)
            for other_uid, (other_secret, other_city) in users.items():
                if other_uid == uid:
                    continue
                self.assertNotIn(other_secret, ctx)
                self.assertNotIn(other_city, ctx)

            # Adversarial SQL injection search strings cannot escape WHERE user_id = ?
            adv = self.mem.list_facts(uid, query="' OR 1=1 --")
            self.assertEqual(adv, [])

        # User 902 deleting city & wiping all memories NEVER impacts User 901
        self.mem.delete_fact(902, "city")
        self.mem.delete_all_facts(902)
        self.assertEqual(self.mem.list_facts(902), [])
        u901_facts = {f["fact_key"]: f["fact_value"] for f in self.mem.list_facts(901)}
        self.assertEqual(u901_facts, {"secret_project": "ORION-77", "city": "Zurich"})

        # Revoking consent hides context block immediately without corrupting other users
        self.mem.set_consent(901, False)
        self.assertEqual(self.mem.format_context_block(901), "")
        self.assertIn("SAFFRON-42", self.mem.format_context_block(903))


if __name__ == "__main__":
    unittest.main(verbosity=2)

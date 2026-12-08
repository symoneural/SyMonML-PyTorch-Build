import tempfile
import unittest
from pathlib import Path

from engine.api.hooks.auth_hook import AccessChangedError, AuthAccessHook


class ReviewedRouteAccessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hook = AuthAccessHook(Path(tmp.name) / "auth.sqlite")
        self.user = self.hook.create_user("qa-access@example.test", role="customer")
        self.lab = self.hook.create_route(slug="/qa-learning", name="Learning fixture")
        self.docs = self.hook.create_route(slug="/qa-docs", name="Docs fixture")
        self.training = next(x for x in self.hook.list_routes() if x["slug"] == "/symontraining")

    def change(self, route, allowed=True, expected=False):
        return {"route_id": route["id"], "allowed": allowed, "expected_allowed": expected}

    def test_grant_and_revoke_without_role_change(self):
        user = self.hook.apply_user_route_access(self.user["id"], [self.change(self.lab), self.change(self.docs)])
        self.assertEqual(user["role"], "customer")
        self.assertTrue(self.hook.check_route_access(self.lab["slug"], user)["allowed"])
        user = self.hook.apply_user_route_access(user["id"], [self.change(self.lab, False, True)])
        self.assertFalse(self.hook.check_route_access(self.lab["slug"], user)["allowed"])
        self.assertTrue(self.hook.check_route_access(self.docs["slug"], user)["allowed"])

    def test_admin_only_change_rejects_entire_batch(self):
        with self.assertRaisesRegex(ValueError, "policy"):
            self.hook.apply_user_route_access(self.user["id"], [self.change(self.lab), self.change(self.training)])
        self.assertNotIn(self.lab["id"], self.hook.get_user_access(self.user["id"])["route_ids"])

    def test_stale_review_rejects_entire_batch(self):
        self.hook.set_user_route_access(self.user["id"], self.docs["id"], True)
        with self.assertRaises(AccessChangedError):
            self.hook.apply_user_route_access(self.user["id"], [self.change(self.lab), self.change(self.docs)])
        self.assertNotIn(self.lab["id"], self.hook.get_user_access(self.user["id"])["route_ids"])

    def test_legacy_locked_grant_does_not_appear_as_effective(self):
        with self.hook._connect() as db:
            db.execute("INSERT INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                       (self.user["id"], self.training["id"]))
        user = self.hook.get_user_access(self.user["id"])
        self.assertIn(self.training["id"], user["route_ids"])
        self.assertNotIn(self.training["slug"], [r["slug"] for r in user["accessible_routes"]])
        self.assertEqual(self.hook.check_route_access(self.training["slug"], user)["status"], 403)

    def test_admin_route_cannot_be_published_or_deleted(self):
        self.assertTrue(self.training["admin_only"])
        with self.assertRaises(ValueError):
            self.hook.update_route(self.training["id"], is_public=True)
        with self.assertRaises(ValueError):
            self.hook.create_route(slug="/symontraining/extra", name="Extra", is_public=True)
        with self.assertRaises(ValueError):
            self.hook.delete_route(self.training["id"])

    def test_public_route_is_not_an_individual_grant(self):
        public = self.hook.create_route(slug="/qa-public", name="Public fixture", is_public=True)
        with self.assertRaisesRegex(ValueError, "policy"):
            self.hook.set_user_route_access(self.user["id"], public["id"], True)
        self.assertTrue(self.hook.check_route_access(public["slug"], None)["allowed"])

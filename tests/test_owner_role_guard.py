#!/usr/bin/env python3
"""Only an owner may grant or remove the owner role; the last owner can never be demoted or deactivated.

Through the real HTTP routes with real sessions, on a fresh auth database seeded the way production is
(one owner, one admin). Covers the three ways an admin could take the owner account before the fix:
  PATCH /api/admin/users/{id}        promote self to owner, demote or deactivate the owner
  POST  /api/admin/users             create a new owner account
  POST  /api/admin/users/{id}/invite issue a password-setting invite for the owner's account
"""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from engine.api import dependencies  # noqa: E402
from engine.api.hooks.auth_hook import SYSTEM_ACTOR, AuthAccessHook, INITIAL_USERS, SESSION_COOKIE_NAME  # noqa: E402
from engine.api.routes import auth_and_access  # noqa: E402

OWNER_EMAIL = next(email for email, role in INITIAL_USERS if role == "owner")
ADMIN_EMAIL = next(email for email, role in INITIAL_USERS if role == "admin")


class OwnerRoleGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = AuthAccessHook(Path(tmp.name) / "auth.sqlite")
        rt = SimpleNamespace(auth_hook=self.auth, ADMIN_TOKEN="test-only", REQUIRE_AUTH_ENV=False)
        rt._extract_session_user = partial(dependencies.extract_session_user, rt)
        vars(rt).update(dependencies.make_auth_dependencies(rt))
        app = FastAPI()
        dependencies.register_security_middleware(app, rt, [])
        app.include_router(auth_and_access.build_router(rt))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        by_email = {u["email"]: u for u in self.auth.list_users()}
        self.owner, self.admin = by_email[OWNER_EMAIL], by_email[ADMIN_EMAIL]
        self.member = self.auth.create_user("member@example.test", role="member", password="MemberPass!123")
        for user in (self.owner, self.admin):
            invite = self.auth.create_invite_token(user["id"])
            self.auth.consume_invite_and_set_password(invite["token"], "FixturePass!123")
        self.owner_session = self.auth.authenticate_and_create_session(OWNER_EMAIL, "FixturePass!123")[0]
        self.admin_session = self.auth.authenticate_and_create_session(ADMIN_EMAIL, "FixturePass!123")[0]

    def as_(self, session: str) -> TestClient:
        self.client.cookies.set(SESSION_COOKIE_NAME, session)
        return self.client

    def role(self, user_id: int) -> tuple[str, bool]:
        u = next(u for u in self.auth.list_users() if u["id"] == user_id)
        return u["role"], bool(u["active"])

    def patch(self, session: str, user_id: int, **body) -> int:
        return self.as_(session).patch(f"/api/admin/users/{user_id}", json=body).status_code

    # --- an admin cannot touch the owner role -------------------------------------------------

    def test_admin_cannot_promote_self_or_anyone_to_owner(self) -> None:
        self.assertEqual(self.patch(self.admin_session, self.admin["id"], role="owner"), 403)
        self.assertEqual(self.patch(self.admin_session, self.member["id"], role="owner"), 403)
        self.assertEqual(self.role(self.admin["id"]), ("admin", True))
        self.assertEqual(self.role(self.member["id"]), ("member", True))

    def test_admin_cannot_demote_or_deactivate_the_owner(self) -> None:
        self.assertEqual(self.patch(self.admin_session, self.owner["id"], role="admin"), 403)
        self.assertEqual(self.patch(self.admin_session, self.owner["id"], role="customer"), 403)
        self.assertEqual(self.patch(self.admin_session, self.owner["id"], active=False), 403)
        self.assertEqual(self.role(self.owner["id"]), ("owner", True))

    def test_admin_cannot_create_an_owner_or_take_the_owners_password(self) -> None:
        c = self.as_(self.admin_session)
        self.assertEqual(c.post("/api/admin/users", json={"email": "new-owner@example.test", "role": "owner"}).status_code, 403)
        self.assertNotIn("new-owner@example.test", [u["email"] for u in self.auth.list_users()])
        self.assertEqual(c.post(f"/api/admin/users/{self.owner['id']}/invite").status_code, 403)

    def test_admin_cannot_mint_a_token_bound_to_the_owner(self) -> None:
        """A bearer token bound to the owner acts as the owner on bearer routes."""
        body = {"user_id": self.owner["id"], "label": "x", "scope": "admin"}
        self.assertEqual(self.as_(self.admin_session).post("/api/admin/tokens", json=body).status_code, 403)
        self.assertEqual([t for t in self.auth.list_api_tokens() if t.get("user_id") == self.owner["id"]], [])
        self.assertEqual(self.as_(self.owner_session).post("/api/admin/tokens", json=body).status_code, 200)
        own = {"user_id": self.admin["id"], "label": "mine", "scope": "admin"}
        self.assertEqual(self.as_(self.admin_session).post("/api/admin/tokens", json=own).status_code, 200)

    def test_admin_cannot_reactivate_a_deactivated_owner(self) -> None:
        """Turning an owner account back on is the owners' decision, like turning it off."""
        self.assertEqual(self.patch(self.owner_session, self.member["id"], role="owner"), 200)
        self.assertEqual(self.patch(self.owner_session, self.member["id"], active=False), 200)
        self.assertEqual(self.patch(self.admin_session, self.member["id"], active=True), 403)
        self.assertEqual(self.role(self.member["id"]), ("owner", False))
        self.assertEqual(self.patch(self.owner_session, self.member["id"], active=True), 200)
        self.assertEqual(self.role(self.member["id"]), ("owner", True))

    def test_admin_keeps_ordinary_powers(self) -> None:
        self.assertEqual(self.patch(self.admin_session, self.member["id"], role="admin"), 200)
        self.assertEqual(self.patch(self.admin_session, self.member["id"], active=False), 200)
        c = self.as_(self.admin_session)
        self.assertEqual(c.post("/api/admin/users", json={"email": "m2@example.test", "role": "member"}).status_code, 200)
        self.assertEqual(c.post(f"/api/admin/users/{self.member['id']}/invite").status_code, 200)

    # --- an owner can, except leave the site ownerless ----------------------------------------

    def test_owner_grants_and_removes_owner(self) -> None:
        self.assertEqual(self.patch(self.owner_session, self.admin["id"], role="owner"), 200)
        self.assertEqual(self.role(self.admin["id"]), ("owner", True))
        self.assertEqual(self.patch(self.owner_session, self.admin["id"], role="admin"), 200)
        c = self.as_(self.owner_session)
        self.assertEqual(c.post("/api/admin/users", json={"email": "co@example.test", "role": "owner"}).status_code, 200)
        self.assertEqual(c.post(f"/api/admin/users/{self.owner['id']}/invite").status_code, 200)

    def test_last_owner_cannot_be_demoted_or_deactivated(self) -> None:
        self.assertEqual(self.patch(self.owner_session, self.owner["id"], role="admin"), 400)
        self.assertEqual(self.patch(self.owner_session, self.owner["id"], active=False), 400)
        self.assertEqual(self.role(self.owner["id"]), ("owner", True))
        with self.assertRaises(ValueError):  # not even an in-process caller
            self.auth.update_user(self.owner["id"], actor=SYSTEM_ACTOR, role="member")
        # With a second owner, the first may step down.
        self.assertEqual(self.patch(self.owner_session, self.admin["id"], role="owner"), 200)
        self.assertEqual(self.patch(self.owner_session, self.owner["id"], role="admin"), 200)

    def test_demoted_owner_loses_the_power_at_once(self) -> None:
        """The actor's role is re-read from the database, not trusted from the session."""
        self.assertEqual(self.patch(self.owner_session, self.admin["id"], role="owner"), 200)
        new_owner_session = self.auth.authenticate_and_create_session(ADMIN_EMAIL, "FixturePass!123")[0]
        self.assertEqual(self.patch(new_owner_session, self.owner["id"], role="admin"), 200)
        # The original owner's still-open session is now an admin's: no more owner powers.
        self.assertEqual(self.patch(self.owner_session, self.member["id"], role="owner"), 403)

    def test_update_user_requires_an_actor(self) -> None:
        with self.assertRaises(TypeError):
            self.auth.update_user(self.member["id"], role="admin")  # type: ignore[call-arg]

    def test_concurrent_owner_demotion_never_leaves_zero_owners(self) -> None:
        """Two active owners racing to demote each other cannot both succeed under BEGIN IMMEDIATE."""
        self.assertEqual(self.patch(self.owner_session, self.admin["id"], role="owner"), 200)
        owner_a = {"id": self.owner["id"], "role": "owner", "email": self.owner["email"]}
        owner_b = {"id": self.admin["id"], "role": "owner", "email": self.admin["email"]}
        barrier = threading.Barrier(2)
        outcomes: list[tuple[str, str]] = []
        lock = threading.Lock()

        def _demote(actor: dict[str, object], target_id: int) -> None:
            barrier.wait()
            try:
                self.auth.update_user(target_id, actor=actor, role="admin")
                result = ("ok", "")
            except (ValueError, PermissionError) as exc:
                result = ("blocked", str(exc))
            with lock:
                outcomes.append(result)

        t1 = threading.Thread(target=_demote, args=(owner_a, self.admin["id"]))
        t2 = threading.Thread(target=_demote, args=(owner_b, self.owner["id"]))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(len(outcomes), 2, outcomes)
        ok_count = sum(1 for status, _ in outcomes if status == "ok")
        blocked_count = sum(1 for status, _ in outcomes if status == "blocked")
        self.assertEqual(ok_count, 1, outcomes)
        self.assertEqual(blocked_count, 1, outcomes)
        active_owners = [u for u in self.auth.list_users() if u["role"] == "owner" and u["active"]]
        self.assertEqual(len(active_owners), 1, active_owners)


if __name__ == "__main__":
    unittest.main()

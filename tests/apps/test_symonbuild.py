#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Verification suite for SymonBuild (`engine.app.symonbuild`, `/api/symonbuild/*`, `scripts/symonbuild.py`)."""
from __future__ import annotations

import ast
import inspect
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
import uuid
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api import dependencies
from engine.api.routes import symonbuild as symonbuild_routes
from engine.app import apps_status, symonbuild
from engine.app.symonbuild import cooker as C
from scripts import symonbuild as symonbuild_cli

REPO_ROOT = Path(__file__).resolve().parents[2]
_VERSION_RE = re.compile(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", re.M)


def _write_conf(root: Path, layers_text: str, *, with_local: bool = True) -> str:
    conf = root / "build" / "conf"
    conf.mkdir(parents=True, exist_ok=True)
    if with_local:
        (conf / "local.conf").write_text('MACHINE ?= "symon-x86-64"\n', encoding="utf-8")
    (conf / "bblayers.conf").write_text(
        'LCONF_VERSION = "7"\nBBPATH = "${TOPDIR}"\nBBFILES ?= ""\n\n'
        f'BBLAYERS ?= " \\\n{layers_text}  "\n',
        encoding="utf-8",
    )
    return str(conf)


def _init_git_repo(repo_dir: Path) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "SymonTest",
        "GIT_AUTHOR_EMAIL": "test@symoneural.local",
        "GIT_COMMITTER_NAME": "SymonTest",
        "GIT_COMMITTER_EMAIL": "test@symoneural.local",
    }
    subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, env=env, timeout=15)
    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True, env=env, timeout=15)
    subprocess.run(
        ["git", "-C", str(repo_dir), "commit", "-q", "-m", "fixture"],
        check=True,
        env=env,
        timeout=15,
    )
    out = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return out.stdout.strip()


class SymonBuildInvariantTests(unittest.TestCase):
    def test_01_this_unit_never_starts_a_build(self) -> None:
        """AST proof: only `df` and `git` argv vectors, every subprocess.run has timeout and no shell."""
        src = inspect.getsource(C)
        tree = ast.parse(src)

        allowed = {"df", "git"}
        for node in ast.walk(tree):
            if isinstance(node, ast.List) and node.elts:
                head = node.elts[0]
                if isinstance(head, ast.Constant) and isinstance(head.value, str):
                    self.assertIn(
                        head.value,
                        allowed,
                        f"an argument vector cooker.py could run starts with {head.value!r}",
                    )

        runs = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "run"
        ]
        self.assertTrue(runs, "expected subprocess.run calls in cooker.py")
        for call in runs:
            kw = {k.arg for k in call.keywords}
            self.assertIn("timeout", kw, "subprocess.run call missing timeout")
            self.assertNotIn("shell", kw, "subprocess.run must never pass shell=")

        for banned in ("subprocess.Popen", "os.system", "os.exec", "shell=True", "eval("):
            self.assertNotIn(banned, src, f"cooker.py must never reference {banned!r}")

    def test_02_cooker_live_names_neither_forbidden_process_utility(self) -> None:
        src = inspect.getsource(C.cooker_live)
        self.assertNotIn("pgrep", src)
        self.assertNotIn("pkill", src)
        self.assertIn("/proc", src)
        whole = inspect.getsource(C)
        self.assertNotIn("pgrep", whole)
        self.assertNotIn("pkill", whole)

    def test_03_domain_package_is_framework_free_and_apps_count_preserved(self) -> None:
        forbidden = {"fastapi", "flask", "starlette", "uvicorn"}
        for mod in (C, symonbuild):
            tree = ast.parse(inspect.getsource(mod))
            imported: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(a.name.split(".")[0].lower() for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0].lower())
            self.assertFalse(imported & forbidden, f"{mod.__name__} imported web framework: {imported & forbidden}")
        self.assertEqual(apps_status()["count"], 6)
        st = symonbuild.status()
        self.assertEqual(st["id"], "symonbuild")
        self.assertTrue(st["read_only"])
        self.assertEqual(len(st["endpoints"]), 7)

    def test_04_program_names_matches_executable_not_cmdline_decoy(self) -> None:
        decoy = ["bash", "-c", "marker=bitbake-worker; sleep 25; echo $marker"]
        self.assertFalse(set(C._program_names(decoy, "/usr/bin/bash")) & C.COOKER_PROGRAMS)

        grep_shaped = ["python3", "-c", "print('bitbake bitbake-server')"]
        self.assertFalse(set(C._program_names(grep_shaped, "/usr/bin/python3.13")) & C.COOKER_PROGRAMS)

        direct = ["/x/bitbake/bin/bitbake", "-c", "build", "symon-image-thinclient"]
        self.assertIn("bitbake", C._program_names(direct, None))

        behind_interpreter = ["python3", "/x/bitbake/bin/bitbake-worker"]
        self.assertIn("bitbake-worker", C._program_names(behind_interpreter, "/usr/bin/python3.13"))

    def test_05_cooker_live_never_reports_self_or_parent(self) -> None:
        k = C.cooker_live()
        pids = {p["pid"] for p in k["processes"]}
        self.assertNotIn(os.getpid(), pids)
        self.assertNotIn(os.getppid(), pids)
        self.assertIn(os.getpid(), k["evidence"]["excluded_pids"])
        self.assertGreater(k["evidence"]["entries_examined"], 1)
        self.assertIs(k["safe_to_edit_recipes"], not k["live"])
        self.assertEqual(k["live"], bool(k["processes"]))


class SymonBuildFixtureTests(unittest.TestCase):
    def test_06_bitbakes_reads_file_versions_spread_and_pin_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Standalone git bitbake repo pinned at 2.19.1
            bb_pinned = tmp / "canonical" / "bitbake"
            (bb_pinned / "bin").mkdir(parents=True)
            (bb_pinned / "bin" / "bitbake").write_text('__version__ = "2.19.1"\n', encoding="utf-8")
            rev_pinned = _init_git_repo(bb_pinned)

            # Vendored bitbake inside a parent repo (must NOT report parent repo HEAD as bitbake's revision)
            parent_repo = tmp / "poky"
            (parent_repo / "bitbake" / "bin").mkdir(parents=True)
            (parent_repo / "bitbake" / "bin" / "bitbake").write_text('__version__ = "2.8.1"\n', encoding="utf-8")
            _init_git_repo(parent_repo)

            pin_dir = tmp / "pins" / "build" / "pins"
            pin_dir.mkdir(parents=True)
            (pin_dir / "bitbake.json").write_text(
                json.dumps({"component": "bitbake", "intended_revision": rev_pinned, "intended_tag_version": "2.19.1"}),
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_ROOTS": str(tmp), "SYM_BUILD_PIN_TREE": str(tmp / "pins")},
            ), mock.patch.object(C.shutil, "which", return_value=None):
                b = C.bitbakes()

            self.assertEqual(b["count"], 2)
            self.assertTrue(b["diverges"])
            self.assertEqual(b["versions"], ["2.19.1", "2.8.1"])
            self.assertEqual(b["canonical"], [str(bb_pinned / "bin" / "bitbake")])
            self.assertIn("pin resolves the spread", b["canonical_note"])

            by_ver = {row["version"]: row for row in b["found"]}
            self.assertEqual(by_ver["2.19.1"]["revision"], rev_pinned)
            self.assertTrue(by_ver["2.19.1"]["matches_pin"])
            self.assertIsNone(by_ver["2.8.1"]["revision"])
            self.assertFalse(by_ver["2.8.1"]["matches_pin"])

            for row in b["found"]:
                self.assertTrue(row["device"])
                m = _VERSION_RE.search(Path(row["path"]).read_text(encoding="utf-8")[:8192])
                self.assertIsNotNone(m)
                self.assertEqual(row["version"], m.group(1))

    def test_07_devtools_negative_and_positive_controls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with mock.patch.dict(os.environ, {"SYM_BUILD_ROOTS": str(tmp)}), mock.patch.object(
                C.shutil, "which", return_value=None
            ):
                empty = C.devtools()
            self.assertFalse(empty["complete"])
            self.assertEqual(set(empty["missing"]), set(C.OE_TOOLS))
            self.assertEqual({t["tool"] for t in empty["tools"]}, set(C.OE_TOOLS))
            for name in C.OE_TOOLS:
                self.assertIn(name, empty["why"])

            scripts_dir = tmp / "oe" / "scripts"
            scripts_dir.mkdir(parents=True)
            for tool in C.OE_TOOLS:
                (scripts_dir / tool).write_text("#!/bin/sh\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"SYM_BUILD_ROOTS": str(tmp)}), mock.patch.object(
                C.shutil, "which", return_value=None
            ):
                full = C.devtools()
            self.assertTrue(full["complete"])
            self.assertEqual(full["missing"], [])

    def test_08_configs_missing_usable_and_unresolved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            present = tmp / "meta-real"
            (present / "conf").mkdir(parents=True)
            (present / "conf" / "layer.conf").write_text('BBFILE_COLLECTIONS += "meta-real"\n', encoding="utf-8")
            missing = tmp / "nowhere" / "meta"

            conf_broken = _write_conf(tmp / "case_broken", f"  {missing}  \\\n  {present}  \\\n")
            conf_usable = _write_conf(tmp / "case_usable", f"  {present}  \\\n")
            conf_unres = _write_conf(tmp / "case_unres", "  ${TOPDIR}/sources/meta-oe  \\\n")

            with mock.patch.dict(os.environ, {"SYM_BUILD_ROOTS": str(tmp)}):
                out = C.configs()

            by_dir = {c["conf_dir"]: c for c in out["configs"]}
            self.assertEqual(by_dir[conf_broken]["missing"], [str(missing)])
            self.assertFalse(by_dir[conf_broken]["all_layers_present"])
            self.assertIn({"conf_dir": conf_broken, "missing": [str(missing)]}, out["broken"])

            self.assertEqual(by_dir[conf_usable]["missing"], [])
            self.assertTrue(by_dir[conf_usable]["all_layers_present"])
            self.assertIn(conf_usable, out["usable"])

            self.assertIsNone(by_dir[conf_unres]["layers"][0]["exists"])
            self.assertEqual(by_dir[conf_unres]["missing"], [])
            self.assertEqual(by_dir[conf_unres]["unresolved"], ["${TOPDIR}/sources/meta-oe"])
            self.assertFalse(by_dir[conf_unres]["all_layers_present"])

    def test_09_layers_discovers_symon_os_and_acquired_state(self) -> None:
        fw_root = REPO_ROOT / "firmware"
        with mock.patch.dict(os.environ, {"SYM_BUILD_ROOTS": str(fw_root)}):
            symon_layers = C.layers()
        names = {row["name"] for row in symon_layers["layers"]}
        self.assertTrue({"symon", "symon-bsp", "symon-distro"}.issubset(names), names)
        for row in symon_layers["layers"]:
            self.assertEqual(row["placement"], "symonstack")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            unpinned = tmp / "meta-local"
            (unpinned / "conf").mkdir(parents=True)
            (unpinned / "conf" / "layer.conf").write_text('BBFILE_COLLECTIONS += "meta-local"\n', encoding="utf-8")

            pinned = tmp / "meta-pinned"
            (pinned / "conf").mkdir(parents=True)
            (pinned / "conf" / "layer.conf").write_text('BBFILE_COLLECTIONS += "meta-pinned"\n', encoding="utf-8")

            pin_dir = tmp / "pins"
            pin_dir.mkdir(parents=True)
            (pin_dir / "meta-pinned.json").write_text(
                json.dumps({"component": "meta-pinned", "intended_revision": "deadbeef"}),
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_ROOTS": str(tmp), "SYM_BUILD_PIN_TREE": str(pin_dir)},
            ):
                out = C.layers()
            by_name = {r["name"]: r for r in out["layers"]}
            self.assertEqual(by_name["meta-local"]["state"], "PRESENT")
            self.assertEqual(by_name["meta-pinned"]["state"], "ACQUIRED")
            self.assertEqual(by_name["meta-pinned"]["pinned_revision"], "deadbeef")
            self.assertEqual(out["acquired"], 1)
            self.assertEqual(out["present"], 1)

    def test_10_buildable_negative_and_positive_controls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty"
            empty.mkdir()
            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_ROOTS": str(empty), "SYM_BUILD_PIN_TREE": str(empty)},
            ), mock.patch.object(C.shutil, "which", return_value=None):
                blocked = C.buildable()
            self.assertFalse(blocked["buildable"])
            self.assertEqual(set(blocked["blocked_by"]), {p["name"] for p in blocked["preconditions"]})
            self.assertTrue(blocked["why"].startswith("blocked on:"))

            ready = Path(td) / "ready"
            bb = ready / "bitbake"
            (bb / "bin").mkdir(parents=True)
            (bb / "bin" / "bitbake").write_text('__version__ = "2.8.1"\n', encoding="utf-8")
            rev = _init_git_repo(bb)

            pin_dir = ready / "pins"
            pin_dir.mkdir()
            (pin_dir / "bitbake.json").write_text(
                json.dumps({"component": "bitbake", "intended_revision": rev}),
                encoding="utf-8",
            )

            for tool in C.OE_TOOLS:
                p = ready / "oe" / "scripts" / tool
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#!/bin/sh\n", encoding="utf-8")

            layer = ready / "meta-ok"
            (layer / "conf").mkdir(parents=True)
            (layer / "conf" / "layer.conf").write_text('BBFILE_COLLECTIONS += "meta-ok"\n', encoding="utf-8")
            _write_conf(ready, f"  {layer}  \\\n")

            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_ROOTS": str(ready), "SYM_BUILD_PIN_TREE": str(pin_dir)},
            ), mock.patch.object(C.shutil, "which", return_value=None):
                ok = C.buildable()
            self.assertTrue(ok["buildable"], ok)
            self.assertEqual(ok["blocked_by"], [])


class SymonBuildHttpAndCliTests(unittest.TestCase):
    def test_11_standalone_app_auth_and_all_routes(self) -> None:
        token = uuid.uuid4().hex
        with tempfile.TemporaryDirectory() as td:
            # Off-loopback without token -> health 200, capabilities 503
            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_HOST": "0.0.0.0", "SYM_BUILD_ROOTS": td},
                clear=False,
            ):
                os.environ.pop("SYM_BUILD_TOKEN", None)
                c = TestClient(symonbuild_routes.create_standalone_app())
                self.assertEqual(c.get("/api/symonbuild/health").status_code, 200)
                self.assertEqual(c.get("/api/symonbuild/cooker-live").status_code, 503)
                self.assertEqual(c.get("/api/symonbuild/buildable").status_code, 503)

            # Loopback without token -> open
            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_HOST": "127.0.0.1", "SYM_BUILD_ROOTS": td},
                clear=False,
            ):
                os.environ.pop("SYM_BUILD_TOKEN", None)
                c = TestClient(symonbuild_routes.create_standalone_app())
                self.assertEqual(c.get("/api/symonbuild/health").status_code, 200)
                self.assertEqual(c.get("/api/symonbuild/cooker-live").status_code, 200)

            # Off-loopback with token -> wrong token 401, valid token 200 across all 6 routes
            with mock.patch.dict(
                os.environ,
                {"SYM_BUILD_HOST": "0.0.0.0", "SYM_BUILD_TOKEN": token, "SYM_BUILD_ROOTS": td},
                clear=False,
            ):
                c = TestClient(symonbuild_routes.create_standalone_app())
                self.assertEqual(
                    c.get("/api/symonbuild/cooker-live", headers={"Authorization": "Bearer wrong"}).status_code,
                    401,
                )
                hdr = {"Authorization": f"Bearer {token}"}
                for path in ("bitbakes", "devtools", "configs", "layers", "cooker-live", "buildable"):
                    r = c.get(f"/api/symonbuild/{path}", headers=hdr)
                    self.assertEqual(r.status_code, 200, f"{path}: {r.text}")
                    self.assertIn("evidence", r.json())

    def test_12_mounted_router_enforces_symonstack_admin_and_build_token(self) -> None:
        build_token = uuid.uuid4().hex
        admin_token = uuid.uuid4().hex

        class FakeAuthHook:
            def get_session_user(self, cookie_val: str | None):
                if cookie_val == "owner-sess":
                    return {"id": 1, "email": "owner@symoneural.com", "role": "owner", "active": True}
                if cookie_val == "cust-sess":
                    return {"id": 2, "email": "user@example.com", "role": "customer", "active": True}
                return None

            def verify_api_token(self, token: str, required_scope: str = ""):
                return None

        rt = SimpleNamespace(
            auth_hook=FakeAuthHook(),
            ADMIN_TOKEN=admin_token,
            REQUIRE_AUTH_ENV=False,
        )
        rt._extract_session_user = lambda request, symon_session=None: dependencies.extract_session_user(
            rt, request, symon_session
        )
        deps = dependencies.make_auth_dependencies(rt)
        rt.require_admin_auth = deps["require_admin_auth"]

        app = FastAPI()
        app.include_router(symonbuild_routes.build_router(rt), prefix="/api/symonbuild")
        client = TestClient(app)

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"SYM_BUILD_ROOTS": td, "SYM_BUILD_TOKEN": build_token},
        ):
            # Health stays public even over remote host
            self.assertEqual(
                client.get("/api/symonbuild/health", headers={"Host": "symoneural.com"}).status_code,
                200,
            )
            # Anonymous remote access denied (401)
            self.assertEqual(
                client.get("/api/symonbuild/cooker-live", headers={"Host": "symoneural.com"}).status_code,
                401,
            )
            # Customer session denied (403)
            client.cookies.set("symon_session", "cust-sess")
            self.assertEqual(
                client.get("/api/symonbuild/cooker-live", headers={"Host": "symoneural.com"}).status_code,
                403,
            )
            # Owner session allowed (200)
            client.cookies.set("symon_session", "owner-sess")
            r_owner = client.get("/api/symonbuild/cooker-live", headers={"Host": "symoneural.com"})
            client.cookies.clear()
            self.assertEqual(r_owner.status_code, 200)
            self.assertIn("evidence", r_owner.json())

            # SYM_BUILD_TOKEN Bearer allowed (200)
            r_tok = client.get(
                "/api/symonbuild/buildable",
                headers={"Host": "symoneural.com", "Authorization": f"Bearer {build_token}"},
            )
            self.assertEqual(r_tok.status_code, 200)
            self.assertIn("blocked_by", r_tok.json())

            # BuildError maps cleanly to 409 Conflict
            with mock.patch.object(C, "buildable", side_effect=C.BuildError("boom")):
                r_err = client.get(
                    "/api/symonbuild/buildable",
                    headers={"Authorization": f"Bearer {build_token}"},
                )
            self.assertEqual(r_err.status_code, 409)
            self.assertEqual(r_err.json()["detail"], "boom")

    def test_13_cli_status_cooker_live_and_strict_buildable(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"SYM_BUILD_ROOTS": td, "SYM_BUILD_PIN_TREE": td},
        ), mock.patch.object(C.shutil, "which", return_value=None):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = symonbuild_cli.main(["status", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertIn("cooker_live", payload)
            self.assertIn("buildable", payload)
            self.assertFalse(payload["buildable"]["buildable"])

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = symonbuild_cli.main(["buildable", "--strict", "--json"])
            self.assertEqual(rc2, 1)

            with mock.patch.object(
                C,
                "cooker_live",
                return_value={"live": True, "safe_to_edit_recipes": False, "why": "bitbake pid 99", "processes": [], "count": 1, "evidence": {}},
            ):
                buf3 = io.StringIO()
                with redirect_stdout(buf3):
                    rc3 = symonbuild_cli.main(["cooker-live", "--fail-if-live"])
                self.assertEqual(rc3, 2)

    def test_14_canonical_engine_api_app_mounts_all_seven_routes(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_AUTOLOAD": "0"}):
            from engine.api import app as api_app

        paths = set(api_app.app.openapi()["paths"].keys())
        expected = {
            "/api/symonbuild/health",
            "/api/symonbuild/bitbakes",
            "/api/symonbuild/devtools",
            "/api/symonbuild/configs",
            "/api/symonbuild/layers",
            "/api/symonbuild/cooker-live",
            "/api/symonbuild/buildable",
        }
        self.assertTrue(expected.issubset(paths), f"missing routes: {expected - paths}")

        client = TestClient(api_app.app)
        health = client.get("/api/symonbuild/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["unit"], "symonbuild")
        self.assertEqual(health.json()["status"], "ok")

        # Anonymous remote request against the real canonical app must be rejected (401)
        anon_remote = client.get("/api/symonbuild/cooker-live", headers={"Host": "symoneural.com"})
        self.assertEqual(anon_remote.status_code, 401)


if __name__ == "__main__":
    unittest.main()

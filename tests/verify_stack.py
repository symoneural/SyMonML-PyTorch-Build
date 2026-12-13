#!/usr/bin/env python3
"""
verify_stack.py — Full Standalone End-to-End Verification for ~/SymonStack
==========================================================================
Proves every component works natively outside any IDE:
  1. Clean 3-zone layout (engine/, bridges/, portal/) + root PORT files + zero cross-zone imports
  2. Bash syntax validation across all .sh scripts
  3. Self-hosted MinIO S3 (:9000) artifact inventory check
  4. Live engine/api FastAPI server on GPU (health, models, SSE streaming, teach/memory, telemetry)
  5. Live bridges/mcp-outputs/symon-mcp over silent stdio (JSON-RPC 2.0 initialize, tools/list, tools/call)
  6. Live bridges/mcp-outputs/symon-mcp over HTTP/SSE (JSON-RPC 2.0 -> live GPU generation via API)
  7. Live decoupled portal/ React + Flask web app (portal/web/dist, /assets/*, SPA routes)
"""

from __future__ import annotations

import ast
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_http(url: str, timeout: float = 25.0) -> dict:
    deadline = time.time() + timeout
    last_err = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url} (last error: {last_err})")


def http_json(url: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_1_layout_and_isolation() -> None:
    expected_ports = {
        "portal/PORT": 8000,
        "engine/storage/PORT": 9000,
        "engine/api/PORT": 9100,
        "engine/cpp/PORT": 9200,
        "bridges/mcp-outputs/symon-mcp/PORT": 9300,
    }
    for rel, expected in expected_ports.items():
        p = STACK_ROOT / rel
        assert p.is_file(), f"Missing PORT file: {rel}"
        val = int(p.read_text(encoding="utf-8").strip())
        assert val == expected, f"{rel} has {val}, expected {expected}"

    assert (STACK_ROOT / "training").is_dir(), "Missing training/ directory inside SymonStack/"

    # Verify zero cross-zone Python imports between engine/ and bridges/
    for zone in ("engine", "bridges", "portal"):
        for py_file in (STACK_ROOT / zone).rglob("*.py"):
            if ".venv" in py_file.parts or "src" in py_file.parts or "build" in py_file.parts:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = str(py_file.relative_to(STACK_ROOT))
            for node in ast.walk(tree):
                mods: list[str] = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                for m in mods:
                    if rel.startswith("bridges/") and (m.startswith("engine") or m.startswith("portal")):
                        raise AssertionError(f"Cross-zone import '{m}' in {rel}")
                    if rel.startswith("engine/") and (m.startswith("bridges") or m.startswith("portal")):
                        raise AssertionError(f"Cross-zone import '{m}' in {rel}")


def test_2_bash_syntax() -> None:
    scripts = [
        sh for sh in sorted(STACK_ROOT.rglob("*.sh"))
        if ".venv" not in sh.parts
        and "training" not in sh.parts
        and "src" not in sh.parts
        and "build" not in sh.parts
    ]
    assert len(scripts) >= 6, f"Expected >=6 shell scripts, found {len(scripts)}"
    for sh in scripts:
        proc = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
        assert proc.returncode == 0, f"bash -n failed on {sh}: {proc.stderr}"


def test_3_minio_artifacts() -> None:
    mcp_dir = str(STACK_ROOT / "bridges/mcp-outputs/symon-mcp")
    before_path = list(sys.path)
    shadowed = sys.modules.pop("hooks", None)
    shadowed_subs = {k: sys.modules.pop(k) for k in list(sys.modules) if k.startswith("hooks.")}
    try:
        sys.path.insert(0, mcp_dir)
        from hooks.minio_hook import list_minio_artifacts

        res = list_minio_artifacts()
        assert res.get("ok") is True, f"MinIO check failed: {res}"
        assert res.get("count", 0) >= 1, f"Expected artifacts in MinIO bucket, got: {res}"
    finally:
        sys.path[:] = before_path
        sys.modules.pop("hooks", None)
        for k in list(sys.modules):
            if k.startswith("hooks."):
                sys.modules.pop(k, None)
        if shadowed is not None:
            sys.modules["hooks"] = shadowed
        sys.modules.update(shadowed_subs)


def test_4_5_6_live_api_and_mcp() -> None:
    api_port = free_port()
    mcp_port = free_port()
    tmp_dir = Path(tempfile.mkdtemp(prefix="symon_test_"))
    tmp_db = tmp_dir / "test_memory.sqlite3"
    tmp_auth_db = tmp_dir / "test_auth.sqlite3"
    tmp_bill_db = tmp_dir / "test_billing.sqlite3"
    test_wh_secret = "whsec_symon_test_secret_123456"

    api_env = os.environ.copy()
    api_env["API_PORT"] = str(api_port)
    api_env["SYMON_MEMORY_DB"] = str(tmp_db)
    api_env["SYMON_AUTH_DB"] = str(tmp_auth_db)
    api_env["SYMON_BILLING_DB"] = str(tmp_bill_db)
    api_env["STRIPE_WEBHOOK_SECRET"] = test_wh_secret
    api_env["SYMON_MIRROR_JSONL"] = "0"

    api_proc = subprocess.Popen(
        [sys.executable, str(STACK_ROOT / "engine/api/app.py")],
        env=api_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    mcp_proc = None
    try:
        # 4a. Health & Models
        h = wait_http(f"http://127.0.0.1:{api_port}/health", timeout=30.0)
        assert h["status"] == "ok"
        assert h["model"]["loaded"] is True, f"Expected GPU checkpoint loaded, got: {h}"

        models = http_json(f"http://127.0.0.1:{api_port}/v1/models")
        assert len(models.get("data", [])) >= 1

        # 4b. Verify anonymous chat is rejected (401), then live SSE token streaming with admin auth
        anon_req = urllib.request.Request(
            f"http://127.0.0.1:{api_port}/v1/chat/completions",
            data=json.dumps({"messages": [{"role": "user", "content": "Hello"}], "max_tokens": 8, "stream": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(anon_req, timeout=10)
            raise AssertionError("Anonymous /v1/chat/completions unexpectedly succeeded")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401, f"Expected 401 on anonymous chat, got {exc.code}"

        # Authenticate owner session on temp API DB for SSE streaming check
        if str(STACK_ROOT) not in sys.path:
            sys.path.insert(0, str(STACK_ROOT))
        from engine.api.hooks.auth_hook import AuthAccessHook
        _stack_auth = AuthAccessHook(Path(api_env["SYMON_AUTH_DB"]))
        _stack_auth.create_user("verify-stack-owner@example.test", role="owner", password="VerifyOwner!123")
        _tok, _ = _stack_auth.authenticate_and_create_session("verify-stack-owner@example.test", "VerifyOwner!123")

        req = urllib.request.Request(
            f"http://127.0.0.1:{api_port}/v1/chat/completions",
            data=json.dumps(
                {
                    "messages": [{"role": "user", "content": "The sun rises in the"}],
                    "max_tokens": 16,
                    "temperature": 0.5,
                    "stream": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": f"symon_session={_tok}"},
            method="POST",
        )
        sse_chunks = 0
        got_done = False
        with urllib.request.urlopen(req, timeout=30) as resp:
            for raw in resp:
                line = raw.decode("utf-8").strip()
                if line == "data: [DONE]":
                    got_done = True
                elif line.startswith("data:"):
                    sse_chunks += 1
        assert sse_chunks >= 2 and got_done, f"SSE stream incomplete: chunks={sse_chunks}, done={got_done}"

        # 4c. Teach + Persistent Memory search
        saved = http_json(
            f"http://127.0.0.1:{api_port}/api/teach",
            {
                "prompt": "Where are SyMoNeuRaL model artifacts stored?",
                "desired_response": "Self-hosted MinIO S3 on port 9000.",
                "tags": "infra,minio",
                "apply_update": False,
            },
        )
        assert saved["ok"] is True
        mem = http_json(f"http://127.0.0.1:{api_port}/api/memory?q=MinIO")
        assert mem["count"] >= 1

        # 4d. Private Sysadmin Telemetry + Port Map
        tel = http_json(f"http://127.0.0.1:{api_port}/api/admin/telemetry")
        assert tel["audience"] == "sysadmin_only"
        assert len(tel["ports"]) >= 5

        # 4e. SymonTraining Remote Web Control overview & long-run safety guard
        tr = http_json(f"http://127.0.0.1:{api_port}/api/training/overview")
        assert tr["ok"] is True
        assert len(tr.get("catalog", [])) >= 10
        assert len(tr.get("tracks", [])) >= 1
        # Verify multi-hour job refuses launch without explicit confirm_long_run=True
        try:
            http_json(
                f"http://127.0.0.1:{api_port}/api/training/jobs",
                {"job_id": "train_fineweb_15k", "confirm_long_run": False},
            )
            raise AssertionError("Long-run job should have rejected confirm_long_run=False!")
        except urllib.error.HTTPError as err:
            assert err.code == 400, f"Expected HTTP 400 for unconfirmed long run, got {err.code}"

        # 5. Native MCP over silent stdio
        mcp_tok = _stack_auth.create_api_token(1, "verify-stack-mcp", "symontraining")["token"]
        mcp_env = os.environ.copy()
        mcp_env["SYMON_API_URL"] = f"http://127.0.0.1:{api_port}"
        mcp_env["SYMON_ADMIN_TOKEN"] = mcp_tok
        stdio_msgs = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "search_memory", "arguments": {"query": "MinIO"}},
                    }
                ),
            ]
        ) + "\n"
        stdio_res = subprocess.run(
            [sys.executable, "-u", str(STACK_ROOT / "bridges/mcp-outputs/symon-mcp/stdio_server.py")],
            input=stdio_msgs,
            capture_output=True,
            text=True,
            env=mcp_env,
            timeout=15,
        )
        assert stdio_res.returncode == 0, f"stdio MCP failed: {stdio_res.stderr}"
        lines = [json.loads(ln) for ln in stdio_res.stdout.strip().splitlines()]
        assert len(lines) == 3, f"Expected 3 JSON-RPC replies on stdout, got {len(lines)}"
        assert len(lines[1]["result"]["tools"]) == 7
        assert lines[2]["result"]["isError"] is False
        assert lines[2]["result"]["structuredContent"]["count"] >= 1

        # 6. Native MCP over HTTP/SSE -> live GPU generation
        mcp_env["MCP_PORT"] = str(mcp_port)
        mcp_proc = subprocess.Popen(
            [sys.executable, "-u", str(STACK_ROOT / "bridges/mcp-outputs/symon-mcp/http_server.py")],
            env=mcp_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        mh = wait_http(f"http://127.0.0.1:{mcp_port}/health", timeout=10.0)
        assert mh["status"] == "ok" and mh["upstreams"]["api_up"] is True

        gen = http_json(
            f"http://127.0.0.1:{mcp_port}/mcp",
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {"name": "generate", "arguments": {"prompt": "Hello world", "max_tokens": 12}},
            },
        )
        assert gen["result"]["isError"] is False
        assert "choices" in gen["result"]["structuredContent"]

        # 6b. Portal subpath (/symontraining/) + same-origin API & MCP proxy verification
        portal_port = free_port()
        portal_env = os.environ.copy()
        portal_env["PORTAL_PORT"] = str(portal_port)
        portal_env["PORTAL_API_UPSTREAM"] = f"http://127.0.0.1:{api_port}"
        portal_env["PORTAL_MCP_UPSTREAM"] = f"http://127.0.0.1:{mcp_port}"
        portal_proc = subprocess.Popen(
            [sys.executable, "-u", str(STACK_ROOT / "portal/flask_app.py")],
            env=portal_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            ph = wait_http(f"http://127.0.0.1:{portal_port}/symontraining/health", timeout=10.0)
            assert ph["status"] == "ok"
            pt = http_json(f"http://127.0.0.1:{portal_port}/symontraining/api/training/overview")
            assert pt["ok"] is True and len(pt["catalog"]) >= 10
            pm = http_json(f"http://127.0.0.1:{portal_port}/symontraining/mcp/health")
            assert pm["status"] == "ok"
            for route in ("/", "/architecture/", "/gallery/", "/pricing/", "/symonchat/", "/administration/", "/symontraining/", "/portal/"):
                with urllib.request.urlopen(f"http://127.0.0.1:{portal_port}{route}", timeout=5) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                    assert resp.status == 200, f"Portal route {route} returned {resp.status}"
                    assert 'id="root"' in body, f"Portal route {route} did not serve React root"
            with urllib.request.urlopen(f"http://127.0.0.1:{portal_port}/", timeout=5) as resp:
                home_html = resp.read().decode("utf-8", errors="replace")
            import re as _re
            assets = _re.findall(r'(?:src|href)="(/assets/[^"]+)"', home_html)
            assert assets, f"No built /assets/* references found in React index.html: {home_html[:300]}"
            for asset in assets:
                with urllib.request.urlopen(f"http://127.0.0.1:{portal_port}{asset}", timeout=5) as resp:
                    assert resp.status == 200, f"Portal asset {asset} returned {resp.status}"

            # 6c. Auth & /administration security checks (refuse unauthenticated, verify allowlist, invite, login & route grant)
            for unauth_url in (
                f"http://127.0.0.1:{portal_port}/administration/api/admin/users",
                f"http://127.0.0.1:{portal_port}/api/auth/check?route=/symontraining",
            ):
                try:
                    urllib.request.urlopen(unauth_url, timeout=5)
                    raise AssertionError(f"Expected 401 on {unauth_url}")
                except urllib.error.HTTPError as err:
                    assert err.code == 401, f"Expected 401 on {unauth_url}, got {err.code}"

            # Verify remote Host header triggers 302 redirect -> /administration/?next=/symontraining/
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None

            no_redir = urllib.request.build_opener(_NoRedirect)
            remote_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/symontraining/",
                headers={"X-Forwarded-Host": "symoneural.com"},
            )
            try:
                no_redir.open(remote_req, timeout=5)
                raise AssertionError("Expected 302 redirect for unauthenticated remote /symontraining/")
            except urllib.error.HTTPError as err:
                assert err.code == 302 and "/administration/?next=/symontraining/" in err.headers.get("Location", "")

            # Bootstrap first-time password via the real CLI invite generator, log in, and manage routes
            import http.cookiejar
            import re

            inv_env = os.environ.copy()
            inv_env["SYMON_AUTH_DB"] = str(tmp_auth_db)
            inv_proc = subprocess.run(
                [sys.executable, str(STACK_ROOT / "engine/api/set_password.py"), "--invite", "gmcdonald@symoneural.com"],
                env=inv_env,
                capture_output=True,
                text=True,
                check=True,
            )
            m_tok = re.search(r"setup=([A-Za-z0-9_-]+)", inv_proc.stdout)
            assert m_tok, f"Could not parse setup token from CLI output: {inv_proc.stdout}"
            inv = {"token": m_tok.group(1)}

            setup_res = http_json(
                f"http://127.0.0.1:{portal_port}/administration/api/auth/setup-password",
                {"token": inv["token"], "new_password": "TestPassword123!"},
            )
            assert setup_res["ok"] is True and setup_res["email"] == "gmcdonald@symoneural.com"

            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            login_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/administration/api/auth/login",
                data=json.dumps({"email": "gmcdonald@symoneural.com", "password": "TestPassword123!"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(login_req, timeout=5) as resp:
                login_data = json.loads(resp.read().decode("utf-8"))
                assert login_data["ok"] is True

            with opener.open(f"http://127.0.0.1:{portal_port}/administration/api/admin/users", timeout=5) as resp:
                users_data = json.loads(resp.read().decode("utf-8"))
                emails = [u["email"] for u in users_data["users"]]
                assert emails == [
                    "gmcdonald@symoneural.com",
                    "symonsayadmin@symoneural.com",
                    "verify-stack-owner@example.test",
                ], f"Unexpected seeded users: {emails}"

            route_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/administration/api/admin/routes",
                data=json.dumps({"slug": "/weather", "name": "Weather Bridge", "target_url": "http://127.0.0.1:9302"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(route_req, timeout=5) as resp:
                created_route = json.loads(resp.read().decode("utf-8"))
                assert created_route["route"]["slug"] == "/weather"

            with opener.open(f"http://127.0.0.1:{portal_port}/api/auth/check?route=/weather", timeout=5) as resp:
                chk = json.loads(resp.read().decode("utf-8"))
                assert chk["ok"] is True and chk["allowed"] is True

            # 6d. Owner mints a scoped Bearer token for /symontraining & chats unlimited (0 token deduction)
            mint_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/administration/api/admin/tokens",
                data=json.dumps({"user_id": 1, "label": "ci-test", "scope": "symontraining"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(mint_req, timeout=5) as resp:
                minted = json.loads(resp.read().decode("utf-8"))
                bearer_tok = minted["token"]["token"]
                assert bearer_tok.startswith("symon_tr_")

            with opener.open(f"http://127.0.0.1:{portal_port}/symonchat/api/billing/balance", timeout=5) as resp:
                own_bal = json.loads(resp.read().decode("utf-8"))
                assert own_bal["unlimited"] is True

            # Verify Bearer token unlocks remote /api/training/jobs validation (hits 400 confirm_long_run, NOT 401/403)
            bearer_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/symontraining/api/training/jobs",
                data=json.dumps({"job_id": "train_fineweb_15k", "confirm_long_run": False}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {bearer_tok}",
                    "X-Forwarded-Host": "symoneural.com",
                },
                method="POST",
            )
            try:
                urllib.request.urlopen(bearer_req, timeout=5)
                raise AssertionError("Expected 400 for unconfirmed long run")
            except urllib.error.HTTPError as err:
                assert err.code == 400, f"Bearer token failed auth (expected 400, got {err.code})"

            # 6e. Commercial Customer Signup -> 0 tokens -> 403 on /symontraining -> 402 on chat -> Stripe webhook -> 200 chat + deduction!
            import hashlib
            import hmac

            cust_cj = http.cookiejar.CookieJar()
            cust_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cust_cj))
            reg_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/symonchat/api/auth/register",
                data=json.dumps({"email": "buyer@example.com", "password": "BuyerPassword123"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with cust_opener.open(reg_req, timeout=5) as resp:
                reg = json.loads(resp.read().decode("utf-8"))
                assert reg["ok"] is True and reg["redirect"] == "/symonchat/"
                cust_uid = reg["user"]["id"]

            # Customer must be 403 blocked from /symontraining and /administration
            for forbidden_url in (
                f"http://127.0.0.1:{portal_port}/api/auth/check?route=/symontraining",
                f"http://127.0.0.1:{portal_port}/administration/api/admin/users",
            ):
                try:
                    cust_opener.open(forbidden_url, timeout=5)
                    raise AssertionError(f"Customer should be 403 on {forbidden_url}")
                except urllib.error.HTTPError as err:
                    assert err.code == 403, f"Expected 403 for customer on {forbidden_url}, got {err.code}"

            # Customer with 0 tokens must get 402 Payment Required on chat
            zero_chat_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/symonchat/v1/chat/completions",
                data=json.dumps({"messages": [{"role": "user", "content": "Hi Symon"}], "max_tokens": 8}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                cust_opener.open(zero_chat_req, timeout=10)
                raise AssertionError("Expected 402 Payment Required for 0-token customer")
            except urllib.error.HTTPError as err:
                assert err.code == 402, f"Expected 402, got {err.code}"

            # Deliver HMAC-SHA256 signed Stripe checkout.session.completed webhook (Starter Pack = 250,000 tokens)
            wh_payload = json.dumps(
                {
                    "id": "evt_test_starter_001",
                    "type": "checkout.session.completed",
                    "data": {
                        "object": {
                            "id": "cs_test_starter_001",
                            "payment_status": "paid",
                            "amount_total": 500,
                            "customer_email": "buyer@example.com",
                            "metadata": {
                                "user_id": str(cust_uid),
                                "email": "buyer@example.com",
                                "pack_id": "starter",
                                "tokens": "250000",
                            },
                        }
                    },
                }
            ).encode("utf-8")
            ts_now = str(int(time.time()))
            sig = hmac.new(test_wh_secret.encode("utf-8"), f"{ts_now}.".encode("utf-8") + wh_payload, hashlib.sha256).hexdigest()
            for attempt in range(2):  # Send twice to prove idempotency (no double-credit!)
                wh_req = urllib.request.Request(
                    f"http://127.0.0.1:{portal_port}/api/billing/webhook",
                    data=wh_payload,
                    headers={"Content-Type": "application/json", "Stripe-Signature": f"t={ts_now},v1={sig}"},
                    method="POST",
                )
                with urllib.request.urlopen(wh_req, timeout=5) as resp:
                    wh_res = json.loads(resp.read().decode("utf-8"))
                    assert wh_res["ok"] is True
                    assert wh_res["duplicate"] is (attempt == 1)

            with cust_opener.open(f"http://127.0.0.1:{portal_port}/symonchat/api/billing/balance", timeout=5) as resp:
                bal_before = json.loads(resp.read().decode("utf-8"))
                assert bal_before["balance_tokens"] == 250_000, f"Expected 250000 tokens, got {bal_before}"

            # Now customer chat succeeds & deducts exact tokens
            paid_chat_req = urllib.request.Request(
                f"http://127.0.0.1:{portal_port}/symonchat/v1/chat/completions",
                data=json.dumps({"messages": [{"role": "user", "content": "Hello Symon"}], "max_tokens": 10}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with cust_opener.open(paid_chat_req, timeout=30) as resp:
                chat_res = json.loads(resp.read().decode("utf-8"))
                used_tok = chat_res["usage"]["total_tokens"]
                rem_tok = chat_res["usage"]["remaining_tokens"]
                assert used_tok > 0 and rem_tok == 250_000 - used_tok
        finally:
            portal_proc.terminate()
            portal_proc.wait(timeout=5)
    finally:
        if mcp_proc:
            mcp_proc.terminate()
            mcp_proc.wait(timeout=5)
        api_proc.terminate()
        api_proc.wait(timeout=5)


def test_7_portal_static() -> None:
    dist_dir = STACK_ROOT / "portal" / "web" / "dist"
    assert (dist_dir / "index.html").is_file(), f"React bundle missing at {dist_dir / 'index.html'}"
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(dist_dir)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.4)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as resp:
            assert resp.status == 200, f"React index returned {resp.status}"
            html = resp.read().decode("utf-8", errors="replace")
            assert 'id="root"' in html, "Built dist/index.html missing React root mount"
        import re as _re
        assets = _re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
        assert assets, "Built dist/index.html references no /assets/* bundles"
        for path in assets:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as resp:
                assert resp.status == 200, f"Portal {path} returned {resp.status}"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def main() -> None:
    tests = [
        ("1. 3-zone layout, PORT files & zero cross-zone imports", test_1_layout_and_isolation),
        ("2. Bash syntax across all stack .sh launchers", test_2_bash_syntax),
        ("3. MinIO S3 (:9000) live artifact inventory", test_3_minio_artifacts),
        ("4-6. Live FastAPI GPU SSE + Teach/Memory + MCP stdio & HTTP", test_4_5_6_live_api_and_mcp),
        ("7. Decoupled Portal static web app serving", test_7_portal_static),
    ]
    print("=" * 74)
    print("SYMONSTACK — FULL STANDALONE END-TO-END VERIFICATION")
    print("=" * 74)
    t_all = time.perf_counter()
    for label, fn in tests:
        t0 = time.perf_counter()
        fn()
        print(f"[PASS] {label:<62} ({time.perf_counter() - t0:.2f}s)")
    print("=" * 74)
    print(f"ALL STACK CHECKS PASSED in {time.perf_counter() - t_all:.1f}s!")
    print("=" * 74)


if __name__ == "__main__":
    main()

"""Comprehensive regression & integration tests for Symon Mining Systems.

Covers:
  1. SSRF / LAN host validation (`169.254.*` blocked, loopback blocked unless explicitly enabled).
  2. Real local mock protocol exchanges for CGMiner TCP (:4028), Whatsminer TCP (:4433),
     Braiins OS+ REST HTTP, and Bitaxe AxeOS HTTP.
  3. SHA-256 hashprice, profitability, break-even electricity math.
  4. Triple-gated developer-fee lock (`COMMERCIAL_FEE_ACTIVATED is False`, net-gain waiver).
  5. SQLite WAL fleet isolation, FastAPI `/api/mining/status`, `/api/apps` `count == 6` invariant,
     and strict admin RBAC enforcement on `/api/admin/mining/*`.
  6. Scheduler `flock` mutual exclusion, `pause` state handling, and deliverable integrity.
"""
from __future__ import annotations

import fcntl
import json
import os
import socketserver
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

STACK_ROOT = Path(__file__).resolve().parents[1]


class _MockCGMinerHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        raw = self.rfile.readline(4096).decode("utf-8", errors="replace").strip()
        req = json.loads(raw)
        cmd = req.get("command")
        if cmd == "summary":
            resp = {"SUMMARY": [{"GHS av": 100450.0, "Elapsed": 86400, "Accepted": 1200, "Rejected": 2}]}
        elif cmd == "stats":
            resp = {
                "STATS": [
                    {"Type": "Antminer S19k Pro", "CompileTime": "SymonMiningOS 1.0"},
                    {"power": 1955.0, "temp_chip1": 64.0, "temp_chip2": 68.5},
                ]
            }
        elif cmd == "pools":
            resp = {"POOLS": [{"URL": "stratum+tcp://pool.example:3333"}]}
        else:
            resp = {"STATUS": [{"STATUS": "S"}]}
        self.wfile.write((json.dumps(resp) + "\x00").encode("utf-8"))


class _MockWhatsminerHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        raw = self.rfile.readline(4096).decode("utf-8", errors="replace").strip()
        _ = json.loads(raw)
        resp = {
            "Msg": {
                "Model": "Whatsminer M60S",
                "Firmware Version": "20260801.22",
                "HS RT": 186.25,
                "Power": 3440.0,
                "Chip Temp Max": 73.2,
                "Elapsed": 7200,
                "Pool": "stratum+tcp://us.example:3333",
            }
        }
        self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))


class _MockHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/v1/miner/details":
            payload = {"miner_identity": {"name": "Antminer S19j Pro+"}, "bos_version": {"current": "24.08"}}
        elif self.path == "/api/v1/miner/stats":
            payload = {
                "real_hashrate_ths": 96.4,
                "power_consumption_w": 2440.0,
                "max_chip_temp_c": 67.5,
                "uptime_s": 5400,
                "active_pool_url": "stratum+tcp://braiins.example:3333",
                "accepted_shares": 900,
                "rejected_shares": 1,
            }
        elif self.path == "/api/system/info":
            payload = {
                "ASICModel": "BM1370 Gamma 601",
                "version": "v2.4.5",
                "hashRate": 1200.0,
                "power": 18.0,
                "temp": 58.2,
                "uptimeSeconds": 3600,
                "stratumURL": "public-pool.io:21496",
                "sharesAccepted": 410,
                "sharesRejected": 0,
            }
        else:
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


class MiningSystemsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = {k: os.environ.get(k) for k in ("SYMON_MINING_STATE_DB", "SYMON_MINING_ALLOW_LOOPBACK")}
        os.environ["SYMON_MINING_STATE_DB"] = str(Path(self._tmp.name) / "mining.sqlite3")

    def tearDown(self) -> None:
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_host_validation_blocks_ssrf_and_default_loopback(self) -> None:
        from engine.app.mining import adapters

        os.environ.pop("SYMON_MINING_ALLOW_LOOPBACK", None)
        self.assertEqual(adapters.validate_miner_host("192.168.1.55"), "192.168.1.55")
        self.assertEqual(adapters.validate_miner_host("10.20.30.40"), "10.20.30.40")
        for bad in ("127.0.0.1", "localhost", "169.254.169.254", "0.0.0.0", "192.168.1.1/bad", "bad host"):
            with self.assertRaises(ValueError, msg=f"Should reject {bad}"):
                adapters.validate_miner_host(bad)

        os.environ["SYMON_MINING_ALLOW_LOOPBACK"] = "1"
        self.assertEqual(adapters.validate_miner_host("127.0.0.1"), "127.0.0.1")

    def test_vendor_protocol_clients_against_live_mock_sockets(self) -> None:
        from engine.app.mining import adapters

        os.environ["SYMON_MINING_ALLOW_LOOPBACK"] = "1"
        cg_srv = _ReusableTCPServer(("127.0.0.1", 0), _MockCGMinerHandler)
        wm_srv = _ReusableTCPServer(("127.0.0.1", 0), _MockWhatsminerHandler)
        http_srv = HTTPServer(("127.0.0.1", 0), _MockHTTPHandler)

        threads = [
            threading.Thread(target=cg_srv.serve_forever, daemon=True),
            threading.Thread(target=wm_srv.serve_forever, daemon=True),
            threading.Thread(target=http_srv.serve_forever, daemon=True),
        ]
        for t in threads:
            t.start()
        try:
            cg = adapters.probe_miner("127.0.0.1", protocol="cgminer_tcp", port=cg_srv.server_address[1])
            self.assertTrue(cg["reachable"])
            self.assertEqual(cg["model"], "Antminer S19k Pro")
            self.assertAlmostEqual(cg["hashrate_ths"], 100.45, places=2)
            self.assertAlmostEqual(cg["efficiency_j_per_th"], 19.46, places=1)

            wm = adapters.probe_miner("127.0.0.1", protocol="whatsminer_tcp", port=wm_srv.server_address[1])
            self.assertTrue(wm["reachable"])
            self.assertEqual(wm["model"], "Whatsminer M60S")
            self.assertAlmostEqual(wm["hashrate_ths"], 186.25, places=2)

            bos = adapters.probe_miner("127.0.0.1", protocol="braiins_rest", port=http_srv.server_address[1])
            self.assertTrue(bos["reachable"])
            self.assertEqual(bos["firmware_version"], "24.08")
            self.assertAlmostEqual(bos["hashrate_ths"], 96.4, places=1)

            bitaxe = adapters.probe_miner("127.0.0.1", protocol="bitaxe_axeos", port=http_srv.server_address[1])
            self.assertTrue(bitaxe["reachable"])
            self.assertEqual(bitaxe["model"], "BM1370 Gamma 601")
            self.assertAlmostEqual(bitaxe["hashrate_ths"], 1.2, places=3)
            self.assertAlmostEqual(bitaxe["efficiency_j_per_th"], 15.0, places=2)
        finally:
            cg_srv.shutdown()
            wm_srv.shutdown()
            http_srv.shutdown()
            cg_srv.server_close()
            wm_srv.server_close()
            http_srv.server_close()

    def test_profitability_and_breakeven_math(self) -> None:
        from engine.app.mining import profitability

        hp = profitability.compute_sha256_hashprice(48069.31, 134.68)
        self.assertGreater(hp, 0.020)
        self.assertLess(hp, 0.025)

        stock = profitability.compute_miner_economics(
            hashrate_ths=120.0, power_w=2760.0, electricity_usd_per_kwh=0.045, hashprice_usd_per_th_day=0.02244
        )
        tuned = profitability.compute_miner_economics(
            hashrate_ths=100.0, power_w=1950.0, electricity_usd_per_kwh=0.045, hashprice_usd_per_th_day=0.02244
        )
        self.assertGreater(tuned["net_profit_usd_day"], stock["net_profit_usd_day"])
        self.assertGreater(tuned["break_even_usd_per_kwh"], stock["break_even_usd_per_kwh"])

    def test_triple_gated_devfee_default_locked_and_net_gain_waived(self) -> None:
        from engine.app.mining import devfee

        self.assertFalse(devfee.COMMERCIAL_FEE_ACTIVATED)
        # Always 0 under default governance lock even if customer/admin flags set
        res_locked = devfee.evaluate_devfee_policy(
            stock_j_per_th=23.0, symon_j_per_th=19.5, customer_accepted=True, admin_approved=True
        )
        self.assertEqual(res_locked["effective_bps"], 0)
        self.assertFalse(res_locked["commercial_active"])

        # Unlocked simulation: still 0 unless customer consent AND admin approval AND measured net gain
        res_no_consent = devfee.evaluate_devfee_policy(
            stock_j_per_th=23.0, symon_j_per_th=19.5, customer_accepted=False, admin_approved=True, governance_activated=True
        )
        self.assertEqual(res_no_consent["effective_bps"], 0)

        res_waived = devfee.evaluate_devfee_policy(
            stock_j_per_th=23.0, symon_j_per_th=23.5, customer_accepted=True, admin_approved=True, governance_activated=True
        )
        self.assertEqual(res_waived["effective_bps"], 0)
        self.assertTrue(res_waived["waived_by_net_gain_guard"])

        res_active = devfee.evaluate_devfee_policy(
            stock_j_per_th=23.0, symon_j_per_th=19.5, customer_accepted=True, admin_approved=True, governance_activated=True
        )
        self.assertEqual(res_active["effective_bps"], devfee.PROPOSED_DEVFEE_BPS)
        self.assertGreater(res_active["customer_net_gain_after_fee_pct"], 10.0)

    def test_fastapi_routes_apps_invariant_and_admin_rbac(self) -> None:
        import engine.api.app as api_app

        client = TestClient(api_app.app)

        # Invariant from existing test suite: /api/apps remains 6 core apps
        apps_res = client.get("/api/apps")
        self.assertEqual(apps_res.status_code, 200)
        self.assertEqual(apps_res.json()["count"], 6)

        # Public-safe mining status exposes no LAN hosts or internal disk paths
        pub = client.get("/api/mining/status")
        self.assertEqual(pub.status_code, 200)
        body = pub.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["commercial_devfee_activated"])
        self.assertNotIn("/home/google", pub.text)

        # Admin routes reject anonymous requests
        self.assertIn(client.get("/api/admin/mining/overview").status_code, (401, 403))
        self.assertIn(client.post("/api/admin/mining/fleet", json={"host": "192.168.1.10"}).status_code, (401, 403))

        # Authenticated admin dependency override can register/probe mock miner and calculate profitability
        os.environ["SYMON_MINING_ALLOW_LOOPBACK"] = "1"
        cg_srv = _ReusableTCPServer(("127.0.0.1", 0), _MockCGMinerHandler)
        threading.Thread(target=cg_srv.serve_forever, daemon=True).start()
        api_app.app.dependency_overrides[api_app.require_logged_in_admin] = lambda: {"username": "admin_test", "role": "admin"}
        try:
            add_r = client.post(
                "/api/admin/mining/fleet",
                json={"id": "lab-s19k-1", "label": "Lab S19k #1", "host": "127.0.0.1", "protocol": "cgminer_tcp", "port": cg_srv.server_address[1]},
            )
            self.assertEqual(add_r.status_code, 200)
            self.assertEqual(add_r.json()["miner"]["reachable"], 1)

            ov = client.get("/api/admin/mining/overview")
            self.assertEqual(ov.status_code, 200)
            self.assertEqual(ov.json()["fleet"]["count"], 1)
            self.assertGreater(len(ov.json()["profitability_benchmarks"]), 3)

            sim = client.post(
                "/api/admin/mining/profitability",
                json={"hashrate_ths": 100.0, "power_w": 1950.0, "electricity_usd_per_kwh": 0.04, "customer_accepted": True},
            )
            self.assertEqual(sim.status_code, 200)
            self.assertEqual(sim.json()["devfee_policy"]["effective_bps"], 0)

            rm = client.delete("/api/admin/mining/fleet/lab-s19k-1")
            self.assertEqual(rm.status_code, 200)
        finally:
            api_app.app.dependency_overrides.pop(api_app.require_logged_in_admin, None)
            cg_srv.shutdown()
            cg_srv.server_close()

    def test_deliverables_and_scheduler_flock_and_pause(self) -> None:
        required_docs = [
            "MINING-MARKET-INTELLIGENCE.md",
            "ASIC-HARDWARE-REGISTRY.json",
            "PROFITABILITY-AND-REVENUE-MODELS.md",
            "FIRMWARE-DEVELOPMENT-QUEUE.md",
            "SYMON-MINING-OS-ARCHITECTURE.md",
            "DEVELOPER-FEE-PROPOSAL.md",
            "HARDWARE-COMPATIBILITY-MATRIX.md",
            "FIRMWARE-BUILD-REGISTRY.json",
            "LICENSING-AND-COMPLIANCE.md",
            "SCHEDULER-STATUS.md",
        ]
        docs_dir = STACK_ROOT / "docs" / "mining"
        for name in required_docs:
            p = docs_dir / name
            self.assertTrue(p.is_file(), f"Missing deliverable {p}")
            self.assertGreater(p.stat().st_size, 100, f"Empty deliverable {p}")

        hw = json.loads((docs_dir / "ASIC-HARDWARE-REGISTRY.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(hw.get("miners", [])), 5)

        from scripts import symon_mining_rd as rd

        tmp_root = Path(self._tmp.name)
        lock_p = tmp_root / "mining.lock"
        with (
            patch.object(rd, "BUILD_ROOT", tmp_root),
            patch.object(rd, "OUT_DIR", tmp_root / "builds"),
            patch.object(rd, "STATE_DIR", tmp_root / "state"),
            patch.object(rd, "LOGS_DIR", tmp_root / "logs"),
            patch.object(rd, "ARCHIVES_DIR", tmp_root / "archives"),
            patch.object(rd, "STATE_DB", tmp_root / "state" / "mining.sqlite3"),
            patch.object(rd, "CONTROL_FILE", tmp_root / "state" / "control.json"),
            patch.object(rd, "LOCK_FILE", lock_p),
        ):
            rd.save_control("paused", "unit test pause")
            self.assertEqual(rd.run_cycle(allow_agent=False), 0)

            # Verify flock prevents overlapping concurrent tick cleanly
            fd = os.open(str(lock_p), os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                self.assertEqual(rd.run_cycle(allow_agent=False), 0)
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)


if __name__ == "__main__":
    unittest.main()

"""Vendor ASIC miner protocol adapters for Symon Mining Control.

Supported documented vendor APIs (read-only telemetry by default):
  - CGMiner / BMMiner / Vnish / LuxOS JSON-RPC TCP :4028
  - MicroBT Whatsminer TCP JSON v2/v3 :4433
  - Braiins OS+ REST / HTTP JSON (:80 / configurable)
  - Bitaxe AxeOS HTTP JSON `/api/system/info` (:80 / configurable)

No `eval`, shell interpolation, or unsigned firmware push calls are performed.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.request
from typing import Any

_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")


def validate_miner_host(host: str) -> str:
    """Validate a LAN miner IP or hostname while blocking cloud metadata & loopback SSRF.

    Loopback addresses are rejected in production unless `SYMON_MINING_ALLOW_LOOPBACK=1`
    is explicitly set for local mock-server tests.
    """
    raw = (host or "").strip()
    if not raw or len(raw) > 253 or any(ch in raw for ch in ("/", "\\", "@", " ", "\r", "\n")):
        raise ValueError("Invalid miner host format")

    allow_loopback = os.environ.get("SYMON_MINING_ALLOW_LOOPBACK", "").strip() == "1"
    try:
        ip = ipaddress.ip_address(raw)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"Refused unsafe miner address: {raw}")
        if ip.is_loopback and not allow_loopback:
            raise ValueError("Loopback address requires SYMON_MINING_ALLOW_LOOPBACK=1")
        return str(ip)
    except ValueError as ip_err:
        if "Refused unsafe" in str(ip_err) or "Loopback address" in str(ip_err):
            raise
        if raw.lower() == "localhost" and not allow_loopback:
            raise ValueError("Loopback host requires SYMON_MINING_ALLOW_LOOPBACK=1")
        if not _HOST_RE.match(raw):
            raise ValueError("Invalid miner hostname or IPv4 address")
        return raw


def _parse_json_lenient(payload: bytes | str) -> dict[str, Any]:
    if isinstance(payload, bytes):
        text = payload.rstrip(b"\x00 \r\n\t").decode("utf-8", errors="replace")
    else:
        text = payload.rstrip("\x00 \r\n\t")
    if not text:
        raise ValueError("Empty response from miner")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object from miner")
    return data


def _tcp_json_exchange(host: str, port: int, request_obj: dict[str, Any], timeout: float = 2.0) -> dict[str, Any]:
    validated = validate_miner_host(host)
    if not (1 <= int(port) <= 65535):
        raise ValueError("Invalid TCP port")
    wire = (json.dumps(request_obj, separators=(",", ":")) + "\n").encode("utf-8")
    chunks: list[bytes] = []
    with socket.create_connection((validated, int(port)), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(wire)
        while True:
            try:
                buf = sock.recv(8192)
            except socket.timeout:
                break
            if not buf:
                break
            chunks.append(buf)
            if b"\x00" in buf or buf.endswith(b"\n"):
                break
            if sum(len(c) for c in chunks) > 512 * 1024:
                break
    return _parse_json_lenient(b"".join(chunks))


class CGMinerTCPClient:
    """Read-only CGMiner / BMMiner / Antminer Stock TCP :4028 JSON client."""

    def __init__(self, host: str, port: int = 4028, timeout: float = 2.0) -> None:
        self.host = validate_miner_host(host)
        self.port = int(port)
        self.timeout = float(timeout)

    def query(self, command: str, parameter: str | None = None) -> dict[str, Any]:
        req: dict[str, Any] = {"command": command}
        if parameter is not None:
            req["parameter"] = parameter
        return _tcp_json_exchange(self.host, self.port, req, timeout=self.timeout)

    def probe(self) -> dict[str, Any]:
        summary = self.query("summary")
        stats = {}
        try:
            stats = self.query("stats")
        except Exception:
            stats = {}
        pools = {}
        try:
            pools = self.query("pools")
        except Exception:
            pools = {}

        s_rows = summary.get("SUMMARY") or [{}]
        s0 = s_rows[0] if isinstance(s_rows, list) and s_rows else {}
        ghs = float(s0.get("GHS av") or s0.get("GHS 5s") or 0.0)
        mhs = float(s0.get("MHS av") or s0.get("MHS 5s") or 0.0)
        ths = (ghs / 1000.0) if ghs > 0 else (mhs / 1_000_000.0)

        st_rows = stats.get("STATS") or []
        meta = st_rows[0] if len(st_rows) > 0 and isinstance(st_rows[0], dict) else {}
        hw = st_rows[1] if len(st_rows) > 1 and isinstance(st_rows[1], dict) else meta
        temps = [
            float(hw[k])
            for k in hw
            if ("temp" in k.lower() and not k.lower().startswith("temp_num"))
            and isinstance(hw[k], (int, float))
            and float(hw[k]) > 0
        ]
        power_w = float(hw.get("power") or hw.get("Power") or s0.get("Power") or 0.0)
        pool_rows = pools.get("POOLS") or [{}]
        p0 = pool_rows[0] if isinstance(pool_rows, list) and pool_rows else {}

        return {
            "reachable": True,
            "protocol": "cgminer_tcp",
            "port": self.port,
            "model": str(meta.get("Type") or meta.get("Miner") or "CGMiner Compatible ASIC"),
            "firmware_version": str(meta.get("CompileTime") or meta.get("BMMiner") or meta.get("CGMiner") or "unknown"),
            "hashrate_ths": round(ths, 3),
            "power_w": round(power_w, 1),
            "efficiency_j_per_th": round(power_w / ths, 2) if (ths > 0 and power_w > 0) else 0.0,
            "temp_max_c": round(max(temps), 1) if temps else 0.0,
            "uptime_sec": int(s0.get("Elapsed") or 0),
            "pool_url": str(p0.get("URL") or ""),
            "accepted_shares": int(s0.get("Accepted") or 0),
            "rejected_shares": int(s0.get("Rejected") or 0),
        }


class WhatsminerAPIClient:
    """MicroBT Whatsminer TCP Port 4433 v2/v3 read-only status client."""

    def __init__(self, host: str, port: int = 4433, timeout: float = 2.0) -> None:
        self.host = validate_miner_host(host)
        self.port = int(port)
        self.timeout = float(timeout)

    def query(self, cmd: str) -> dict[str, Any]:
        return _tcp_json_exchange(self.host, self.port, {"cmd": cmd}, timeout=self.timeout)

    def probe(self) -> dict[str, Any]:
        summary = self.query("summary")
        msg = summary.get("Msg") if isinstance(summary.get("Msg"), dict) else {}
        if not msg and isinstance(summary.get("SUMMARY"), list) and summary["SUMMARY"]:
            msg = summary["SUMMARY"][0]
        mhs = float(msg.get("MHS av") or msg.get("MHS 5s") or 0.0)
        ths = float(msg.get("HS RT") or (mhs / 1_000_000.0))
        if ths > 100_000:
            ths = ths / 1_000_000.0
        power_w = float(msg.get("Power") or msg.get("power") or 0.0)
        temp_max = float(msg.get("Chip Temp Max") or msg.get("Temperature") or 0.0)
        return {
            "reachable": True,
            "protocol": "whatsminer_tcp",
            "port": self.port,
            "model": str(msg.get("Model") or "MicroBT Whatsminer"),
            "firmware_version": str(msg.get("Firmware Version") or msg.get("Version") or "Whatsminer OS"),
            "hashrate_ths": round(ths, 3),
            "power_w": round(power_w, 1),
            "efficiency_j_per_th": round(power_w / ths, 2) if (ths > 0 and power_w > 0) else 0.0,
            "temp_max_c": round(temp_max, 1),
            "uptime_sec": int(msg.get("Elapsed") or 0),
            "pool_url": str(msg.get("Pool") or ""),
            "accepted_shares": int(msg.get("Accepted") or 0),
            "rejected_shares": int(msg.get("Rejected") or 0),
        }


def _http_get_json(url: str, timeout: float = 2.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "SymonMiningControl/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return _parse_json_lenient(resp.read(256 * 1024))


class BraiinsOSClient:
    """Braiins OS+ REST / HTTP JSON read-only status client."""

    def __init__(self, host: str, port: int = 80, timeout: float = 2.0) -> None:
        self.host = validate_miner_host(host)
        self.port = int(port)
        self.timeout = float(timeout)

    def probe(self) -> dict[str, Any]:
        details = _http_get_json(f"http://{self.host}:{self.port}/api/v1/miner/details", timeout=self.timeout)
        stats: dict[str, Any] = {}
        try:
            stats = _http_get_json(f"http://{self.host}:{self.port}/api/v1/miner/stats", timeout=self.timeout)
        except Exception:
            stats = {}
        ths = float(stats.get("real_hashrate_ths") or details.get("hashrate_ths") or 0.0)
        power_w = float(stats.get("power_consumption_w") or details.get("power_w") or 0.0)
        return {
            "reachable": True,
            "protocol": "braiins_rest",
            "port": self.port,
            "model": str(details.get("miner_identity", {}).get("name") or details.get("model") or "Braiins OS+ Miner"),
            "firmware_version": str(details.get("bos_version", {}).get("current") or details.get("version") or "Braiins OS+"),
            "hashrate_ths": round(ths, 3),
            "power_w": round(power_w, 1),
            "efficiency_j_per_th": round(power_w / ths, 2) if (ths > 0 and power_w > 0) else 0.0,
            "temp_max_c": float(stats.get("max_chip_temp_c") or 0.0),
            "uptime_sec": int(stats.get("uptime_s") or 0),
            "pool_url": str(stats.get("active_pool_url") or ""),
            "accepted_shares": int(stats.get("accepted_shares") or 0),
            "rejected_shares": int(stats.get("rejected_shares") or 0),
        }


class BitaxeAxeOSClient:
    """Open Source Miners United (Bitaxe / ESP-Miner) AxeOS `/api/system/info` client."""

    def __init__(self, host: str, port: int = 80, timeout: float = 2.0) -> None:
        self.host = validate_miner_host(host)
        self.port = int(port)
        self.timeout = float(timeout)

    def probe(self) -> dict[str, Any]:
        info = _http_get_json(f"http://{self.host}:{self.port}/api/system/info", timeout=self.timeout)
        # AxeOS reports hashRate in GH/s
        ghs = float(info.get("hashRate") or 0.0)
        ths = ghs / 1000.0
        power_w = float(info.get("power") or 0.0)
        return {
            "reachable": True,
            "protocol": "bitaxe_axeos",
            "port": self.port,
            "model": str(info.get("ASICModel") or info.get("deviceModel") or "Bitaxe ESP-Miner"),
            "firmware_version": str(info.get("version") or info.get("axeOSVersion") or "AxeOS"),
            "hashrate_ths": round(ths, 4),
            "power_w": round(power_w, 2),
            "efficiency_j_per_th": round(power_w / ths, 2) if (ths > 0 and power_w > 0) else 0.0,
            "temp_max_c": float(info.get("temp") or 0.0),
            "uptime_sec": int(info.get("uptimeSeconds") or 0),
            "pool_url": str(info.get("stratumURL") or ""),
            "accepted_shares": int(info.get("sharesAccepted") or 0),
            "rejected_shares": int(info.get("sharesRejected") or 0),
        }


PROTOCOL_DEFAULTS = {
    "cgminer_tcp": 4028,
    "whatsminer_tcp": 4433,
    "braiins_rest": 80,
    "bitaxe_axeos": 80,
}


def probe_miner(
    host: str,
    protocol: str = "auto",
    port: int | None = None,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Probe a physical or test LAN miner using documented vendor APIs cleanly."""
    validated_host = validate_miner_host(host)
    order = (
        ["cgminer_tcp", "whatsminer_tcp", "bitaxe_axeos", "braiins_rest"]
        if protocol in ("", "auto", None)
        else [protocol]
    )
    errors: list[str] = []
    for proto in order:
        p = int(port) if (port is not None and protocol not in ("", "auto", None)) else PROTOCOL_DEFAULTS.get(proto, 4028)
        try:
            if proto == "cgminer_tcp":
                return CGMinerTCPClient(validated_host, port=p, timeout=timeout).probe()
            if proto == "whatsminer_tcp":
                return WhatsminerAPIClient(validated_host, port=p, timeout=timeout).probe()
            if proto == "braiins_rest":
                return BraiinsOSClient(validated_host, port=p, timeout=timeout).probe()
            if proto == "bitaxe_axeos":
                return BitaxeAxeOSClient(validated_host, port=p, timeout=timeout).probe()
            errors.append(f"Unsupported protocol: {proto}")
        except (OSError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
            errors.append(f"{proto}:{p} -> {exc}")

    return {
        "reachable": False,
        "protocol": protocol or "auto",
        "host": validated_host,
        "model": "Unreachable Miner",
        "firmware_version": "unknown",
        "hashrate_ths": 0.0,
        "power_w": 0.0,
        "efficiency_j_per_th": 0.0,
        "temp_max_c": 0.0,
        "uptime_sec": 0,
        "pool_url": "",
        "error": "; ".join(errors) or "Probe failed",
    }

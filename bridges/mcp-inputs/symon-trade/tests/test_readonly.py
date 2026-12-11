"""Read-only release guarantees.

This release must NOT expose order placement, cancellation, transfers, or API-key
management. These tests assert that guarantee at the point of truth: which MCP tools
the server actually registers (its discovery surface), and that the generic request
tool is the GET-only, path-restricted variant.

They import the server with the default environment (SYMON_TRADE_RELEASE unset ->
read_only), so they pin the shipped behaviour, not a configured one.
"""
import asyncio
import json
import os

import pytest

# Ensure the default (read-only) release is under test regardless of ambient env.
os.environ.pop("SYMON_TRADE_RELEASE", None)

from symon_trade import server  # noqa: E402

_WRITE_TOOLS = {
    "symon_trade_create_order",
    "symon_trade_cancel_order",
    "symon_trade_cancel_all_orders",
    "symon_trade_amend_order",
    "symon_trade_batch_create_orders",
    "symon_trade_batch_cancel_orders",
}

_EXPECTED_READ_TOOLS = {
    "symon_trade_get_exchange_status",
    "symon_trade_get_markets",
    "symon_trade_get_market",
    "symon_trade_get_balance",
    "symon_trade_get_positions",
    "symon_trade_get_orders",
    "symon_trade_auth_status",
    "symon_trade_handshake_status",
    "symon_trade_verify_contract",
    "symon_trade_list_endpoints",
    "symon_trade_login",
    "symon_trade_logout",
}


def test_default_release_is_read_only():
    assert server._TRADING is False
    assert server._RELEASE_MODE == "read_only"


def test_no_write_tools_registered():
    exposed = server.REGISTERED_TOOL_NAMES
    leaked = _WRITE_TOOLS & exposed
    assert not leaked, f"write tools exposed in a read-only release: {sorted(leaked)}"


def test_read_tools_present():
    missing = _EXPECTED_READ_TOOLS - server.REGISTERED_TOOL_NAMES
    assert not missing, f"expected read tools missing: {sorted(missing)}"


def test_escape_hatch_is_readonly_variant():
    # The generic request tool is still exposed, but as the read-only variant.
    assert "symon_trade_request" in server.REGISTERED_TOOL_NAMES
    assert hasattr(server, "symon_trade_request_readonly")


def test_escape_hatch_blocks_apikey_and_transfer_paths():
    fn = server.symon_trade_request_readonly
    Model = server.ReadOnlyRequestInput
    for bad in ("/api_keys", "/api_keys/abc", "/portfolio/transfer", "/transfers"):
        out = json.loads(asyncio.run(fn(Model(path=bad))))
        assert out["status"] == "blocked", f"{bad} should be blocked"

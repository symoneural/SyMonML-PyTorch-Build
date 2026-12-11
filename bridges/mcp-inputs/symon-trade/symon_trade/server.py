#!/usr/bin/env python3
"""symon-trade MCP server (the server side Symon / Symon Studio connects to).

Exposes the Kalshi Trade API as MCP tools with three guarantees baked in:
  * read-only by default — order/trade tools refuse unless SYMON_TRADE_ENABLE_WRITES=1;
  * handshake-verified — responses are checked against the pinned contract (warn/strict);
  * ephemeral auth — login acquires credentials, logout shreds them.

Transports: stdio (default) or streamable HTTP (``--http [--port N]``).

Tool families:
  auth       : symon_trade_login / logout / auth_status
  contract   : symon_trade_handshake_status / verify_contract / list_endpoints
  market     : get_markets, get_market, get_market_orderbook, get_events, get_event,
               get_series_list, get_trades, get_exchange_status
  portfolio  : get_balance, get_positions, get_fills, get_orders
  trading    : create_order, cancel_order, cancel_all_orders, amend_order,
               batch_create_orders, batch_cancel_orders   (gated + destructive)
  escape      : symon_trade_request  (any pinned endpoint; writes gated)
"""
from __future__ import annotations

import argparse
import logging
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Optional

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import handshake as hs
from .auth.session import AuthSession
from .config import Settings
from .endpoints import ENDPOINTS, by_name
from .formatting import ResponseFormat, to_json
from .kalshi_client import KalshiAPIError, KalshiClient

log = logging.getLogger("symon_trade.server")

import os as _os
_CONTRACT_PATH = _os.path.join(_os.path.dirname(__file__), "contract.json")

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True}
AUTH_ACT = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}

# --- Release lock -----------------------------------------------------------
# This ships as a READ-ONLY release: order placement/cancellation, transfers, and
# API-key management are NOT exposed. The verified write tools remain in this file
# but are only registered when SYMON_TRADE_RELEASE=trading is set explicitly (and
# even then every write is dry-run/confirm + SYMON_TRADE_ENABLE_WRITES gated). The
# default (and the mode validated in this release) is read_only.
_RELEASE_MODE = _os.getenv("SYMON_TRADE_RELEASE", "read_only").strip().lower()
_TRADING = _RELEASE_MODE == "trading"
# Names of tools actually registered (ground-truth exposure surface; see tests).
REGISTERED_TOOL_NAMES: set[str] = set()


@dataclass
class Runtime:
    settings: Settings
    session: AuthSession
    client: KalshiClient
    contract: dict


_STATE: Optional[Runtime] = None


def _rt() -> Runtime:
    if _STATE is None:  # pragma: no cover
        raise RuntimeError("server runtime not initialized")
    return _STATE


def _ok(data: Any, fmt: ResponseFormat = ResponseFormat.JSON) -> str:
    if fmt == ResponseFormat.MARKDOWN:
        if isinstance(data, dict):
            head = ", ".join(f"{k}" for k in list(data)[:12])
            return f"**keys:** {head}\n\n```json\n{to_json(data)}\n```"
        if isinstance(data, list):
            return f"**{len(data)} items**\n\n```json\n{to_json(data[:50])}\n```"
    return to_json(data)


def _err(e: Exception) -> str:
    if isinstance(e, KalshiAPIError):
        if e.status == 401:
            return f"Error: not authenticated / rejected ({e.body}). Call symon_trade_login first."
        if e.status == 404:
            return f"Error: not found on {e.path}. Check the ticker/id (and that the endpoint still exists — run symon_trade_verify_contract)."
        if e.status == 429:
            return "Error: rate limited. Back off and retry."
        return f"Error: Kalshi API {e.status} on {e.path}: {e.body}"
    return f"Error: {type(e).__name__}: {e}"


# ----------------------------------------------------------------------------
@asynccontextmanager
async def _lifespan(_server: "MCPServer"):
    global _STATE
    settings = Settings.load()
    session = AuthSession(settings)
    try:
        contract = hs.load_contract(_CONTRACT_PATH)
    except Exception as exc:
        log.warning("could not load contract.json (%s); starting with empty contract", exc)
        contract = {"endpoints": {}, "spec_version": None}
    client = KalshiClient(session, settings, contract=contract)
    _STATE = Runtime(settings, session, client, contract)
    await session.autologin()
    log.info(
        "symon-trade up: env=%s release=%s auth=%s writes=%s handshake=%s endpoints=%d tools=%d",
        settings.environment, _RELEASE_MODE, session.mode,
        (settings.enable_writes and _TRADING),
        settings.handshake_mode, len(contract.get("endpoints", {})), len(REGISTERED_TOOL_NAMES),
    )
    try:
        yield
    finally:
        await session.logout()      # shred secrets on shutdown
        await client.aclose()
        _STATE = None


mcp = MCPServer("symon_trade_mcp", lifespan=_lifespan)


def _to_annotations(d: dict) -> ToolAnnotations:
    return ToolAnnotations(
        title=d.get("title"),
        read_only_hint=d.get("readOnlyHint"),
        destructive_hint=d.get("destructiveHint"),
        idempotent_hint=d.get("idempotentHint"),
        open_world_hint=d.get("openWorldHint"),
    )


# mcp 2.x wants a typed ToolAnnotations; keep our concise dict-style annotations
# by coercing them at registration time.
_raw_tool = mcp.tool
def _tool(*args, **kwargs):
    ann = kwargs.get("annotations")
    # Read-only release: a trading tool (destructiveHint=True) is not registered at
    # all — it is absent from tool discovery and cannot be called. Only an explicit
    # SYMON_TRADE_RELEASE=trading build exposes them.
    is_write_tool = isinstance(ann, dict) and ann.get("destructiveHint") is True
    if is_write_tool and not _TRADING:
        return lambda fn: fn  # skip registration, leave the function defined
    if isinstance(ann, dict):
        kwargs["annotations"] = _to_annotations(ann)
    name = kwargs.get("name")

    def _register(fn):
        decorated = _raw_tool(*args, **kwargs)(fn)
        if name:
            REGISTERED_TOOL_NAMES.add(name)
        return decorated
    return _register
mcp.tool = _tool


# ============================ AUTH ==========================================
class LoginInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    method: Optional[str] = Field(default=None, description="api_key | oauth | bearer (default: server's configured mode)")
    key_id: Optional[str] = Field(default=None, description="API key id (api_key mode; omit to use env)")
    private_key_path: Optional[str] = Field(default=None, description="Path to PEM private key (api_key mode)")
    token: Optional[str] = Field(default=None, description="Bearer token (bearer mode; omit to use env)")


@mcp.tool(name="symon_trade_login", annotations={"title": "Log in", **AUTH_ACT})
async def symon_trade_login(params: LoginInput) -> str:
    """Authenticate the Kalshi client. For ``oauth`` this opens a browser (auth-code+PKCE)
    and returns once the loopback callback is received. Credentials are held in shreddable
    buffers and never returned. Prefer configuring credentials via env and calling this with
    just ``method`` so secrets don't pass through tool arguments."""
    rt = _rt()
    try:
        creds = {k: v for k, v in params.model_dump().items() if k != "method" and v}
        await rt.session.login(params.method, **creds)
        return to_json({"status": "authenticated", **rt.session.status()})
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_logout", annotations={"title": "Log out (shred secrets)", **AUTH_ACT})
async def symon_trade_logout() -> str:
    """Log out and shred all in-memory credentials/tokens. Idempotent."""
    await _rt().session.logout()
    return to_json({"status": "logged_out"})


@mcp.tool(name="symon_trade_auth_status", annotations={"title": "Auth status", **READ_ONLY})
async def symon_trade_auth_status() -> str:
    """Report whether the client is authenticated, the auth mode, environment, and write-enablement."""
    return to_json(_rt().session.status())


# ======================== CONTRACT / HANDSHAKE ==============================
@mcp.tool(name="symon_trade_handshake_status", annotations={"title": "Handshake status", **READ_ONLY})
async def symon_trade_handshake_status() -> str:
    """Return the pinned contract's metadata (spec version, endpoint count, servers, security
    schemes, generated_at). Local only — does not hit the network. Use verify_contract to
    compare the pin against the live spec."""
    c = _rt().contract
    return to_json({
        "spec_version": c.get("spec_version"),
        "spec_title": c.get("spec_title"),
        "generated_at": c.get("generated_at"),
        "source_url": c.get("source_url"),
        "endpoint_count": len(c.get("endpoints", {})),
        "servers": c.get("servers"),
        "security_schemes": c.get("security_schemes"),
        "handshake_mode": _rt().settings.handshake_mode,
    })


@mcp.tool(name="symon_trade_verify_contract", annotations={"title": "Verify contract vs live spec", **READ_ONLY})
async def symon_trade_verify_contract() -> str:
    """Fetch Kalshi's live OpenAPI spec and diff it against the pinned contract.

    Returns a drift report: endpoints added / removed / changed (auth flipped, write flipped,
    response-schema hash changed, query params changed) and whether the spec version moved.
    This is the 'handshake' — run it on startup and in CI. Re-pin (scripts/pin_contract.py)
    only after reviewing the diff, so you never silently accept 'data B' for 'data A'."""
    rt = _rt()
    url = rt.settings.openapi_url
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            spec = yaml.safe_load(resp.text)
    except Exception as e:
        return _err(e) + f" (fetching {url})"
    report = hs.verify(rt.contract, spec, source_url=url)
    return to_json(report)


class ListEndpointsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag: Optional[str] = Field(default=None, description="Filter by tag, e.g. 'market', 'orders', 'portfolio'")
    writes_only: bool = Field(default=False, description="Only write (POST/PUT/DELETE) endpoints")


@mcp.tool(name="symon_trade_list_endpoints", annotations={"title": "List endpoints", **READ_ONLY})
async def symon_trade_list_endpoints(params: ListEndpointsInput) -> str:
    """List every endpoint in the pinned contract (method, path, tag, auth, write, summary).
    Use this to discover what symon_trade_request can call."""
    out = []
    for key, e in _rt().contract.get("endpoints", {}).items():
        if params.tag and e.get("tag") != params.tag:
            continue
        if params.writes_only and not e.get("write"):
            continue
        method, _, path = key.partition(" ")
        out.append({"method": method, "path": path, "tag": e.get("tag"),
                    "auth": e.get("auth"), "write": e.get("write"), "summary": e.get("summary")})
    out.sort(key=lambda r: (r["tag"] or "", r["path"]))
    return to_json({"count": len(out), "endpoints": out})


# ============================ MARKET READS ==================================
class MarketsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: Optional[int] = Field(default=100, ge=1, le=1000, description="Max markets")
    cursor: Optional[str] = Field(default=None, description="Pagination cursor")
    event_ticker: Optional[str] = Field(default=None, description="Filter by event ticker")
    series_ticker: Optional[str] = Field(default=None, description="Filter by series ticker")
    status: Optional[str] = Field(default=None, description="open | closed | settled | unopened")
    tickers: Optional[str] = Field(default=None, description="Comma-separated market tickers")
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_markets", annotations={"title": "List markets", **READ_ONLY})
async def get_markets(params: MarketsInput) -> str:
    """List Kalshi markets with optional filters (event/series/status/tickers). Returns the
    markets array and a pagination ``cursor``. Public (no auth)."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_markets").path, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class TickerInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    ticker: str = Field(..., min_length=1, description="Market ticker, e.g. 'KXBTCD-25DEC3117-T95000'")
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_market", annotations={"title": "Get market", **READ_ONLY})
async def get_market(params: TickerInput) -> str:
    """Get a single market by ticker (prices, status, volume). Public."""
    try:
        data = await _rt().client.get(by_name("get_market").path, path_params={"ticker": params.ticker}, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class OrderbookInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    ticker: str = Field(..., min_length=1, description="Market ticker")
    depth: Optional[int] = Field(default=None, ge=1, le=100, description="Levels of book depth")
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_market_orderbook", annotations={"title": "Get order book", **READ_ONLY})
async def get_market_orderbook(params: OrderbookInput) -> str:
    """Get a market's order book (resting bid/ask by price level). Public."""
    try:
        q = {"depth": params.depth} if params.depth else None
        data = await _rt().client.get(by_name("get_market_orderbook").path,
                                      path_params={"ticker": params.ticker}, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class EventsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: Optional[int] = Field(default=100, ge=1, le=1000)
    cursor: Optional[str] = None
    status: Optional[str] = Field(default=None, description="open | closed | settled | unopened")
    series_ticker: Optional[str] = None
    with_nested_markets: Optional[bool] = Field(default=None, description="Embed each event's markets")
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_events", annotations={"title": "List events", **READ_ONLY})
async def get_events(params: EventsInput) -> str:
    """List events (groups of related markets), optionally with nested markets. Public."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_events").path, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class EventInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    event_ticker: str = Field(..., min_length=1)
    with_nested_markets: Optional[bool] = None
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_event", annotations={"title": "Get event", **READ_ONLY})
async def get_event(params: EventInput) -> str:
    """Get a single event by ticker, optionally embedding its markets. Public."""
    try:
        q = {"with_nested_markets": params.with_nested_markets} if params.with_nested_markets is not None else None
        data = await _rt().client.get(by_name("get_event").path,
                                      path_params={"event_ticker": params.event_ticker}, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class SeriesListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Optional[str] = None
    tags: Optional[str] = Field(default=None, description="Comma-separated tags")
    limit: Optional[int] = Field(default=None, ge=1, le=1000)
    cursor: Optional[str] = None
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_series_list", annotations={"title": "List series", **READ_ONLY})
async def get_series_list(params: SeriesListInput) -> str:
    """List series (families of events), filterable by category/tags. Public."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_series_list").path, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


class TradesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: Optional[str] = Field(default=None, description="Filter by market ticker")
    limit: Optional[int] = Field(default=100, ge=1, le=1000)
    cursor: Optional[str] = None
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_trades", annotations={"title": "Get public trades", **READ_ONLY})
async def get_trades(params: TradesInput) -> str:
    """Get public trade prints (executed trades across the exchange or for one market). Public."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_trades").path, query=q, authed=False)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_get_exchange_status", annotations={"title": "Exchange status", **READ_ONLY})
async def get_exchange_status() -> str:
    """Is the exchange active and is trading active right now? Public."""
    try:
        data = await _rt().client.get(by_name("get_exchange_status").path, authed=False)
        return to_json(data)
    except Exception as e:
        return _err(e)


# ============================ PORTFOLIO READS ===============================
class PortfolioListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: Optional[int] = Field(default=100, ge=1, le=1000)
    cursor: Optional[str] = None
    ticker: Optional[str] = None
    response_format: ResponseFormat = ResponseFormat.JSON


@mcp.tool(name="symon_trade_get_balance", annotations={"title": "Account balance", **READ_ONLY})
async def get_balance(response_format: ResponseFormat = ResponseFormat.JSON) -> str:
    """Get your account balance (cents). Requires auth."""
    try:
        data = await _rt().client.get(by_name("get_balance").path)
        return _ok(data, response_format)
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_get_positions", annotations={"title": "Open positions", **READ_ONLY})
async def get_positions(params: PortfolioListInput) -> str:
    """Get your open positions. Requires auth."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_positions").path, query=q)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_get_fills", annotations={"title": "Your fills", **READ_ONLY})
async def get_fills(params: PortfolioListInput) -> str:
    """Get your fills (your executed trades). Requires auth."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_fills").path, query=q)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_get_orders", annotations={"title": "Your orders", **READ_ONLY})
async def get_orders(params: PortfolioListInput) -> str:
    """List your orders (resting and historical). Requires auth."""
    try:
        q = params.model_dump(exclude={"response_format"}, exclude_none=True)
        data = await _rt().client.get(by_name("get_orders").path, query=q)
        return _ok(data, params.response_format)
    except Exception as e:
        return _err(e)


# ============================== TRADING (WRITES) ============================
def _writes_blocked() -> Optional[str]:
    if not _rt().settings.enable_writes:
        return to_json({
            "status": "blocked",
            "reason": "writes are disabled",
            "fix": "set SYMON_TRADE_ENABLE_WRITES=1 (and restart) to enable order/trade tools",
        })
    return None


class CreateOrderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    ticker: str = Field(..., min_length=1, description="Market ticker to trade")
    action: str = Field(..., description="'buy' or 'sell'")
    side: str = Field(..., description="'yes' or 'no'")
    count: int = Field(..., ge=1, description="Number of contracts")
    type: str = Field(default="limit", description="'limit' or 'market'")
    yes_price: Optional[int] = Field(default=None, ge=1, le=99, description="Limit price in cents for YES side")
    no_price: Optional[int] = Field(default=None, ge=1, le=99, description="Limit price in cents for NO side")
    time_in_force: Optional[str] = Field(default=None, description="e.g. 'fill_or_kill' (omit for GTC)")
    client_order_id: Optional[str] = Field(default=None, description="Your idempotency id")
    extra: Optional[dict] = Field(default=None, description="Pass-through for any newer body fields")
    confirm: bool = Field(default=False, description="Must be true to actually place; false returns a dry-run preview")


@mcp.tool(name="symon_trade_create_order", annotations={"title": "Place order", **WRITE})
async def create_order(params: CreateOrderInput) -> str:
    """Place an order. REAL MONEY. Disabled unless SYMON_TRADE_ENABLE_WRITES=1. With
    ``confirm=false`` (default) it returns a dry-run preview of the exact body instead of
    submitting — set ``confirm=true`` to actually place. ``extra`` lets you pass newer body
    fields without a code change (the API is beta)."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    body = params.model_dump(exclude={"confirm", "extra", "response_format"}, exclude_none=True)
    if params.extra:
        body.update(params.extra)
    if not params.confirm:
        return to_json({"status": "dry_run", "would_POST": by_name("create_order").path, "body": body,
                        "note": "set confirm=true to place this order"})
    try:
        data = await _rt().client.post(by_name("create_order").path, json_body=body)
        return to_json({"status": "placed", "result": data})
    except Exception as e:
        return _err(e)


class OrderIdInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    order_id: str = Field(..., min_length=1)


@mcp.tool(name="symon_trade_cancel_order", annotations={"title": "Cancel order", **WRITE})
async def cancel_order(params: OrderIdInput) -> str:
    """Cancel a resting order by id. Disabled unless SYMON_TRADE_ENABLE_WRITES=1."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    try:
        data = await _rt().client.delete(by_name("cancel_order").path, path_params={"order_id": params.order_id})
        return to_json({"status": "cancelled", "result": data})
    except Exception as e:
        return _err(e)


class CancelAllInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    event_ticker: Optional[str] = None
    ticker: Optional[str] = None
    confirm: bool = Field(default=False, description="Must be true; cancels many orders at once")


@mcp.tool(name="symon_trade_cancel_all_orders", annotations={"title": "Cancel all orders", **WRITE})
async def cancel_all_orders(params: CancelAllInput) -> str:
    """Cancel ALL resting orders (optionally scoped to an event/market). Disabled unless
    SYMON_TRADE_ENABLE_WRITES=1; requires confirm=true."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    if not params.confirm:
        return to_json({"status": "needs_confirm", "note": "set confirm=true to cancel all matching orders"})
    try:
        q = {k: v for k, v in {"event_ticker": params.event_ticker, "ticker": params.ticker}.items() if v}
        data = await _rt().client.delete(by_name("cancel_all_orders").path, query=q or None)
        return to_json({"status": "cancelled_all", "result": data})
    except Exception as e:
        return _err(e)


class AmendOrderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    order_id: str = Field(..., min_length=1)
    body: dict = Field(..., description="Amend body, e.g. {'price': 55, 'count': 10} per the live spec")
    confirm: bool = Field(default=False)


@mcp.tool(name="symon_trade_amend_order", annotations={"title": "Amend order", **WRITE})
async def amend_order(params: AmendOrderInput) -> str:
    """Amend an order's price/count. Disabled unless SYMON_TRADE_ENABLE_WRITES=1; confirm=true to apply."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    if not params.confirm:
        return to_json({"status": "dry_run", "would_POST": by_name("amend_order").path.format(order_id=params.order_id), "body": params.body})
    try:
        data = await _rt().client.post(by_name("amend_order").path, path_params={"order_id": params.order_id}, json_body=params.body)
        return to_json({"status": "amended", "result": data})
    except Exception as e:
        return _err(e)


class BatchBodyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: dict = Field(..., description="Batch body per the live spec, e.g. {'orders': [...]}")
    confirm: bool = Field(default=False)


@mcp.tool(name="symon_trade_batch_create_orders", annotations={"title": "Batch place orders", **WRITE})
async def batch_create_orders(params: BatchBodyInput) -> str:
    """Place a batch of orders. Disabled unless SYMON_TRADE_ENABLE_WRITES=1; confirm=true to submit."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    if not params.confirm:
        return to_json({"status": "dry_run", "would_POST": by_name("batch_create_orders").path, "body": params.body})
    try:
        data = await _rt().client.post(by_name("batch_create_orders").path, json_body=params.body)
        return to_json({"status": "placed", "result": data})
    except Exception as e:
        return _err(e)


@mcp.tool(name="symon_trade_batch_cancel_orders", annotations={"title": "Batch cancel orders", **WRITE})
async def batch_cancel_orders(params: BatchBodyInput) -> str:
    """Cancel a batch of orders. Disabled unless SYMON_TRADE_ENABLE_WRITES=1; confirm=true to submit."""
    blocked = _writes_blocked()
    if blocked:
        return blocked
    if not params.confirm:
        return to_json({"status": "needs_confirm", "body": params.body})
    try:
        data = await _rt().client.delete(by_name("batch_cancel_orders").path, json_body=params.body)
        return to_json({"status": "cancelled", "result": data})
    except Exception as e:
        return _err(e)


# ============================ GENERIC ESCAPE HATCH ==========================
class RequestInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    method: str = Field(..., description="GET | POST | PUT | DELETE")
    path: str = Field(..., min_length=1, description="Prefix-less path, e.g. '/portfolio/settlements' (NOT incl. /trade-api/v2)")
    query: Optional[dict] = Field(default=None, description="Query params")
    body: Optional[dict] = Field(default=None, description="JSON body for writes")
    authed: bool = Field(default=True, description="Send auth headers (true for portfolio/orders)")
    confirm: bool = Field(default=False, description="Required true for write methods")


@mcp.tool(name="symon_trade_request", annotations={"title": "Call any pinned endpoint", **WRITE})
async def symon_trade_request(params: RequestInput) -> str:
    """Escape hatch to call ANY endpoint (use symon_trade_list_endpoints to discover them).
    Reads work as-is; writes (POST/PUT/DELETE) require SYMON_TRADE_ENABLE_WRITES=1 AND confirm=true.
    The response is still handshake-checked against the pinned contract."""
    rt = _rt()
    method = params.method.upper()
    is_write = method in {"POST", "PUT", "DELETE", "PATCH"}
    if is_write:
        blocked = _writes_blocked()
        if blocked:
            return blocked
        if not params.confirm:
            return to_json({"status": "needs_confirm", "method": method, "path": params.path, "body": params.body,
                            "note": "set confirm=true to run this write"})
    try:
        data = await rt.client.request(method, params.path, query=params.query, json_body=params.body, authed=params.authed)
        return to_json(data if isinstance(data, (dict, list)) else {"result": data})
    except Exception as e:
        return _err(e)


# In the read-only release the WRITE escape hatch above is never registered; expose
# a strictly read-only variant under the same tool name instead: GET only, with
# API-key-management and transfer paths refused outright.
if not _TRADING:
    _FORBIDDEN_READ_SUBSTR = ("api_key", "transfer")

    class ReadOnlyRequestInput(BaseModel):
        model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
        path: str = Field(..., min_length=1, description="Prefix-less GET path, e.g. '/markets' or '/portfolio/settlements' (NOT incl. /trade-api/v2)")
        query: Optional[dict] = Field(default=None, description="Query params")
        authed: bool = Field(default=True, description="Send auth headers (needed for portfolio/account reads)")

    @mcp.tool(name="symon_trade_request", annotations={"title": "Call any pinned READ endpoint", **READ_ONLY})
    async def symon_trade_request_readonly(params: ReadOnlyRequestInput) -> str:
        """Read-only escape hatch — GET any pinned endpoint (discover them with
        symon_trade_list_endpoints). This is a READ-ONLY release: only GET is permitted,
        and API-key-management and transfer paths are refused. The response is still
        handshake-checked against the pinned contract."""
        low = params.path.lower()
        if any(b in low for b in _FORBIDDEN_READ_SUBSTR):
            return to_json({
                "status": "blocked",
                "reason": "read-only release: API-key management and transfer endpoints are not exposed",
                "path": params.path,
            })
        try:
            data = await _rt().client.request("GET", params.path, query=params.query, authed=params.authed)
            return to_json(data if isinstance(data, (dict, list)) else {"result": data})
        except Exception as e:
            return _err(e)


# ================================= ENTRYPOINT ===============================
def main() -> None:
    parser = argparse.ArgumentParser(description="symon-trade MCP server")
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    parser.add_argument("--port", type=int, default=8000, help="port for --http")
    args = parser.parse_args()

    # stdio transport must keep stdout clean -> log to stderr only
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if args.http:
        mcp.run("streamable-http", host="127.0.0.1", port=args.port)
    else:
        mcp.run("stdio")


if __name__ == "__main__":
    main()

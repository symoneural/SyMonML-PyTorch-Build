"""Verified-core Kalshi endpoint registry (source of truth for curated tools).

Every entry here was taken from the live OpenAPI spec (docs.kalshi.com/openapi.yaml),
not invented. This is the *trading-critical core*; the full ~85-endpoint surface is
expanded onto this by running ``scripts/pin_contract.py`` on a networked machine,
which parses the live spec directly. Keeping the core here means the curated,
typed MCP tools and the seed contract both derive from one place.

path templates use ``{param}`` placeholders; ``path_params`` is auto-derived.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_PARAM_RE = re.compile(r"\{([^}]+)\}")
_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


@dataclass(frozen=True)
class Endpoint:
    name: str                       # stable tool-ish id, e.g. "get_markets"
    method: str                     # GET | POST | PUT | DELETE
    path: str                       # template, prefix-less, e.g. "/markets/{ticker}"
    tag: str
    summary: str
    auth: bool                      # requires signed/bearer auth
    query_params: tuple[str, ...] = ()
    body: bool = False              # has a request body
    deprecated: bool = False
    path_params: tuple[str, ...] = field(default=(), init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "path_params", tuple(_PARAM_RE.findall(self.path)))

    @property
    def write(self) -> bool:
        return self.method.upper() in _WRITE_METHODS

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"


def E(name, method, path, tag, summary, auth, query=(), body=False, deprecated=False) -> Endpoint:
    return Endpoint(name, method.upper(), path, tag, summary, auth, tuple(query), body, deprecated)


# --- Verified core -------------------------------------------------------
ENDPOINTS: list[Endpoint] = [
    # exchange (public)
    E("get_exchange_status", "GET", "/exchange/status", "exchange", "Exchange trading/active status", False),
    E("get_exchange_schedule", "GET", "/exchange/schedule", "exchange", "Exchange hours schedule", False),
    E("get_exchange_announcements", "GET", "/exchange/announcements", "exchange", "Exchange-wide announcements", False),
    E("get_user_data_timestamp", "GET", "/exchange/user_data_timestamp", "exchange", "Last validation time of user data endpoints", False),
    E("get_series_fee_changes", "GET", "/series/fee_changes", "exchange", "Upcoming series fee changes", False),

    # market (public)
    E("get_markets", "GET", "/markets", "market", "List markets", False,
      query=("limit", "cursor", "event_ticker", "series_ticker", "status", "tickers", "min_close_ts", "max_close_ts")),
    E("get_market", "GET", "/markets/{ticker}", "market", "Get a single market", False),
    E("get_market_orderbook", "GET", "/markets/{ticker}/orderbook", "market", "Get a market's order book", False,
      query=("depth",)),
    E("get_multiple_orderbooks", "GET", "/markets/orderbooks", "market", "Get multiple markets' order books", False,
      query=("tickers", "depth")),
    E("get_trades", "GET", "/markets/trades", "market", "Public trade prints", False,
      query=("ticker", "limit", "cursor", "min_ts", "max_ts")),
    E("get_market_candlesticks", "GET", "/series/{series_ticker}/markets/{ticker}/candlesticks", "market",
      "Candlesticks for a market", False, query=("start_ts", "end_ts", "period_interval")),
    E("batch_get_candlesticks", "GET", "/markets/candlesticks", "market", "Batch market candlesticks", False,
      query=("tickers", "start_ts", "end_ts", "period_interval")),
    E("get_series_list", "GET", "/series", "market", "List series", False, query=("category", "tags", "limit", "cursor")),
    E("get_series", "GET", "/series/{series_ticker}", "market", "Get a single series", False),

    # events (public, one authed)
    E("get_events", "GET", "/events", "events", "List events", False,
      query=("limit", "cursor", "status", "series_ticker", "with_nested_markets")),
    E("get_event", "GET", "/events/{event_ticker}", "events", "Get a single event", False, query=("with_nested_markets",)),
    E("get_event_metadata", "GET", "/events/{event_ticker}/metadata", "events", "Event metadata", False),
    E("get_multivariate_events", "GET", "/events/multivariate", "events", "List multivariate events", False,
      query=("limit", "cursor")),
    E("get_event_fee_changes", "GET", "/events/fee_changes", "events", "Upcoming event fee changes", False),
    E("get_event_candlesticks", "GET", "/series/{series_ticker}/events/{ticker}/candlesticks", "events",
      "Candlesticks for an event", False, query=("start_ts", "end_ts", "period_interval")),

    # portfolio (authed reads)
    E("get_balance", "GET", "/portfolio/balance", "portfolio", "Account balance (cents)", True),
    E("get_positions", "GET", "/portfolio/positions", "portfolio", "Open positions", True,
      query=("limit", "cursor", "ticker", "event_ticker", "settlement_status")),
    E("get_fills", "GET", "/portfolio/fills", "portfolio", "Your fills (executed trades)", True,
      query=("limit", "cursor", "ticker", "order_id", "min_ts", "max_ts")),
    E("get_settlements", "GET", "/portfolio/settlements", "portfolio", "Settled positions", True,
      query=("limit", "cursor")),
    E("get_total_resting_order_value", "GET", "/portfolio/summary/total_resting_order_value", "portfolio",
      "Total value of resting orders", True),

    # orders (authed reads)
    E("get_orders", "GET", "/portfolio/orders", "orders", "List your orders", True,
      query=("limit", "cursor", "ticker", "event_ticker", "status", "min_ts", "max_ts")),
    E("get_order", "GET", "/portfolio/orders/{order_id}", "orders", "Get a single order", True),

    # orders (authed WRITES)
    E("create_order", "POST", "/portfolio/events/orders", "orders", "Place an order", True, body=True),
    E("cancel_order", "DELETE", "/portfolio/events/orders/{order_id}", "orders", "Cancel an order", True),
    E("cancel_all_orders", "DELETE", "/portfolio/events/orders", "orders", "Cancel all resting orders", True,
      query=("event_ticker", "ticker")),
    E("batch_create_orders", "POST", "/portfolio/events/orders/batched", "orders", "Place a batch of orders", True, body=True),
    E("batch_cancel_orders", "DELETE", "/portfolio/events/orders/batched", "orders", "Cancel a batch of orders", True, body=True),
    E("amend_order", "POST", "/portfolio/events/orders/{order_id}/amend", "orders", "Amend an order's price/count", True, body=True),
    E("decrease_order", "POST", "/portfolio/events/orders/{order_id}/decrease", "orders", "Decrease an order's count", True, body=True),

    # order groups (authed WRITES)
    E("get_order_groups", "GET", "/portfolio/order_groups", "order-groups", "List order groups", True),
    E("create_order_group", "POST", "/portfolio/order_groups/create", "order-groups", "Create an order group", True, body=True),
    E("get_order_group", "GET", "/portfolio/order_groups/{order_group_id}", "order-groups", "Get an order group", True),
    E("delete_order_group", "DELETE", "/portfolio/order_groups/{order_group_id}", "order-groups", "Delete an order group", True),
]

_BY_NAME = {e.name: e for e in ENDPOINTS}
_BY_KEY = {e.key: e for e in ENDPOINTS}


def by_name(name: str) -> Endpoint:
    return _BY_NAME[name]


def get(name: str, default=None):
    return _BY_NAME.get(name, default)


def by_key(method: str, path: str):
    return _BY_KEY.get(f"{method.upper()} {path}")


def read_endpoints() -> list[Endpoint]:
    return [e for e in ENDPOINTS if not e.write]


def write_endpoints() -> list[Endpoint]:
    return [e for e in ENDPOINTS if e.write]

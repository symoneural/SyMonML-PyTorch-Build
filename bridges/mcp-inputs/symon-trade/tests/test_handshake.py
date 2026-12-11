from copy import deepcopy

from symon_trade import handshake as hs

SPEC = {
    "openapi": "3.0.0",
    "info": {"version": "1.0.0", "title": "t"},
    "servers": [{"url": "https://x/trade-api/v2"}],
    "components": {
        "schemas": {
            "Mkt": {"type": "object", "properties": {"ticker": {"type": "string"}, "yes_bid": {"type": "integer"}}}
        },
        "securitySchemes": {"kalshiAccessKey": {"type": "apiKey"}},
    },
    "paths": {
        "/markets": {
            "get": {
                "operationId": "getMarkets", "tags": ["market"],
                "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Mkt"}}}}},
            }
        },
        "/portfolio/balance": {
            "get": {
                "operationId": "getBalance", "tags": ["portfolio"], "security": [{"kalshiAccessKey": []}],
                "responses": {"200": {"content": {"application/json": {"schema": {"type": "object", "properties": {"balance": {"type": "integer"}}}}}}},
            }
        },
        "/portfolio/orders": {
            "post": {"operationId": "createOrder", "tags": ["orders"], "security": [{"kalshiAccessKey": []}],
                     "requestBody": {}, "responses": {"201": {"content": {"application/json": {"schema": {"type": "object", "properties": {"order": {"type": "object"}}}}}}}}
        },
    },
}


def test_pin_basic():
    c = hs.pin_from_spec(SPEC, source_url="u")
    assert c["endpoint_count"] == 3
    assert c["spec_version"] == "1.0.0"
    assert "kalshiAccessKey" in c["security_schemes"]
    eps = c["endpoints"]
    assert eps["GET /markets"]["auth"] is False
    assert eps["GET /portfolio/balance"]["auth"] is True
    assert eps["POST /portfolio/orders"]["write"] is True
    assert eps["POST /portfolio/orders"]["request_body"] is True
    assert set(eps["GET /markets"]["response"]["properties"]) == {"ticker", "yes_bid"}


def test_verify_identical_is_ok():
    c = hs.pin_from_spec(SPEC)
    report = hs.verify(c, SPEC)
    assert report["ok"] is True
    assert report["added"] == [] and report["removed"] == [] and report["changed"] == []


def test_verify_detects_drift():
    pinned = hs.pin_from_spec(SPEC)
    live = deepcopy(SPEC)
    # 1) response schema change on /markets
    live["components"]["schemas"]["Mkt"]["properties"]["last_price"] = {"type": "integer"}
    # 2) remove the balance endpoint
    del live["paths"]["/portfolio/balance"]
    # 3) add a new endpoint
    live["paths"]["/exchange/status"] = {"get": {"operationId": "s", "tags": ["exchange"], "responses": {}}}

    report = hs.verify(pinned, live)
    assert report["ok"] is False
    assert "GET /portfolio/balance" in report["removed"]
    assert "GET /exchange/status" in report["added"]
    changed_keys = {c["endpoint"] for c in report["changed"]}
    assert "GET /markets" in changed_keys


def test_response_problems():
    c = hs.pin_from_spec(SPEC)
    assert hs.response_problems(c, "GET", "/markets", {"ticker": "A", "yes_bid": 1}) == []
    missing = hs.response_problems(c, "GET", "/markets", {"ticker": "A"})
    assert any("missing" in p for p in missing)
    extra = hs.response_problems(c, "GET", "/markets", {"ticker": "A", "yes_bid": 1, "surprise": 9})
    assert any("unpinned" in p for p in extra)
    # unknown endpoint -> no problems (nothing pinned)
    assert hs.response_problems(c, "GET", "/nope", {"x": 1}) == []

"""Test-only stdio MCP process with synthetic Xweather responses."""

import json
from urllib.parse import unquote, urlsplit

from symon_weather.server import make_server
from symon_weather.xweather import XweatherClient


def fixture(req):
    _, endpoint, location = urlsplit(req.full_url).path.split("/", 2)
    if endpoint == "places" and unquote(location) == "Namespace Test,NC":
        return json.dumps({
            "success": False,
            "error": {"code": "unauthorized_namespace", "description": "PRIVATE_FIXTURE_VALUE"},
        }).encode()
    record = {
        "place": {"name": "Raleigh", "state": "NC", "country": "US"},
        "loc": {"lat": 35.78, "long": -78.64},
    }
    if endpoint == "observations":
        record["id"] = "FIX"
        record["ob"] = {"tempF": 42, "tempC": 5.56, "dateTimeISO": "2026-01-01T12:00:00-05:00"}
    if endpoint == "forecasts":
        record["periods"] = [
            {"weather": "Fixture sky", "maxTempF": 58, "minTempF": 42,
             "dateTimeISO": "2026-01-01T07:00:00-05:00"},
            {"weather": "Fixture rain", "maxTempF": 55, "minTempF": 45,
             "dateTimeISO": "2026-01-02T07:00:00-05:00"},
        ]
    response = [record] if endpoint == "forecasts" else record
    return json.dumps({"success": True, "error": None, "response": response}).encode()


if __name__ == "__main__":
    make_server(lambda: XweatherClient("fixture-id", "fixture-secret", fetch=fixture)).run(transport="stdio")

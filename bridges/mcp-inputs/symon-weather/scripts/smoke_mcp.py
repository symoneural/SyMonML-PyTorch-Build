"""Check the shipped stdio entry point and optionally verify live Xweather data."""

import argparse
import asyncio
import os
import re
import sys
from datetime import datetime
from math import isfinite

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

try:
    from mcp.shared.exceptions import MCPError as McpError
except ImportError:  # pragma: no cover - mcp 1.x fallback
    from mcp.shared.exceptions import McpError  # type: ignore[no-redef]


TOOLS = {"current_conditions", "daily_forecast", "resolve_place"}
FORECAST_DAYS = 2
SAFE_TOOL_ERRORS = (
    "Xweather denied access (403).",
    "Xweather denied access (unauthorized_namespace).",
    "Xweather rejected the credentials (401).",
    "Xweather rejected the credentials (invalid_client).",
    "Xweather is rate limiting requests (429).",
    "The Xweather key or plan does not allow this endpoint.",
    "The Xweather request limit has been reached.",
    "The Xweather daily request limit has been reached.",
    "Xweather is rate limiting this request.",
    "Could not reach Xweather or the request timed out.",
    "Xweather returned an unexpected redirect.",
    "Xweather could not resolve this location.",
    "Xweather returned no data for this location.",
    "Xweather returned no weather data for this location.",
    "Xweather returned no usable observation.",
    "Xweather returned no usable forecast periods.",
    "Xweather response exceeded the allowed size.",
    "Xweather returned invalid JSON.",
    "Xweather could not complete the request.",
    "Unexpected Xweather response envelope.",
    "Unexpected Xweather record shape.",
    "Unexpected Xweather forecast record shape.",
    "Unexpected Xweather response schema.",
    "Configure XWEATHER_CLIENT_ID and XWEATHER_CLIENT_SECRET in the server environment.",
)


def safe_tool_error(result):
    for item in result.content:
        if item.type != "text":
            continue
        for error in SAFE_TOOL_ERRORS:
            if error in item.text:
                return error
        status = re.search(r"Xweather request failed \(HTTP ([1-5][0-9]{2})\)\.", item.text)
        if status:
            return f"Xweather request failed (HTTP {status[1]})."
    return "MCP returned an unrecognized tool error."


def weather_timestamp(record, temperature_fields):
    if not isinstance(record, dict) or not isinstance(record.get("dateTimeISO"), str):
        return None
    weather = record.get("weather")
    if not (isinstance(weather, str) and weather.strip()) and not any(
        type(value) in (float, int) and isfinite(value)
        for value in (record.get(field) for field in temperature_fields)
    ):
        return None
    try:
        timestamp = datetime.fromisoformat(record["dateTimeISO"])
    except ValueError:
        return None
    return timestamp if timestamp.utcoffset() is not None else None


def place_summary(payload):
    place = payload.get("place")
    coordinates = payload.get("coordinates")
    if not isinstance(place, dict) or not isinstance(coordinates, dict):
        return None
    name = place.get("name")
    latitude, longitude = coordinates.get("lat"), coordinates.get("long")
    if not isinstance(name, str) or not name.strip():
        return None
    if type(latitude) not in (float, int) or type(longitude) not in (float, int):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return "Named place with valid coordinates."


def observation_summary(payload):
    timestamp = weather_timestamp(payload.get("observation"), ("tempF", "tempC"))
    return timestamp.isoformat() if timestamp else None


def forecast_summary(payload):
    periods = payload.get("periods")
    if payload.get("interval") != "day" or not isinstance(periods, list) or len(periods) != FORECAST_DAYS:
        return None
    times = [weather_timestamp(period, ("maxTempF", "minTempF", "maxTempC", "minTempC")) for period in periods]
    if None in times or times[0].date() >= times[1].date():
        return None
    return ", ".join(timestamp.isoformat() for timestamp in times)


async def check_live_tool(session, tool, arguments, summarize):
    try:
        async with asyncio.timeout(15):
            result = await session.call_tool(tool, arguments)
    except (McpError, TimeoutError):
        print(f"Live {tool} failed. MCP did not complete the call.", file=sys.stderr)
        return False
    is_err = getattr(result, "is_error", getattr(result, "isError", False))
    if is_err:
        print(f"Live {tool} failed. {safe_tool_error(result)}", file=sys.stderr)
        return False
    payload = getattr(result, "structured_content", getattr(result, "structuredContent", None)) or {}
    summary = summarize(payload) if payload.get("source") == "Xweather" else None
    if summary is None:
        print(f"Live {tool} failed. Xweather returned no usable result for this tool.", file=sys.stderr)
        return False
    print(f"Live {tool} verified through MCP. {summary}")
    return True


async def check(location: str, live: bool) -> int:
    names = ("XWEATHER_CLIENT_ID", "XWEATHER_CLIENT_SECRET")
    env = {name: os.environ.get(name, "") if live else "" for name in names}
    if live and not all(v.strip() for v in env.values()):
        print("Live check not run: configure both Xweather variables in this process environment.", file=sys.stderr)
        return 2
    pythonpath = os.environ.get("PYTHONPATH")
    if pythonpath:
        env["PYTHONPATH"] = pythonpath
    params = StdioServerParameters(command=sys.executable, args=["-m", "symon_weather"], env=env)
    async with asyncio.timeout(70), stdio_client(params) as (read, write), ClientSession(read, write) as session:
        async with asyncio.timeout(15):
            identity = await session.initialize()
            catalog = await session.list_tools()
        server_info = getattr(identity, "server_info", getattr(identity, "serverInfo", None))
        server_name = getattr(server_info, "name", None)
        if server_name != "Symon Weather" or {tool.name for tool in catalog.tools} != TOOLS:
            print("MCP returned an unexpected server identity or tool catalog.", file=sys.stderr)
            return 1
        print("MCP initialized: Symon Weather")
        print("Tools:", ", ".join(sorted(TOOLS)))
        if not live:
            print("Handshake only. No upstream request was made.")
            return 0
        checks = (
            ("resolve_place", {"location": location}, place_summary),
            ("current_conditions", {"location": location}, observation_summary),
            ("daily_forecast", {"location": location, "days": FORECAST_DAYS}, forecast_summary),
        )
        results = [await check_live_tool(session, tool, arguments, summarize) for tool, arguments, summarize in checks]
        return 0 if all(results) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--location", default="Raleigh,NC")
    parser.add_argument(
        "--live", action="store_true", help="Verify a live place lookup, observation, and two daily forecast periods."
    )
    args = parser.parse_args()
    try:
        return asyncio.run(check(args.location, args.live))
    except Exception:
        print("MCP smoke test failed to complete; check package installation and the client environment.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

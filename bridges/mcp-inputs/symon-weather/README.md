# Symon Weather

Symon Weather is a standalone, read-only MCP server for Windows.

```text
Future model/tool host -> local MCP over stdio -> Symon Weather -> Xweather Weather REST API over HTTPS
```

[Xweather Data Portal](https://data.portal.xweather.com/) is where you manage credentials. The server makes HTTPS requests to `https://data.api.xweather.com` and exposes its tools over local stdio.

| MCP tool | What it does | Upstream REST endpoint |
| --- | --- | --- |
| `resolve_place` | Resolve city/region, postal code, station ID, or coordinates | [Places](https://www.xweather.com/docs/weather-api/endpoints/places) |
| `current_conditions` | Return latest reported station observation with timestamp and units | [Observations](https://www.xweather.com/docs/weather-api/endpoints/observations) |
| `daily_forecast` | Return 1–7 daily periods, default 3 | [Forecasts](https://www.xweather.com/docs/weather-api/endpoints/forecasts) |

Observation timestamps are station report times. Forecast timestamps are local forecast valid times.

## Install on Windows

Run these commands from PowerShell in the project checkout. The Windows checks used Python 3.14.7 x64. If starting with the supplied ZIP, its top-level `Symon_Weather` directory is the project root.

```powershell
Set-Location S:\Symon_Weather
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-cache-dir .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe .\scripts\smoke_mcp.py
```

The package pins MCP Python SDK 1.29.0. Pip resolves its transitive dependencies during installation.

## Local MCP launch

Supply these two variables through the MCP host's private process environment, using the host's secret store or a private local startup mechanism.

- `XWEATHER_CLIENT_ID`
- `XWEATHER_CLIENT_SECRET`

The server reads the process environment at call time (no `.env` or `.env.example` files are kept in Git). Keep credential values in the host's private secret store or keyring and out of Git, command arguments, and logs. See [Xweather Weather API authentication](https://www.xweather.com/docs/weather-api/getting-started/authentication).

The MCP host launches the following command and controls stdin and stdout. It can launch from any working directory.

```powershell
& 'S:\Symon_Weather\.venv\Scripts\python.exe' -m symon_weather
```

For hosts that support an `mcpServers` configuration, use this entry.

```json
{
  "mcpServers": {
    "symon-weather": {
      "command": "S:\\Symon_Weather\\.venv\\Scripts\\python.exe",
      "args": ["-m", "symon_weather"]
    }
  }
}
```

Confirm initialization and discovery with the handshake-only smoke command above. With both credentials supplied privately in the launching process, run the live check. It calls `resolve_place`, `current_conditions`, and `daily_forecast` for two periods through one stdio session.

```powershell
.\.venv\Scripts\python.exe .\scripts\smoke_mcp.py --live --location "Raleigh,NC"
```

Tool discovery works without keys. Offline tests use synthetic provider responses. The live check reports each REST endpoint's outcome independently. For `unauthorized_namespace`, ask Xweather Support to confirm the approved namespace for the standalone Windows backend and use a matching restricted credential. A generic 403 may also indicate endpoint entitlement. See [Xweather Weather API authentication](https://www.xweather.com/docs/weather-api/getting-started/authentication) and [Xweather response codes](https://www.xweather.com/docs/weather-api/getting-started/responses).

## Layout and scope

- `src/symon_weather/xweather.py`: fixed-host HTTPS GETs, no redirects, bounded responses and curated fields.
- `src/symon_weather/server.py`: read-only MCP tools; stdio entry point.
- `tests/`: synthetic provider responses, unit cases and real stdio protocol exchanges.
- `scripts/smoke_mcp.py` verifies the handshake and tool catalog by default and supports opt-in live checks for all three tools.

Xweather requires credentials in the upstream HTTPS query parameters. Keep URL-level request logging disabled. MCP errors use fixed messages and omit upstream request URLs and raw response bodies.

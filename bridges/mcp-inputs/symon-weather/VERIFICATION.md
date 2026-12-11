# Symon Weather Windows release candidate

Verified on SYMON on December 3, 2026, with Windows 11 x64 (build 26300), CPython 3.14.7 x64, and MCP Python SDK 1.29.0.

| Check | Result |
| --- | --- |
| ZIP extraction | The destination contained only the source ZIP. Extracted 13 files directly into `S:\Symon_Weather`. Original SHA-256 `8F826024C19EBAAD7483006FF3DCA5CB2201957DB48E13B4B71E3021C83E8AE7`. |
| Clean installation | Created an isolated Python virtual environment from a fresh copy of the release source. Built and installed the package with fresh downloads from PyPI. `pip check` passed. |
| Installed stdio executable | Initialized `Symon Weather` and discovered exactly `resolve_place`, `current_conditions`, and `daily_forecast` from `C:\Windows`. A separate raw stdio check found no listening TCP or bound UDP sockets owned by the idle MCP process. |
| Offline test suite | 13 of 13 tests passed. The synthetic Xweather fixture provided a place, a dated observation, and two forecast periods through stdio. Tests covered forecast bounds, malformed responses, and redaction of credential-bearing errors and malformed redirect headers. |
| Live-check code with fixtures | In a single stdio session, the smoke runner accepted all three synthetic results. A separate fixture reported a sanitized place-lookup namespace denial and completed the observation and forecast checks. |
| Provider transport | Certificate-verified outbound TLS 1.3 to `data.api.xweather.com:443` passed. |

The MCP SDK emitted a Pydantic settings warning about its `lifespan` field on stderr. Both MCP client checks completed successfully and stdout contained valid MCP messages.

## Rerun on Windows

From the project root, run these commands in PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated --disable-pip-version-check install --no-cache-dir --index-url https://pypi.org/simple .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe .\scripts\smoke_mcp.py
```

## Live Xweather check

The live command exited with code `2` and the credential precheck message `Live check not run: configure both Xweather variables in this process environment.` Authenticated place lookup, current conditions, and forecast are pending. Supply `XWEATHER_CLIENT_ID` and `XWEATHER_CLIENT_SECRET` through private process settings, then run the command below. The live check reports an outcome for each endpoint.

```powershell
& 'S:\Symon_Weather\.venv\Scripts\python.exe' 'S:\Symon_Weather\scripts\smoke_mcp.py' --live --location 'Raleigh,NC'
```

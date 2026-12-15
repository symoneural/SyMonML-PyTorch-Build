import asyncio
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOLS = {"resolve_place", "current_conditions", "daily_forecast"}


class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_server_initialize_list_and_call(self):
        args = [str(Path(__file__).with_name("fixture_server.py"))]
        async with asyncio.timeout(20), stdio_client(
            StdioServerParameters(command=sys.executable, args=args)
        ) as (read, write), ClientSession(read, write) as session:
            init_res = await session.initialize()
            server_info = getattr(init_res, "server_info", getattr(init_res, "serverInfo", None))
            self.assertEqual(server_info.name, "Symon Weather")
            catalog = await session.list_tools()
            self.assertEqual({tool.name for tool in catalog.tools}, TOOLS)
            self.assertTrue(
                all(
                    tool.annotations
                    and getattr(tool.annotations, "read_only_hint", getattr(tool.annotations, "readOnlyHint", False))
                    for tool in catalog.tools
                )
            )
            cases = {
                "resolve_place": ("place", "name", "Raleigh"),
                "current_conditions": ("observation", "tempF", 42),
                "daily_forecast": ("interval", None, "day"),
            }
            for name, (first, key, value) in cases.items():
                with self.subTest(name=name):
                    arguments = {"location": "Raleigh,NC"}
                    if name == "daily_forecast":
                        arguments["days"] = 2
                    result = await session.call_tool(name, arguments)
                    self.assertFalse(getattr(result, "is_error", getattr(result, "isError", False)), result.content)
                    payload = getattr(result, "structured_content", getattr(result, "structuredContent", None))
                    self.assertIsNotNone(payload)
                    self.assertEqual(payload["source"], "Xweather")
                    if name == "daily_forecast":
                        self.assertEqual(payload[first], value)
                        self.assertEqual(
                            [(period["dateTimeISO"], period["maxTempF"]) for period in payload["periods"]],
                            [("2026-01-01T07:00:00-05:00", 58), ("2026-01-02T07:00:00-05:00", 55)],
                        )
                    else:
                        self.assertEqual(payload[first][key], value)
                    self.assertNotIn("fixture-secret", str(result))

    async def test_real_entry_point_reports_missing_credentials_without_network(self):
        src_dir = str(Path(__file__).resolve().parents[1] / "src")
        async with asyncio.timeout(20), stdio_client(StdioServerParameters(
            command=sys.executable, args=["-m", "symon_weather"],
            env={"XWEATHER_CLIENT_ID": "", "XWEATHER_CLIENT_SECRET": "", "PYTHONPATH": src_dir},
        )) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            self.assertEqual({tool.name for tool in (await session.list_tools()).tools}, TOOLS)
            result = await session.call_tool("current_conditions", {"location": "Raleigh,NC"})
            self.assertTrue(getattr(result, "is_error", getattr(result, "isError", False)))
            self.assertIn("Configure XWEATHER_CLIENT_ID", result.content[0].text)

    async def test_live_smoke_validates_all_tools_with_independent_outcomes(self):
        smoke_path = Path(__file__).resolve().parents[1] / "scripts" / "smoke_mcp.py"
        spec = spec_from_file_location("weather_smoke", smoke_path)
        smoke = module_from_spec(spec)
        spec.loader.exec_module(smoke)
        smoke.os = SimpleNamespace(environ={
            "XWEATHER_CLIENT_ID": "fixture-id", "XWEATHER_CLIENT_SECRET": "fixture-secret",
        })

        def fixture_parameters(command, args, env):
            self.assertEqual(args, ["-m", "symon_weather"])
            return StdioServerParameters(
                command=command, args=[str(Path(__file__).with_name("fixture_server.py"))], env=env,
            )

        for location, expected in (("Raleigh,NC", 0), ("Namespace Test,NC", 1)):
            with self.subTest(location=location):
                output, error = StringIO(), StringIO()
                with (
                    patch.object(smoke, "StdioServerParameters", side_effect=fixture_parameters) as parameters,
                    redirect_stdout(output),
                    redirect_stderr(error),
                ):
                    self.assertEqual(await smoke.check(location, live=True), expected)
                parameters.assert_called_once()
                stdout, stderr = output.getvalue(), error.getvalue()
                self.assertIn("Live current_conditions verified through MCP.", stdout)
                self.assertIn("Live daily_forecast verified through MCP.", stdout)
                if expected:
                    self.assertIn("Live resolve_place failed. Xweather denied access (unauthorized_namespace).", stderr)
                else:
                    self.assertIn("Live resolve_place verified through MCP.", stdout)
                self.assertNotIn("PRIVATE_FIXTURE_VALUE", stdout + stderr)
                self.assertNotIn("fixture-secret", stdout + stderr)

"""Stdio is the only launch transport; stdout is reserved for MCP frames."""

from collections.abc import Callable
from typing import Annotated

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # pragma: no cover - mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from .xweather import WeatherError, XweatherClient


class Place(BaseModel):
    name: str | None
    state: str | None
    country: str | None


class Coordinates(BaseModel):
    lat: float | None
    long: float | None


class PlaceResult(BaseModel):
    source: str
    place: Place
    coordinates: Coordinates


class Observation(BaseModel):
    dateTimeISO: str | None
    weather: str | None
    tempF: float | None
    tempC: float | None
    humidity: float | None
    windSpeedMPH: float | None
    windSpeedKPH: float | None
    windDir: str | None


class ObservationResult(PlaceResult):
    station_id: str | None
    observation: Observation


class ForecastPeriod(BaseModel):
    dateTimeISO: str | None
    weather: str | None
    maxTempF: float | None
    minTempF: float | None
    maxTempC: float | None
    minTempC: float | None
    pop: float | None


class ForecastResult(PlaceResult):
    interval: str
    periods: list[ForecastPeriod]


def make_server(client_factory: Callable[[], XweatherClient] = XweatherClient.from_environment) -> _MCPServer:
    server = _MCPServer(
        "Symon Weather",
        instructions="Read-only Xweather REST data. Distinguish observed from forecast timestamps.",
    )
    hints = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
    )

    @server.tool(annotations=hints)
    def resolve_place(location: str) -> PlaceResult:
        """Resolve a city and region, postal code, station ID, or latitude,longitude with Xweather."""
        try:
            return PlaceResult.model_validate(client_factory().resolve_place(location))
        except WeatherError as exc:
            raise ToolError(str(exc)) from None
        except ValidationError:
            raise ToolError("Unexpected Xweather response schema.") from None

    @server.tool(annotations=hints)
    def current_conditions(location: str) -> ObservationResult:
        """Get the latest reported station conditions and observation time for a location."""
        try:
            return ObservationResult.model_validate(client_factory().current_conditions(location))
        except WeatherError as exc:
            raise ToolError(str(exc)) from None
        except ValidationError:
            raise ToolError("Unexpected Xweather response schema.") from None

    @server.tool(annotations=hints)
    def daily_forecast(location: str, days: Annotated[int, Field(ge=1, le=7, strict=True)] = 3) -> ForecastResult:
        """Get up to seven daily forecast periods with local times and temperature units."""
        try:
            return ForecastResult.model_validate(client_factory().daily_forecast(location, days))
        except WeatherError as exc:
            raise ToolError(str(exc)) from None
        except ValidationError:
            raise ToolError("Unexpected Xweather response schema.") from None

    return server


def main() -> None:
    make_server().run(transport="stdio")

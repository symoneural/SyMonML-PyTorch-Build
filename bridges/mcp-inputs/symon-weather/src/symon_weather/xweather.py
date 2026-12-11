"""Narrow Xweather REST client. No credentials or raw upstream errors are logged."""

import json
import math
import os
import re
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://data.api.xweather.com"
MAX_BYTES = 1_000_000
_LOCATION = re.compile(r"[\w .,'-]{1,100}", re.UNICODE)
_RESERVED_LOCATIONS = {
    "places": {"closest", "within", "search", "airports", "postalcodes"},
    "observations": {"closest", "within", "search", "archive", "summary"},
    "forecasts": {"route"},
}
_ERROR_CODES = {
    "unauthorized_namespace": "Xweather denied access (unauthorized_namespace). Check the key's approved namespace for this backend.",
    "invalid_client": "Xweather rejected the credentials (invalid_client). Check the server's key configuration.",
    "insufficient_scope": "The Xweather key or plan does not allow this endpoint.",
    "maxhits": "The Xweather request limit has been reached.",
    "maxhits_daily": "The Xweather daily request limit has been reached.",
    "maxhits_min": "Xweather is rate limiting this request. Try again later.",
    "invalid_location": "Xweather could not resolve this location.",
    "no_location": "Xweather could not resolve this location.",
    "not_found": "Xweather returned no data for this location.",
}
_HTTP_ERRORS = {
    401: "Xweather rejected the credentials (401). Check the server's key configuration.",
    403: "Xweather denied access (403). Check the key's namespace and endpoint entitlement.",
    429: "Xweather is rate limiting requests (429). Try again later.",
}


class WeatherError(Exception):
    """Message is safe for the MCP tool result."""


class _NoRedirect(HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, headers):
        # Let urllib report the status without parsing an untrusted Location header.
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _fetch(req: Request) -> bytes:
    # Never follow an upstream redirect with a credential-bearing URL.
    with build_opener(_NoRedirect()).open(req, timeout=8) as res:
        return res.read(MAX_BYTES + 1)


def _location(value: str) -> str:
    value = value.strip()
    if not _LOCATION.fullmatch(value) or not any(c.isalnum() for c in value):
        raise WeatherError("Use a city and region, postal code, station ID, or latitude,longitude.")
    parts = value.split(",")
    if len(parts) == 2:
        try:
            lat, lon = (float(part.strip()) for part in parts)
        except ValueError:
            pass
        else:
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise WeatherError("Coordinates must be within latitude ±90 and longitude ±180.")
            return ",".join(part.strip() for part in parts)
    return value


def _object(value: Any, message: str) -> dict:
    if not isinstance(value, dict):
        raise WeatherError(message)
    return value


def _error_message(response: dict) -> str | None:
    error = response.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return _ERROR_CODES.get(code) if isinstance(code, str) else None


def _http_error_message(error: HTTPError) -> str:
    status = error.code
    with error:
        if 300 <= status < 400:
            return "Xweather returned an unexpected redirect. No redirect was followed."
        try:
            body = error.read(MAX_BYTES + 1)
            response = json.loads(body) if len(body) <= MAX_BYTES else None
        except (OSError, HTTPException, ValueError, RecursionError):
            response = None
    if isinstance(response, dict) and response.get("success") is False:
        message = _error_message(response)
        if message is not None:
            return message
    return _HTTP_ERRORS.get(status, f"Xweather request failed (HTTP {status}).")


def _fields(record: dict, names: tuple[str, ...]) -> dict:
    # Only bounded scalars from a fixed projection cross the MCP boundary.
    answer = {}
    for name in names:
        value = record.get(name)
        if isinstance(value, str):
            answer[name] = value[:240]
        elif value is None or isinstance(value, (int, bool)) or (
            isinstance(value, float) and math.isfinite(value)
        ):
            answer[name] = value
        else:
            answer[name] = None
    return answer


class XweatherClient:
    def __init__(self, client_id: str, client_secret: str, *, fetch=_fetch):
        self._id = client_id
        self._secret = client_secret
        self._fetch = fetch

    @classmethod
    def from_environment(cls):
        client_id = os.environ.get("XWEATHER_CLIENT_ID", "").strip()
        client_secret = os.environ.get("XWEATHER_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise WeatherError(
                "Configure XWEATHER_CLIENT_ID and XWEATHER_CLIENT_SECRET in the server environment."
            )
        return cls(client_id, client_secret)

    def _first(self, route: str, location: str, *, days: int | None = None) -> dict:
        if route not in _RESERVED_LOCATIONS:
            raise WeatherError("Unsupported weather endpoint.")
        location = _location(location)
        if location.casefold() in _RESERVED_LOCATIONS[route]:
            raise WeatherError("Use a city and region, postal code, station ID, or latitude,longitude.")
        path = quote(location, safe=",")
        params = {"client_id": self._id, "client_secret": self._secret}
        if days is not None:
            params.update(filter="day", plimit=str(days))
        req = Request(
            f"{BASE}/{route}/{path}?{urlencode(params)}",
            headers={"Accept": "application/json", "User-Agent": "symon-weather/0.1.0"},
            method="GET",
        )
        try:
            body = self._fetch(req)
        except HTTPError as exc:
            raise WeatherError(_http_error_message(exc)) from None
        except (OSError, HTTPException):
            raise WeatherError("Could not reach Xweather or the request timed out.") from None
        if len(body) > MAX_BYTES:
            raise WeatherError("Xweather response exceeded the allowed size.")
        try:
            response = _object(json.loads(body), "Unexpected Xweather response envelope.")
        except (ValueError, RecursionError):
            raise WeatherError("Xweather returned invalid JSON.") from None
        if response.get("success") is not True:
            raise WeatherError(_error_message(response) or "Xweather could not complete the request.")
        result = response.get("response")
        if result == [] or result is None:
            raise WeatherError("Xweather returned no weather data for this location.")
        if isinstance(result, list):
            result = result[0]
        return _object(result, "Unexpected Xweather record shape.")

    def _project(self, result: dict) -> dict:
        place = result.get("place")
        loc = result.get("loc")
        data = {
            "source": "Xweather",
            "place": _fields(place if isinstance(place, dict) else {}, ("name", "state", "country")),
            "coordinates": _fields(loc if isinstance(loc, dict) else {}, ("lat", "long")),
        }
        return data

    def resolve_place(self, location: str) -> dict:
        return self._project(self._first("places", location))

    def current_conditions(self, location: str) -> dict:
        result = self._first("observations", location)
        observation = _object(result.get("ob"), "Xweather returned no usable observation.")
        conditions = _fields(observation, (
            "dateTimeISO", "weather", "tempF", "tempC", "humidity", "windSpeedMPH",
            "windSpeedKPH", "windDir",
        ))
        if not conditions["dateTimeISO"]:
            conditions["dateTimeISO"] = _fields(result, ("obDateTime",))["obDateTime"]
        return {
            **self._project(result),
            "station_id": _fields(result, ("id",))["id"],
            "observation": conditions,
        }

    def daily_forecast(self, location: str, days: int = 3) -> dict:
        if type(days) is not int or not 1 <= days <= 7:
            raise WeatherError("Forecast days must be an integer from 1 through 7.")
        result = self._first("forecasts", location, days=days)
        periods = result.get("periods")
        if not isinstance(periods, list) or not periods:
            raise WeatherError("Xweather returned no usable forecast periods.")
        output = [
            _fields(_object(period, "Unexpected Xweather forecast record shape."), (
                "dateTimeISO", "weather", "maxTempF", "minTempF", "maxTempC", "minTempC", "pop",
            ))
            for period in periods[:days]
        ]
        return {**self._project(result), "interval": "day", "periods": output}

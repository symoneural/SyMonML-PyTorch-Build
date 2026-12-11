import io
import json
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPSHandler, build_opener
from urllib.response import addinfourl

from symon_weather.xweather import MAX_BYTES, WeatherError, XweatherClient


def wrapped(data):
    return json.dumps({"success": True, "error": None, "response": data}).encode()


class ClientTests(unittest.TestCase):
    def client(self, response):
        self.requests = []

        def fetch(request):
            self.requests.append(request)
            return response

        return XweatherClient("fixture-id", "fixture-secret", fetch=fetch)

    def test_place_and_exact_rest_request(self):
        client = self.client(wrapped({"place": {"name": "Québec"}, "loc": {"lat": 46.8, "long": -71.2}}))
        answer = client.resolve_place("Québec,QC")
        req = self.requests[0]
        uri = urlsplit(req.full_url)
        self.assertEqual((req.method, uri.scheme, uri.netloc), ("GET", "https", "data.api.xweather.com"))
        self.assertEqual(uri.path, "/places/Qu%C3%A9bec,QC")
        self.assertEqual(parse_qs(uri.query), {"client_id": ["fixture-id"], "client_secret": ["fixture-secret"]})
        self.assertEqual(answer["place"]["name"], "Québec")
        self.assertNotIn("fixture-secret", str(answer))
        client.resolve_place("46.8, -71.2")
        self.assertEqual(urlsplit(self.requests[1].full_url).path, "/places/46.8,-71.2")

    def test_observation_preserves_units_and_timestamp(self):
        client = self.client(wrapped({"id": "FIX", "ob": {"dateTimeISO": "2026-01-01T12:00:00-05:00", "tempF": 41, "tempC": 5}}))
        answer = client.current_conditions("Raleigh,NC")
        self.assertEqual(answer["station_id"], "FIX")
        self.assertEqual(answer["observation"]["tempF"], 41)
        self.assertEqual(answer["observation"]["dateTimeISO"], "2026-01-01T12:00:00-05:00")
        self.assertTrue(urlsplit(self.requests[0].full_url).path.startswith("/observations/"))

    def test_observation_accepts_legacy_observation_time(self):
        timestamp = "2026-01-01T12:00:00-05:00"
        client = self.client(wrapped({
            "obDateTime": timestamp,
            "ob": {"recDateTimeISO": "2026-01-01T12:01:00-05:00", "tempF": 41},
        }))
        answer = client.current_conditions("Raleigh,NC")
        self.assertEqual(answer["observation"]["dateTimeISO"], timestamp)

    def test_forecast_bounded_even_if_provider_overreturns(self):
        client = self.client(wrapped([{"periods": [{"maxTempF": 50}, {"maxTempF": 60}]}]))
        answer = client.daily_forecast("Raleigh,NC", 1)
        self.assertEqual([item["maxTempF"] for item in answer["periods"]], [50])
        query = parse_qs(urlsplit(self.requests[0].full_url).query)
        self.assertEqual((query["filter"], query["plimit"]), (["day"], ["1"]))
        self.assertNotIn("limit", query)

    def test_bad_input_never_calls_upstream(self):
        client = self.client(b"")
        for value in ("https://bad.test", "../raleigh", "raleigh?key=foo", "91,20", "1,181", "a" * 101):
            with self.subTest(value=value), self.assertRaises(WeatherError):
                client.current_conditions(value)
        for value in (False, 0, 8, 2.5):
            with self.subTest(value=value), self.assertRaises(WeatherError):
                client.daily_forecast("Raleigh,NC", value)
        for tool, value in ((client.resolve_place, "Closest"),
                            (client.current_conditions, "archive"),
                            (client.daily_forecast, "route")):
            with self.subTest(value=value), self.assertRaises(WeatherError):
                tool(value)
        self.assertEqual(self.requests, [])

    def test_upstream_errors_do_not_expose_url_or_payload(self):
        def fetch(req):
            raise HTTPError(req.full_url, 403, "fixture-secret", {}, io.BytesIO(b"fixture-secret"))

        with self.assertRaisesRegex(WeatherError, "403") as error:
            XweatherClient("fixture-id", "fixture-secret", fetch=fetch).resolve_place("Raleigh,NC")
        self.assertNotIn("fixture-secret", str(error.exception))

    def test_redirect_is_rejected_before_parsing_its_location(self):
        class RedirectResponse(HTTPSHandler):
            def https_open(self, request):
                headers = Message()
                headers["Location"] = "https://[fixture-secret]/"
                response = addinfourl(io.BytesIO(b""), headers, request.full_url, 302)
                response.msg = "Found"
                return response

        with patch("symon_weather.xweather.build_opener", wraps=lambda *handlers: build_opener(
            RedirectResponse(), *handlers
        )):
            with self.assertRaisesRegex(WeatherError, "unexpected redirect") as error:
                XweatherClient("fixture-id", "fixture-secret").resolve_place("Raleigh,NC")
        self.assertNotIn("fixture-secret", str(error.exception))

    def test_namespace_error_is_sanitized_with_or_without_http_403(self):
        body = b'{"success":false,"error":{"code":"unauthorized_namespace","description":"fixture-secret"}}'

        def fetch(req):
            raise HTTPError(req.full_url, 403, "fixture-secret", {}, io.BytesIO(body))

        for client in (self.client(body), XweatherClient("fixture-id", "fixture-secret", fetch=fetch)):
            with self.assertRaisesRegex(WeatherError, "unauthorized_namespace") as error:
                client.resolve_place("Raleigh,NC")
            self.assertNotIn("fixture-secret", str(error.exception))

    def test_malformed_empty_and_oversized_payload_fail(self):
        options = ((b"No JSON", "invalid JSON"), (wrapped([]), "no weather data"),
                   (wrapped(42), "record shape"), (b"x" * (MAX_BYTES + 1), "size"))
        for response, message in options:
            with self.subTest(message=message), self.assertRaisesRegex(WeatherError, message):
                self.client(response).resolve_place("Raleigh,NC")

    def test_invalid_envelope_error_code_is_not_leaked(self):
        client = self.client(b'{"success":false,"error":{"code":["fixture-secret"]}}')
        with self.assertRaisesRegex(WeatherError, "could not complete"):
            client.resolve_place("Raleigh,NC")

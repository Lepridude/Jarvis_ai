import unittest
from unittest.mock import patch

from jarvis import assistant, brain, weather
from jarvis.__main__ import Server

WX = {
    "current": {
        "time": "2026-01-15T12:15",
        "temperature_2m": -4.1,
        "apparent_temperature": -7,
        "relative_humidity_2m": 75,
        "surface_pressure": 1004,
        "wind_speed_10m": 2.7,
        "precipitation": 0,
        "weather_code": 71,
    },
    "timezone": "Europe/Moscow",
}
CITY = {
    "results": [
        {
            "name": "Москва",
            "latitude": 55.75221,
            "longitude": 37.61556,
            "country": "Россия",
        }
    ]
}
POINT = {"action": "device", "lat": 55.75221, "lon": 37.61556}


class WeatherTests(unittest.TestCase):
    def setUp(self):
        self.wx = weather.Weather()

    @patch("jarvis.weather.fetch")
    def test_no_default_tracking(self, fetch):
        self.assertIn("Откройте", assistant.instant("Где я?", self.wx))
        self.assertIsNone(self.wx.update({"action": "refresh"}))
        self.assertIsNone(self.wx.update({"action": "read"}))
        fetch.assert_not_called()

    @patch("jarvis.weather.fetch", return_value=WX)
    def test_device(self, fetch):
        report = self.wx.update(POINT)
        self.assertEqual(fetch.call_args.kwargs["latitude"], 55.75)
        self.assertEqual(fetch.call_args.kwargs["longitude"], 37.62)
        self.assertEqual(fetch.call_args.kwargs["wind_speed_unit"], "ms")
        self.assertEqual(report["sky"], "Снег")
        self.assertIn("55.75", assistant.instant("Джарвис, мои координаты", self.wx))
        self.assertIn("-4.1", assistant.instant("Какая сейчас погода?", self.wx))
        self.assertEqual(fetch.call_count, 1)
        self.wx.update({"action": "clear"})
        self.assertIsNone(self.wx.update({"action": "refresh"}))
        self.assertEqual(fetch.call_count, 1)

    @patch("jarvis.weather.fetch", side_effect=[CITY, WX, WX])
    def test_city_and_refresh(self, fetch):
        self.wx.update({"action": "city", "city": "Москва"})
        self.assertIn("Выбранный город Москва", self.wx.answer("где я"))
        with patch(
            "jarvis.weather.time.time", return_value=self.wx.report["updated"] + 1801
        ):
            self.assertIn("1004 гПа", self.wx.answer("погода"))
        self.assertEqual(fetch.call_count, 3)
        self.assertIsNone(weather.Weather().update({"action": "read"}))

    @patch("jarvis.weather.fetch", side_effect=[CITY, WX])
    def test_one_time_weather(self, fetch):
        self.assertIn("Снег", assistant.instant("Погода Москва", self.wx))
        self.assertIsNone(self.wx.update({"action": "read"}))

    @patch("jarvis.weather.fetch")
    def test_invalid_queries(self, fetch):
        for value in (True, "1", float("nan"), 91, -91, None):
            with self.assertRaises(ValueError):
                self.wx.update({**POINT, "lat": value})
        with self.assertRaises(ValueError):
            self.wx.update({"action": "city", "city": "https://example.com"})
        fetch.assert_not_called()

    @patch("jarvis.weather.fetch")
    def test_reset_while_fetching(self, fetch):
        def slow(*args, **kwargs):
            self.wx.update({"action": "clear"})
            return WX

        fetch.side_effect = slow
        self.assertIsNone(self.wx.update(POINT))
        self.assertIsNone(self.wx.place)

    @patch("jarvis.weather.fetch", return_value={"current": {}})
    def test_bad_forecast(self, fetch):
        with self.assertRaises(ValueError):
            self.wx.update(POINT)
        self.assertIsNone(self.wx.report)

    def test_private_entry(self):
        with Server() as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertIsNone(server.weather.report)


class ModelTests(unittest.TestCase):
    @patch("jarvis.brain.ollama", return_value={"status": "success"})
    def test_download(self, ollama):
        with self.assertRaises(ValueError):
            brain.download("not-local:cloud")
        ollama.assert_not_called()
        brain.download("qwen3:1.7b")
        ollama.assert_called_once_with(
            "/api/pull", {"model": "qwen3:1.7b", "stream": False}, timeout=3600
        )

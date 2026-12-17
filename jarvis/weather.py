"""Opt-in Open-Meteo lookup. No on-disk location history."""

import http.client
import json
import math
import re
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen


def fetch(host, path, **params):
    url = f"https://{host}.open-meteo.com/v1/{path}?{urlencode(params)}"
    try:
        with urlopen(url, timeout=10) as response:
            result = json.loads(response.read(256000))
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError
        return result
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise ValueError("Нет связи с Open-Meteo. Повторите позже.") from exc


def coordinate(value, limit):
    if type(value) not in (int, float) or not -limit <= value <= limit:
        raise ValueError("Некорректные координаты.")
    return round(value, 2)


def resolve(city):
    if (
        not isinstance(city, str)
        or not re.fullmatch(r"[а-яёa-zА-ЯЁA-Z\- ']{2,80}", city)
        or not city.strip()
    ):
        raise ValueError("Введите название города.")
    result = fetch("geocoding-api", "search", name=city.strip(), count=1, language="ru")
    try:
        place = result["results"][0]
        return {
            "label": str(place["name"]),
            "region": ", ".join(
                str(place[key]) for key in ("admin1", "country") if place.get(key)
            ),
            "lat": coordinate(place["latitude"], 90),
            "lon": coordinate(place["longitude"], 180),
            "device": False,
        }
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Город не найден. Проверьте название.") from exc


def sky(code):
    if code == 0:
        return "Ясно"
    if code in (1, 2):
        return "Переменная облачность"
    if code == 3:
        return "Пасмурно"
    if code in (45, 48):
        return "Туман"
    if code in (56, 57, 66, 67):
        return "Ледяной дождь"
    if 51 <= code <= 55:
        return "Морось"
    if 61 <= code <= 65 or 80 <= code <= 82:
        return "Дождь"
    if 71 <= code <= 77 or code in (85, 86):
        return "Снег"
    if code >= 95:
        return "Гроза"
    return "Нет описания"


def forecast(place):
    fields = {
        "temp": "temperature_2m",
        "feels": "apparent_temperature",
        "humidity": "relative_humidity_2m",
        "wind": "wind_speed_10m",
        "pressure": "surface_pressure",
        "precip": "precipitation",
        "code": "weather_code",
    }
    raw = fetch(
        "api",
        "forecast",
        latitude=place["lat"],
        longitude=place["lon"],
        current=",".join(fields.values()),
        wind_speed_unit="ms",
        timezone="auto",
    )
    try:
        now = raw["current"]
        values = {k: now[field] for k, field in fields.items()}
        if not all(
            type(v) in (float, int) and math.isfinite(v) for v in values.values()
        ):
            raise ValueError
        return {
            **place,
            **values,
            "sky": sky(values["code"]),
            "local_time": str(now["time"]).replace("T", " "),
            "zone": str(raw["timezone"]),
            "updated": time.time(),
        }
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Open-Meteo вернул неполные данные.") from exc


def describe(report):
    return (
        f"{report['label']}. {report['sky']}, {report['temp']} °C. "
        f"Ощущается как {report['feels']} °C. Влажность {report['humidity']} %. "
        f"Ветер {report['wind']} м/с. Давление {report['pressure']} гПа. "
        f"Осадки {report['precip']} мм. Данные Open-Meteo."
    )


class Weather:
    """One location per application instance. Forgetting invalidates pending requests."""

    def __init__(self):
        self.lock = threading.Lock()
        self.version = 0
        self.place = None
        self.report = None

    def update(self, request):
        action = request.get("action")
        with self.lock:
            if action == "clear":
                self.version += 1
                self.place = self.report = None
                return None
            if action == "read":
                return self.report
            if action not in ("city", "device", "refresh"):
                raise ValueError("Неизвестный запрос.")
            self.version += 1
            version = self.version
            place = self.place
        if action == "city":
            place = resolve(request.get("city"))
        elif action == "device":
            place = {
                "label": "Моя точка",
                "region": "",
                "device": True,
                "lat": coordinate(request.get("lat"), 90),
                "lon": coordinate(request.get("lon"), 180),
            }
        if not place:
            return None
        report = forecast(place)
        with self.lock:
            if version == self.version:
                self.place, self.report = place, report
            return self.report

    def answer(self, cmd):
        geo = cmd in ("где я", "где я нахожусь", "мои координаты", "мое местоположение")
        if not geo and cmd not in (
            "погода",
            "погода сейчас",
            "какая погода",
            "какая сейчас погода",
            "какая сегодня погода",
            "какая погода сейчас",
            "погода здесь",
            "погода у меня",
        ):
            return None
        report = self.update({"action": "read"})
        if not report:
            return "Откройте «Погода», введите город или разрешите определение местоположения."
        if geo:
            name = (
                "Последняя точка устройства"
                if report["device"]
                else "Выбранный город " + report["label"]
            )
            return f"{name}. Широта {report['lat']}, долгота {report['lon']}. Часовой пояс {report['zone']}."
        if time.time() - report["updated"] > 1800:
            try:
                report = self.update({"action": "refresh"})
            except ValueError as exc:
                return str(exc)
        return describe(report) if report else "Местоположение сброшено."

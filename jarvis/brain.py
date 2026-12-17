"""Jarvis AI. Local-only adaptation of OpenUltron's Ollama and weather routes."""

import http.client
import json
import os
from urllib.parse import urlencode
from urllib.request import urlopen

MODELS = ("qwen3:1.7b", "qwen3:0.6b", "qwen3:4b", "qwen3:8b")
DEFAULT = os.getenv("JARVIS_MODEL", MODELS[0])
if DEFAULT not in MODELS:
    DEFAULT = MODELS[0]
SYSTEM = (
    "Ты Джарвис, персональный помощник для Linux. Отвечай по-русски, кратко и точно. "
    "У тебя нет доступа к компьютеру, интернету и приложениям. "
    "Не говори, что выполнил действие. Команды обрабатываются отдельно. /no_think"
)


def ollama(path, data=None, timeout=2):
    # Direct loopback, no proxies, redirects, API keys or cloud model IDs.
    client = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        if data is None:
            client.request("GET", path)
        else:
            client.request(
                "POST",
                path,
                json.dumps(data).encode(),
                {"Content-Type": "application/json"},
            )
        response = client.getresponse()
        if response.status != 200:
            raise OSError(response.status)
        return json.loads(response.read(2_000_000))
    finally:
        client.close()


def available():
    try:
        found = [
            m["name"] for m in ollama("/api/tags")["models"] if not m.get("remote_host")
        ]
        return [name for name in MODELS if name in found]
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        http.client.HTTPException,
    ):
        return []


def chat(text, history, model):
    if model not in MODELS:
        raise ValueError("Неизвестная модель")
    if model not in available():
        return f"Для диалога запустите Ollama и выполните в терминале ollama pull {model}. Команды работают и без модели."
    messages = [{"role": "system", "content": SYSTEM}]
    for item in history[-6:]:
        if (
            isinstance(item, dict)
            and item.get("role") in ("user", "assistant")
            and isinstance(item.get("content"), str)
        ):
            messages.append({"role": item["role"], "content": item["content"][:600]})
    messages.append({"role": "user", "content": text})
    try:
        data = ollama(
            "/api/chat",
            {
                "model": model,
                "messages": messages,
                "think": False,
                "stream": False,
                "options": {"num_ctx": 4096, "num_predict": 640},
            },
            timeout=180,
        )
        answer = data["message"]["content"].strip()
        return answer or "Модель не вернула текст. Попробуйте переформулировать вопрос."
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        http.client.HTTPException,
    ):
        return "Не удалось получить ответ от Ollama. Проверьте свободную память и состояние сервиса."


def weather(city):
    def fetch(host, path, **params):
        with urlopen(
            f"https://{host}.open-meteo.com/v1/{path}?{urlencode(params)}", timeout=8
        ) as response:
            return json.load(response)

    try:
        geo = fetch("geocoding-api", "search", name=city[:100], count=1, language="ru")
        if not geo.get("results"):
            return (
                "Город не найден. Попробуйте написать название в именительном падеже."
            )
        place = geo["results"][0]
        wx = fetch(
            "api",
            "forecast",
            latitude=place["latitude"],
            longitude=place["longitude"],
            current="temperature_2m,apparent_temperature,wind_speed_10m",
            timezone="auto",
        )["current"]
        return (
            f"{place['name']}, {wx['temperature_2m']} °C. По ощущениям {wx['apparent_temperature']} °C. "
            f"Ветер {wx['wind_speed_10m']} км/ч. Данные Open-Meteo."
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        http.client.HTTPException,
    ):
        return "Сейчас нет связи с Open-Meteo."

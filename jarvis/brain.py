"""Jarvis AI. OpenUltron Ollama adaptation with optional free online chat."""

import http.client
import json
import os
import threading

from . import online
from .weather import describe, forecast, resolve

VISION = "qwen3-vl:2b"
MODELS = ("qwen3:1.7b", "qwen3:0.6b", "qwen3:4b", "qwen3:8b", VISION)
DEFAULT = os.getenv("JARVIS_MODEL", MODELS[0])
if DEFAULT not in MODELS:
    DEFAULT = MODELS[0]
SYSTEM = (
    "Ты Джарвис, персональный помощник для компьютера. Отвечай по-русски, кратко и точно. "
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


_download = threading.Lock()


def download(model):
    if model not in MODELS:
        raise ValueError("Неизвестная модель.")
    if not _download.acquire(blocking=False):
        raise ValueError("Загрузка уже идёт.")
    try:
        try:
            result = ollama(
                "/api/pull", {"model": model, "stream": False}, timeout=3600
            )
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise ValueError(
                "Загрузка не удалась. Проверьте подключение к интернету, место на диске и запуск Ollama."
            ) from exc
        if not isinstance(result, dict) or result.get("status") != "success":
            raise ValueError("Ollama не подтвердила загрузку.")
    finally:
        _download.release()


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


def chat(
    text,
    history,
    model,
    key=None,
    *,
    system=SYSTEM,
    structured=False,
    image=None,
    strict=False,
):
    if model not in (*MODELS, online.ROUTER):
        raise ValueError("Неизвестная модель")
    if model != online.ROUTER and model not in available():
        if strict:
            raise ValueError(
                "Для этой задачи выберите установленную модель или OpenRouter Free."
            )
        return f"Для диалога запустите Ollama и выполните в терминале ollama pull {model}. Команды работают и без модели."
    messages = [{"role": "system", "content": system}]
    for item in history[-6:]:
        if (
            isinstance(item, dict)
            and item.get("role") in ("user", "assistant")
            and isinstance(item.get("content"), str)
        ):
            messages.append({"role": item["role"], "content": item["content"][:600]})
    messages.append({"role": "user", "content": text})
    if image is not None:
        if model != VISION:
            raise ValueError("Снимок можно обработать только локально.")
        messages[-1]["images"] = [image]
    if model == online.ROUTER:
        return online.complete(messages, key)
    try:
        data = ollama(
            "/api/chat",
            {
                "model": model,
                "messages": messages,
                "think": False,
                **({"format": "json"} if structured else {}),
                "stream": False,
                "options": {"num_ctx": 4096, "num_predict": 640},
            },
            timeout=420 if image else 180,
        )
        answer = data["message"]["content"].strip()
        if strict and not answer:
            raise ValueError("Пустой ответ.")
        return answer or "Модель не вернула текст. Попробуйте переформулировать вопрос."
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        http.client.HTTPException,
    ):
        if strict:
            raise ValueError("Не удалось получить ответ от Ollama.") from None
        return "Не удалось получить ответ от Ollama. Проверьте свободную память и состояние сервиса."


def weather(city):
    try:
        return describe(forecast(resolve(city)))
    except ValueError as exc:
        return str(exc)

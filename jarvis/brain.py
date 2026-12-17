"""Jarvis AI. OpenUltron Ollama adaptation with optional free online chat."""

import http.client
import json
import os
import re
import sys
import threading
from urllib.parse import urlsplit

from . import online
from .weather import describe, forecast, resolve

VISION = "qwen3-vl:2b"
MODELS = ("qwen3:1.7b", "qwen3:0.6b", "qwen3:4b", "qwen3:8b", VISION)
DEFAULT = os.getenv("JARVIS_MODEL", MODELS[0])
SYSTEM = (
    "Ты Джарвис, персональный помощник для компьютера. Отвечай по-русски, кратко и точно. "
    "Для запуска программ и работы с интернетом в приложении есть отдельные команды. "
    "Предложи подходящую команду, например «Покажи приложения», «Запусти Telegram», «Пилот, вставь текст», «Открой YouTube», «Найди в интернете …», "
    "«Найди на Ютубе …», «Вики …» или «Проверь интернет». Ты не видишь открытые страницы. "
    "Не говори, что выполнил действие. Команды обрабатываются отдельно. /no_think"
)


def local_name(name):
    if not isinstance(name, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}", name
    ):
        return False
    return (
        name != online.ROUTER
        and ".." not in name
        and "cloud" not in name.lower()
        and not name.endswith("/")
    )


if not local_name(DEFAULT):
    DEFAULT = MODELS[0]


def endpoint():
    raw = (
        os.getenv("JARVIS_OLLAMA_HOST") or os.getenv("OLLAMA_HOST") or "127.0.0.1:11434"
    ).strip()
    url = urlsplit(raw if "://" in raw else "http://" + raw)
    host = {
        "localhost": "localhost",
        "127.0.0.1": "127.0.0.1",
        "0.0.0.0": "127.0.0.1",
        "::1": "::1",
        "::": "::1",
    }.get(url.hostname)
    if (
        not host
        or url.scheme != "http"
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.port == 0
    ):
        raise ValueError("Разрешена только локальная Ollama по HTTP.")
    return host, url.port or 11434


class OllamaHTTPError(OSError):
    pass


def ollama(path, data=None, timeout=5):
    # Never use proxies, redirects or a remote host to send conversations.
    host, port = endpoint()
    client = http.client.HTTPConnection(host, port, timeout=timeout)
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
            raise OllamaHTTPError(response.status)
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


def probe():
    try:
        host, port = endpoint()
    except ValueError:
        return {
            "available": [],
            "connected": False,
            "address": "",
            "detail": "Проверьте OLLAMA_HOST. Нужен локальный HTTP-адрес, например 127.0.0.1:11434.",
        }
    address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    result = {"available": [], "connected": False, "address": address}
    try:
        rows = ollama("/api/tags")["models"]
        if not isinstance(rows, list):
            raise TypeError
        found = set()
        for row in rows:
            if (
                not isinstance(row, dict)
                or row.get("remote_host")
                or row.get("remote_model")
            ):
                continue
            name = row.get("name") or row.get("model")
            caps = row.get("capabilities")
            if not local_name(name) or (caps and "completion" not in caps):
                continue
            if re.search(
                r"(^|[/:_-])(embed(ding|dings)?|rerank(er)?)([/:_.-]|$)", name.lower()
            ):
                continue
            found.add(name)
        result["connected"] = True
        result["available"] = [m for m in MODELS if m in found] + sorted(
            found - set(MODELS)
        )
        if found:
            detail = f"Ollama на связи · {address}"
        elif rows:
            detail = "Ollama работает. Видны только облачные модели или модели без чата. Скачайте локальную модель для диалога."
        else:
            detail = "Ollama работает, но список моделей пуст. Скачайте модель в настройках или выполните ollama pull qwen3:1.7b."
    except TimeoutError:
        detail = f"Ollama на {address} не ответила за 5 секунд. Повторите проверку, когда завершится загрузка."
    except OllamaHTTPError as exc:
        detail = f"Ошибка HTTP {exc.args[0]} при запросе списка моделей на {address}. Проверьте адрес Ollama."
    except (OSError, http.client.HTTPException):
        tip = (
            "Проверьте systemctl status ollama и ollama list."
            if sys.platform.startswith("linux")
            else "Проверьте запуск Ollama и команду ollama list."
        )
        detail = f"Нет соединения с Ollama на {address}. {tip}"
    except (ValueError, KeyError, TypeError, AttributeError):
        detail = (
            f"На {address} получен неверный ответ /api/tags. Проверьте порт Ollama."
        )
    return {**result, "detail": detail}


def available():
    return probe()["available"]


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
    if model != online.ROUTER:
        if not local_name(model):
            raise ValueError("Неизвестная модель")
        status = probe()
        if model not in status["available"]:
            reason = status["detail"]
            if status["available"]:
                reason = f"Ollama работает. Модель {model} отсутствует. Выберите установленную модель в настройках или выполните ollama pull {model}."
            if strict:
                raise ValueError(reason)
            return reason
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
                **(
                    {"think": False}
                    if model.startswith(("qwen3:", "qwen3-vl:"))
                    else {}
                ),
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
    except OllamaHTTPError as exc:
        reason = {
            404: "Ollama не нашла модель. Обновите список в настройках.",
            400: "Модель отклонила запрос. Выберите другую модель для диалога.",
            500: "Ollama не смогла запустить модель. Проверьте память и журнал службы.",
        }.get(exc.args[0], f"Ollama вернула ошибку HTTP {exc.args[0]}.")
        if strict:
            raise ValueError(reason) from None
        return reason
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

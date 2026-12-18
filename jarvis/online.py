"""Explicit network services. No user-controlled hosts, redirects or paid models."""

import http.client
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .safety import looks_secret, redact

ROUTER = "openrouter/free"
UA = "JarvisAI/0.10 (https://github.com/Lepridude/Jarvis_ai)"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def trusted(host, path, *, timeout, headers=None, data=None):
    if host not in {
        "openrouter.ai",
        "raw.githubusercontent.com",
        "www.google.com",
        "www.youtube.com",
        "ru.wikipedia.org",
        "alphacephei.com",
        "api.open-meteo.com",
        "geocoding-api.open-meteo.com",
    } or not path.startswith("/"):
        raise ValueError("Неизвестный адрес.")
    req = Request(
        "https://" + host + path, data=data, headers=headers or {"User-Agent": UA}
    )
    return build_opener(NoRedirect).open(req, timeout=timeout)


def request(host, path, *, payload=None, key=None):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if key:
        headers.update(
            {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        )
    try:
        with trusted(
            host,
            path,
            timeout=70 if key else 12,
            headers=headers,
            data=json.dumps(payload).encode() if payload else None,
        ) as response:
            return json.loads(response.read(1_000_000))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError(
                "Сервис отказал в доступе. Проверьте ключ и разрешения."
            ) from exc
        if exc.code == 429:
            raise ValueError(
                "Исчерпан лимит бесплатных запросов. Попробуйте позже или выберите локальную модель."
            ) from exc
        raise ValueError(f"Сервис временно недоступен (HTTP {exc.code}).") from exc
    except (
        OSError,
        http.client.HTTPException,
        json.JSONDecodeError,
        UnicodeError,
    ) as exc:
        raise ValueError("Нет ответа от онлайн-сервиса.") from exc


def complete(messages, key):
    if not isinstance(key, str) or not re.fullmatch(
        r"sk-or-[A-Za-z0-9._-]{12,240}", key
    ):
        raise ValueError(
            "В настройках укажите личный ключ OpenRouter или выберите локальную модель."
        )
    if looks_secret(messages[-1]["content"]):
        raise ValueError("Обнаружены возможные секретные данные. Запрос не отправлен.")
    clean = [{"role": m["role"], "content": redact(m["content"])} for m in messages]
    data = request(
        "openrouter.ai",
        "/api/v1/chat/completions",
        key=key,
        payload={
            "model": ROUTER,
            "messages": clean,
            "max_tokens": 800,
            "stream": False,
        },
    )
    try:
        answer = data["choices"][0]["message"]["content"]
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
    except (KeyError, IndexError, TypeError):
        pass
    raise ValueError("Бесплатная модель не вернула текст. Повторите запрос позже.")


def wiki(query):
    if not query.strip() or len(query) > 180 or looks_secret(query):
        raise ValueError("Введите короткую тему без персональных данных.")
    params = {
        "action": "query",
        "format": "json",
        "formatversion": 2,
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": 3,
        "prop": "extracts",
        "exintro": 1,
        "explaintext": 1,
        "exchars": 1100,
        "exlimit": 3,
    }
    result = request("ru.wikipedia.org", "/w/api.php?" + urlencode(params))
    try:
        pages = sorted(result["query"]["pages"], key=lambda p: p["index"])
        for page in pages:
            if page.get("extract", "").strip() and isinstance(page["pageid"], int):
                return {
                    "text": page["title"] + "\n" + page["extract"].strip()[:1100],
                    "source": "Википедия",
                    "url": "https://ru.wikipedia.org/?curid=" + str(page["pageid"]),
                }
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    raise ValueError("По этой теме статья не найдена. Уточните запрос.")

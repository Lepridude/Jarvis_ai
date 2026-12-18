"""Explicit, keyless browser commands. Only HTTP(S) addresses passed as a single argument."""

import http.client
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from . import online, tasks
from .safety import looks_secret

GOOGLE = "https://www.google.com/"
YOUTUBE = "https://www.youtube.com/"
HOME = "https://duckduckgo.com/"
CHROME = r"(?:(?:гугл|google) )?(?:хром(?:е|а)?|кроум|кром|chrome)"
FIREFOX = r"(?:firefox|фа[йе]рфокс(?:е)?|мазил[ауе])"
CHROMIUM = r"(?:chromium|хромиум(?:е)?)"
NAMED = rf"(?:{CHROME}|{CHROMIUM}|{FIREFOX})"
BROWSER = rf"(?:(?:browser|браузер(?:е|а)?)(?: {NAMED})?|{NAMED}(?: браузер| browser)?)"
YT = r"(?:ю ?ть?[ую][бп](?:е|а)?|you ?tube|youtube\.com)"
# Common Vosk spellings include «ютуб», «ютюб», «ютьюб» and «ю туб».
G = r"(?:гугл(?:е|а)?|google(?:\.com)?)"
FIND = r"(?:найди|поищи|ищи|вбей|введи|погугли|загугли|search(?: for)?|google for)"
OPEN = r"(?:открой|откроешь|открыть|включи|open|launch|start|go to|visit|запусти|зайди (?:на|в)|перейди (?:на|в))"
FILLER = re.compile(
    r"^(?:please|хорошо|ладно|давай|далее|дальше|окей|ок|пожалуйста|тогда|а теперь|теперь|ну|можешь ли ты|можешь|будь добр|а)[ ,.!?:—-]+",
    re.IGNORECASE,
)
SITES = {
    "github": ("GitHub", "https://github.com/"),
    "git hub": ("GitHub", "https://github.com/"),
    "вики": ("Википедию", "https://ru.wikipedia.org/"),
    "wikipedia": ("Wikipedia", "https://en.wikipedia.org/"),
    "гитхаб": ("GitHub", "https://github.com/"),
    "википедию": ("Википедию", "https://ru.wikipedia.org/"),
    "википедия": ("Википедию", "https://ru.wikipedia.org/"),
    "яндекс": ("Яндекс", "https://ya.ru/"),
    "рутуб": ("RuTube", "https://rutube.ru/"),
    "rutube": ("RuTube", "https://rutube.ru/"),
    "вк": ("ВКонтакте", "https://vk.com/"),
    "вконтакте": ("ВКонтакте", "https://vk.com/"),
}
BROWSERS = {
    "Chrome": (("google-chrome-stable", "google-chrome"), "com.google.Chrome"),
    "Chromium": (("chromium-browser", "chromium"), "org.chromium.Chromium"),
    "Firefox": (("firefox",), "org.mozilla.firefox"),
}


def clean(text):
    """Only for direct command matching. Do not rewrite ordinary chat messages."""
    phrase = " ".join(text.split()).strip(" ,.!?:")
    for _ in range(5):
        phrase, count = FILLER.subn("", phrase, count=1)
        if not count:
            break
    return re.sub(r"[, ]+пожалуйста$", "", phrase, flags=re.IGNORECASE)


@dataclass(frozen=True)
class Target:
    site: str
    url: str
    browser: str = ""


def browser_name(text):
    for pattern, name in (
        (CHROME, "Chrome"),
        (CHROMIUM, "Chromium"),
        (FIREFOX, "Firefox"),
    ):
        if re.search(rf"\b{pattern}\b", text, re.IGNORECASE):
            return name
    return ""


SPOKEN = {
    "ком": "com",
    "ру": "ru",
    "орг": "org",
    "нет": "net",
    "ио": "io",
    "гитхаб": "github",
    "git hub": "github",
    "гит хаб": "github",
    "ютуб": "youtube",
    "гугл": "google",
    "яндекс": "yandex",
    "мэйл": "mail",
    "майл": "mail",
    "вк": "vk",
    "телеграм": "telegram",
}


def address(text, browser=""):
    # Spoken dots only belong in a host, never rewrite a path or query.
    if re.fullmatch(r"[\w -]+ (?:точка|dot) [\w -]+", text, re.IGNORECASE):
        labels = re.split(r" (?:точка|dot) ", text.casefold())
        text = ".".join(SPOKEN.get(label, label) for label in labels)
    if not text or re.search(r"[\s\\\x00-\x1f\x7f]", text):
        return None
    explicit = re.match(r"^https?://", text, re.IGNORECASE)
    try:
        parts = urlsplit(text if explicit else "https://" + text)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.netloc.endswith(":")
        ):
            return None
        host = parts.hostname.encode("idna").decode("ascii").lower()
        port = parts.port
        if ":" in host:
            if not re.fullmatch(r"\[[a-fA-F0-9:.]+\](?::[0-9]+)?", parts.netloc):
                return None
            host = f"[{ipaddress.IPv6Address(host)}]"
        else:
            if len(host) > 253 or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")
            ):
                return None
            if re.fullmatch(r"[\d.]+", host):
                ipaddress.IPv4Address(host)
            elif (
                not explicit
                and host != "localhost"
                and (
                    "." not in host
                    or host.endswith(".desktop")
                    or not re.fullmatch(
                        r"[a-z]{2,63}|xn--[a-z0-9-]+", host.rsplit(".", 1)[-1]
                    )
                )
            ):
                return None
        if port == 0:
            return None
        authority = host + (f":{port}" if port is not None else "")
        url = urlunsplit(
            (parts.scheme, authority, parts.path or "/", parts.query, parts.fragment)
        )
        return Target(authority, quote(url, safe=":/?#[]@!$&'()*+,;=%-._~"), browser)
    except (ValueError, UnicodeError):
        return None


def destination(text, browser="", *, search=False):
    text = text.strip(' «»"')
    if not text:
        if search:
            raise ValueError(
                "Уточните, что найти. Например, «Найди в интернете новости Fedora»."
            )
        return Target("браузер", GOOGLE if browser == "Chrome" else HOME, browser)
    name = re.sub(r"^(?:сайт|страницу|website|site) ", "", text, flags=re.IGNORECASE)
    if not search and (target := address(name, browser)):
        if looks_secret(name) or re.search(
            r"(?i)[?&#](?:token|password|api_key|access_token|secret)=", name
        ):
            raise ValueError("Не открываю ссылки с ключами и паролями.")
        if name.lower() not in (
            "youtube.com",
            "www.youtube.com",
            "google.com",
            "www.google.com",
        ):
            return target
    if len(text) > 350 or looks_secret(text):
        raise ValueError("Введите запрос до 350 символов без паролей и ключей.")
    if re.fullmatch(rf"(?:www\.)?{YT}", name, re.IGNORECASE):
        return Target("YouTube", YOUTUBE, browser)
    if re.fullmatch(rf"(?:www\.)?{G}", name, re.IGNORECASE):
        return Target("Google", GOOGLE, browser)
    site = SITES.get(name.casefold())
    if site:
        return Target(*site, browser)
    if not search:
        # An explicit request by site name is not an invitation to guess a domain.
        if (
            name != text
            and re.fullmatch(r"[\w -]{2,100}", name)
            and not re.search(r"\b(?:точка|dot)\b", name, re.IGNORECASE)
        ):
            return Target(
                "поиск сайта в Google",
                GOOGLE + "search?" + urlencode({"q": name}),
                browser,
            )
        return None
    if (
        re.match(r"^(?:[a-z]+://|javascript:|data:|file:)", text, re.IGNORECASE)
        and address(text) is None
    ):
        raise ValueError(
            "Введите поисковый запрос без учётных данных и специальных ссылок."
        )
    match = re.fullmatch(
        rf"(?:(?:видео )?(?:на |в )?{YT}(?: по запросу| for)?[ ,:]+(.+)|(.+?) (?:в |на ){YT})",
        text,
        re.IGNORECASE,
    )
    if match:
        query = match[1] or match[2]
        return Target(
            "поиск на YouTube",
            YOUTUBE + "results?" + urlencode({"search_query": query}),
            browser,
        )
    query = re.sub(
        rf"^(?:в (?:интернете|сети|{G}|поиске)|в поисковике)[ ,:]+",
        "",
        text,
        flags=re.IGNORECASE,
    )
    return Target("поиск Google", GOOGLE + "search?" + urlencode({"q": query}), browser)


def parse(phrase):
    """Only act on a direct request or an explicit HTTP(S) URL."""
    if any(ord(c) < 32 for c in phrase):
        return None
    raw = phrase.strip()
    if re.match(r"^https?://", raw, re.IGNORECASE):
        target = destination(raw)
        if not target:
            raise ValueError(
                "Проверьте адрес. Поддерживаются ссылки HTTP и HTTPS без логина и пароля."
            )
        return target
    phrase = clean(phrase)
    if re.search(r"(?:https?://|[\w-]+\.[\w-]{2,}[/#?])\S*$", raw, re.IGNORECASE):
        # Treat terminal punctuation as literal URL data.
        phrase = raw
        for _ in range(5):
            phrase = FILLER.sub("", phrase, count=1)
    phrase = re.sub(
        r"^(?:режим )?пилот[ ,:]+(?=открой |запусти )", "", phrase, flags=re.IGNORECASE
    )
    prefix = re.fullmatch(
        rf"(?:в|in) ({BROWSER})[, ]+({OPEN}|{FIND}) (.+)", phrase, re.IGNORECASE
    )
    if prefix:
        return destination(
            prefix[3],
            browser_name(prefix[1]),
            search=bool(re.fullmatch(FIND, prefix[2], re.IGNORECASE)),
        )
    if re.fullmatch(
        rf"{FIND} (?:мне )?(?:в интернете|в сети|в {G}|на {YT}|в {YT})",
        phrase,
        re.IGNORECASE,
    ):
        raise ValueError(
            "Уточните, что найти. Например, «Найди на Ютубе уроки Python»."
        )
    match = re.fullmatch(
        rf"{OPEN} (?:мне )?(?:в )?({BROWSER})(?:[ ,:]+(.+))?", phrase, re.IGNORECASE
    )
    if match:
        browser = browser_name(match[1])
        tail = match[2] or ""
        if re.search(r" (?:выполни|удали|выключи|запусти) ", phrase, re.IGNORECASE):
            return None
        action = re.fullmatch(
            rf"(?:и затем |и |затем |and |then )?({FIND}|{OPEN}) (.+)",
            tail,
            re.IGNORECASE,
        )
        if action:
            if action[1].casefold() in ("вбей", "введи") and (
                site := destination(action[2], browser)
            ):
                return site
            return destination(
                action[2],
                browser,
                search=bool(re.fullmatch(FIND, action[1], re.IGNORECASE)),
            )
        return destination(tail, browser)
    match = re.fullmatch(
        rf"{OPEN} (?:мне )?(.+?)(?: (?:через|в|in|using) ({BROWSER}))?",
        phrase,
        re.IGNORECASE,
    )
    if match:
        target = match[1]
        browser = browser_name(match[2] or "")
        yt = re.fullmatch(
            rf"{YT}[ ,]+(?:и |затем |and |then )?{FIND} (.+)", target, re.IGNORECASE
        )
        return destination(
            "на ютубе " + yt[1] if yt else target, browser, search=bool(yt)
        )
    match = re.fullmatch(
        rf"{FIND} (?:мне )?(.+?) (?:в|через|in) ({BROWSER})", phrase, re.IGNORECASE
    )
    if match:
        return destination(match[1], browser_name(match[2]), search=True)
    match = re.fullmatch(
        rf"{FIND} (?:мне )?(?:в|через|in) ({BROWSER})[ ,:]+(.+)", phrase, re.IGNORECASE
    )
    if match:
        return destination(match[2], browser_name(match[1]), search=True)
    match = re.fullmatch(
        rf"{FIND} (?:мне )?((?:в интернете|в сети|в {G}|на {YT}|в {YT})[ ,:]+.+)",
        phrase,
        re.IGNORECASE,
    )
    if match:
        return destination(match[1], search=True)
    match = re.fullmatch(
        rf"{FIND} (.+?) (?:в интернете|в {G}|на {YT})", phrase, re.IGNORECASE
    )
    if match:
        return destination(
            phrase.split(" ", 1)[1]
            if re.search(rf"на {YT}$", phrase, re.IGNORECASE)
            else match[1],
            search=True,
        )
    match = re.fullmatch(
        r"(погугли|загугли|вбей|search(?: for)?) (.+)", phrase, re.IGNORECASE
    )
    if match:
        return destination(match[2], search=match[1].lower() != "вбей")
    return None


def candidates(preferred):
    if not preferred:
        return
    mac = {"Chrome": "Google Chrome", "Firefox": "Firefox", "Chromium": "Chromium"}
    if sys.platform == "darwin":
        yield preferred, ["/usr/bin/open", "-a", mac[preferred]]
    elif sys.platform == "win32":
        relative = {
            "Chrome": r"Google\Chrome\Application\chrome.exe",
            "Chromium": r"Chromium\Application\chrome.exe",
            "Firefox": r"Mozilla Firefox\firefox.exe",
        }[preferred]
        for root in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(root):
                path = os.path.join(os.environ[root], relative)
                if os.path.isfile(path):
                    yield preferred, [path]
    else:
        names = [preferred]
        if preferred == "Chrome":
            names.append("Chromium")
        for name in names:
            binaries, app = BROWSERS[name]
            for binary in binaries:
                if path := shutil.which(binary):
                    yield name, [path]
            if flatpak := shutil.which("flatpak"):
                try:
                    if (
                        subprocess.run(
                            [flatpak, "info", app],
                            timeout=3,
                            capture_output=True,
                            check=False,
                        ).returncode
                        == 0
                    ):
                        yield name, [flatpak, "run", app]
                except (OSError, subprocess.TimeoutExpired):
                    continue


def start(argv, url):
    tasks.checkpoint()
    try:
        proc = subprocess.Popen(
            [*argv, url],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return proc.wait(timeout=0.55) == 0
    except subprocess.TimeoutExpired:
        threading.Thread(target=proc.wait, daemon=True).start()
        return True
    except OSError:
        return False


def launch(target):
    for name, args in candidates(target.browser):
        if start(args, target.url):
            return name
    if sys.platform.startswith("linux"):
        if (path := shutil.which("xdg-open")) and start([path], target.url):
            return "по умолчанию"
    else:
        tasks.checkpoint()
        if webbrowser.open(target.url, new=2):
            return "по умолчанию"
    return ""


def navigate(target):
    name = launch(target)
    if not name:
        answer = "Не удалось запустить браузер. Проверьте браузер по умолчанию или скопируйте адрес."
    else:
        location = "в браузере по умолчанию" if name == "по умолчанию" else "в " + name
        answer = (
            f"Открываю {target.site} {location}."
            if target.site != "браузер"
            else f"Запускаю браузер {name}."
        )
        if target.browser and name != target.browser:
            answer = f"{target.browser} недоступен. " + answer
    return {"text": answer, "source": "Браузер", "url": target.url, "private": True}


def check_one(host):
    try:
        with online.trusted(host, "/", timeout=5) as response:
            return f"есть ответ (HTTP {response.status})"
    except HTTPError as exc:
        exc.close()
        return (
            f"перенаправление (HTTP {exc.code})"
            if 300 <= exc.code < 400
            else f"ошибка HTTP {exc.code}"
        )
    except (OSError, http.client.HTTPException):
        return "нет ответа по HTTPS"


def connection():
    hosts = {
        "Google": "www.google.com",
        "YouTube": "www.youtube.com",
        "Википедия": "ru.wikipedia.org",
    }
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = pool.map(check_one, hosts.values())
        return "\n".join(f"{site} — {status}" for site, status in zip(hosts, results))

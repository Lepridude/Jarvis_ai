"""Explicit, keyless browser commands. Only fixed HTTPS destinations and argv."""

import http.client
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
from urllib.parse import urlencode

from . import online
from .safety import looks_secret

GOOGLE = "https://www.google.com/"
YOUTUBE = "https://www.youtube.com/"
HOME = "https://duckduckgo.com/"
CHROME = r"(?:(?:гугл|google) )?(?:хром(?:е|а)?|chrome)"
FIREFOX = r"(?:firefox|фа[йе]рфокс(?:е)?|мазил[ауе])"
CHROMIUM = r"(?:chromium|хромиум(?:е)?)"
NAMED = rf"(?:{CHROME}|{CHROMIUM}|{FIREFOX})"
BROWSER = rf"(?:браузер(?:е|а)?(?: {NAMED})?|{NAMED}(?: браузер)?)"
YT = r"(?:ю ?ть?[ую][бп](?:е|а)?|you ?tube|youtube\.com)"
# Common Vosk spellings include «ютуб», «ютюб», «ютьюб» and «ю туб».
G = r"(?:гугл(?:е|а)?|google(?:\.com)?)"
FIND = r"(?:найди|поищи|ищи|вбей|введи|погугли|загугли)"
OPEN = r"(?:открой|откроешь|открыть|запусти|зайди (?:на|в)|перейди (?:на|в))"
FILLER = re.compile(
    r"^(?:хорошо|ладно|давай|далее|дальше|окей|ок|пожалуйста|тогда|а теперь|теперь|ну|можешь ли ты|можешь|будь добр|а)[ ,.!?:—-]+",
    re.IGNORECASE,
)
SITES = {
    "github": ("GitHub", "https://github.com/"),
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


def destination(text, browser="", *, search=False):
    text = text.strip(' ,.:!?«»"')
    if not text:
        if search:
            raise ValueError(
                "Уточните, что найти. Например, «Найди в интернете новости Fedora»."
            )
        return Target("браузер", GOOGLE if browser == "Chrome" else HOME, browser)
    if len(text) > 350 or looks_secret(text):
        raise ValueError("Введите запрос до 350 символов без паролей и ключей.")
    if re.fullmatch(rf"(?:сайт )?(?:www\.)?{YT}", text, re.IGNORECASE):
        return Target("YouTube", YOUTUBE, browser)
    if re.fullmatch(rf"(?:сайт )?(?:www\.)?{G}", text, re.IGNORECASE):
        return Target("Google", GOOGLE, browser)
    site = SITES.get(text.lower().removeprefix("сайт "))
    if site:
        return Target(*site, browser)
    if not search:
        return None
    match = re.fullmatch(
        rf"(?:(?:видео )?(?:на |в )?{YT}(?: по запросу)?[ ,:]+(.+)|(.+?) (?:в |на ){YT})",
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
    """Keep opening a known site distinct from searching for arbitrary terms."""
    phrase = clean(phrase)
    phrase = re.sub(
        r"^(?:режим )?пилот[ ,:]+(?=открой |запусти )", "", phrase, flags=re.IGNORECASE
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
            rf"(?:и затем |и |затем )?({FIND}|открой|перейди на|зайди на) (.+)",
            tail,
            re.IGNORECASE,
        )
        if action:
            return destination(
                action[2],
                browser,
                search=bool(re.fullmatch(FIND, action[1], re.IGNORECASE)),
            )
        return destination(tail, browser)
    match = re.fullmatch(
        rf"{OPEN} (?:мне )?(.+?)(?: (?:через|в) ({BROWSER}))?", phrase, re.IGNORECASE
    )
    if match:
        target = match[1]
        browser = browser_name(match[2] or "")
        yt = re.fullmatch(rf"{YT}[ ,]+(?:и |затем )?{FIND} (.+)", target, re.IGNORECASE)
        return destination(
            "на ютубе " + yt[1] if yt else target, browser, search=bool(yt)
        )
    match = re.fullmatch(
        rf"{FIND} (?:мне )?(.+?) (?:в|через) ({BROWSER})", phrase, re.IGNORECASE
    )
    if match:
        return destination(match[1], browser_name(match[2]), search=True)
    match = re.fullmatch(
        rf"{FIND} (?:мне )?(?:в|через) ({BROWSER})[ ,:]+(.+)", phrase, re.IGNORECASE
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
    match = re.fullmatch(r"(погугли|загугли|вбей) (.+)", phrase, re.IGNORECASE)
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
    elif webbrowser.open(target.url, new=2):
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

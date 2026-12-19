"""Local application discovery and explicit voice commands for Linux and macOS."""

import configparser
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from . import linux, macapps, pilot, tasks, web
from .safety import looks_secret

BRIDGE = Path(__file__).with_name("gnome_bridge.py")
NAMES = {
    "google-chrome google-chrome-stable chrome": "хром|гугл хром|кроум|кром|google chrome|chrome",
    "chromium chromium-browser": "хромиум|chromium",
    "firefox firefox-esr": "фаерфокс|файрфокс|мазилу|firefox",
    "org.gnome.TextEditor gnome-text-editor kate kwrite gedit mousepad xed": "editor|text editor|редактор|текстовый редактор|блокнот",
    "org.gnome.Calculator gnome-calculator kcalc kalk": "calculator|калькулятор|кальк",
    "org.gnome.Nautilus dolphin thunar nemo": "files|file manager|файлы|файловый менеджер|проводник|домашнюю папку",
    "org.telegram.desktop telegramdesktop telegram telegram-desktop": "телега|телегу|телеграм|телеграмм|телеграм десктоп|тг|telegram",
    "discord": "дискорд|дис корд",
    "vesktop": "весктоп",
    "steam": "стим|стем|стима|стим клиент",
    "spotify": "спотифай|споти фай",
    "code com.visualstudio.code code-oss": "vs code|вс код|ви эс код|висуал студио код|вижуал студио код|визуал студио код|visual studio code",
    "codium": "вс кодиум",
    "obsstudio obs": "обс|о би эс|обс студио|obs",
    "org.gnome.Ptyxis org.gnome.Console konsole gnome-terminal kitty alacritty": "terminal|терминал|консоль",
    "org.gnome.Settings systemsettings gnome-control-center": "settings|настройки|настройки системы|параметры системы",
    "org.gnome.Software plasma-discover": "магазин приложений|центр приложений",
    "org.gnome.SystemMonitor plasma-systemmonitor": "диспетчер задач|системный монитор",
    "libreoffice-writer": "ворд|либре офис райтер|writer",
    "libreoffice-calc": "эксель|таблицы|либре офис кальк",
    "libreoffice-startcenter org.libreoffice.LibreOffice": "либре офис|либреофис|libreoffice",
    "vlc": "влс|ви эл си",
    "gimp": "гимп",
    "krita": "крита",
    "blender": "блендер",
    "thunderbird": "почта|тандерберд",
    "yandex-browser yandex_browser browser.yandex.ru": "яндекс браузер",
    "brave-browser brave": "брейв|брэйв",
    "zoom": "зум",
    "whatsapp": "ватсап|вотсап",
}
LIST = {
    "list apps",
    "show apps",
    "show applications",
    "list applications",
    "приложения",
    "мои приложения",
    "покажи приложения",
    "покажи установленные приложения",
    "покажи установленные программы",
    "список программ",
    "что установлено",
    "какие программы ты видишь",
    "какие программы ты можешь открыть",
    "список приложений",
    "какие программы установлены",
    "какие приложения установлены",
    "какие приложения ты можешь открыть",
    "покажи программы",
    "открой приложения",
    "открой список приложений",
    "какие приложения есть",
    "что ты можешь открыть",
}
OPEN = re.compile(
    r"^(?:открой|откроешь|открыть|запусти|запустишь|запустить|включи)[ ,]+(?:мне )?(?:пожалуйста[ ,]+)?(?:(?:программу|приложение) )?(.+)$",
    re.IGNORECASE,
)
ACTION = re.compile(
    r"(.+?)\s*,?\s+(?:и затем|и|затем|потом) (вставь|напечатай|напиши|найди|составь) (.+)",
    re.IGNORECASE,
)


def call(op, **data):
    tasks.checkpoint()
    env = os.environ.copy()
    folders = (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    folders.extend(
        [
            str(Path.home() / ".local/share/flatpak/exports/share"),
            "/var/lib/flatpak/exports/share",
        ]
    )
    env["XDG_DATA_DIRS"] = ":".join(dict.fromkeys(folders))
    try:
        tasks.checkpoint()
        proc = subprocess.run(
            ["/usr/bin/python3", "-I", str(BRIDGE)],
            input=json.dumps({"op": op, **data}),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=7,
            check=True,
            env=env,
        )
        return json.loads(proc.stdout)
    except tasks.Cancelled:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Нет ответа рабочего стола. Проверьте сеанс Linux и зависимости командой jarvis-ai --diagnose."
        ) from exc


def catalog():
    if sys.platform == "darwin":
        return macapps.catalog()
    if not sys.platform.startswith("linux"):
        return []
    try:
        apps = call("menu")
        available = True
    except tasks.Cancelled:
        raise
    except ValueError:
        apps = []
        available = False
    # Flatpak export directories can be missing from the session environment.
    if binary := shutil.which("flatpak"):
        try:
            listing = subprocess.run(
                [binary, "list", "--app", "--columns=application,name"],
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            )
            for line in listing.stdout.splitlines():
                key, _, name = line.partition("\t")
                if (
                    not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]+", key)
                    or not name
                    or any(a["id"] == key + ".desktop" for a in apps)
                ):
                    continue
                apps.append(
                    {
                        "id": key + ".desktop",
                        "name": name,
                        "base": name,
                        "flatpak": True,
                        "flatID": key,
                    }
                )
        except (OSError, UnicodeError, subprocess.SubprocessError):
            pass
    for binary, name, alias in (
        ("steam", "Steam", "стим"),
        ("discord", "Discord", "дискорд"),
        ("telegram-desktop", "Telegram Desktop", "телеграм"),
        ("code", "Visual Studio Code", "ви эс код"),
        ("spotify", "Spotify", "спотифай"),
        ("obs", "OBS Studio", "обс"),
        ("firefox", "Firefox", "Firefox"),
        ("google-chrome-stable", "Google Chrome", "Google Chrome"),
        ("gnome-text-editor", "Text Editor", "редактор"),
        ("kate", "Kate", "Kate"),
        ("gnome-calculator", "Calculator", "калькулятор"),
        ("ptyxis", "Ptyxis", "терминал"),
        ("konsole", "Konsole", "Konsole"),
    ):
        if (path := shutil.which(binary)) and not match(alias, apps):
            apps.append(
                {
                    "id": binary + ".desktop",
                    "name": name,
                    "base": name,
                    "flatpak": False,
                    "bin": path,
                }
            )
    if not available and not apps:
        raise ValueError(
            "Не удалось прочитать меню Fedora. Запустите jarvis-ai --diagnose."
        )
    binaries = Counter(binary_name(a) for a in apps if not a["flatpak"])
    for app in apps:
        if not app["flatpak"] and binaries[binary_name(app)] > 1:
            app["shared_binary"] = True
    return sorted(apps, key=lambda item: item["name"].casefold())


def binary_name(app):
    return app.get("binary") or Path(app.get("bin", "")).name


_cache_lock = threading.Lock()
_preview = None


def menu_stamp():
    # Desktop files can change in place without a directory timestamp change.
    folders = [
        Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share"),
        Path.home() / ".local/share/flatpak/exports/share",
        Path("/var/lib/flatpak/exports/share"),
    ]
    folders.extend(
        Path(d)
        for d in (os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(
            ":"
        )
        if d
    )
    stamp = [os.getenv(k) for k in ("PATH", "LANG", "XDG_CURRENT_DESKTOP")]
    for root in dict.fromkeys(folders):
        stamp.append(str(root))
        try:
            for entry in sorted((root / "applications").glob("*.desktop")):
                st = entry.stat()
                stamp.append((entry.name, st.st_mtime_ns, st.st_size))
        except OSError:
            stamp.append(None)
    return stamp


def preview():
    """Short-lived cache for menu display only. Never authorize a launch from it."""
    global _preview
    with _cache_lock:
        stamp = menu_stamp()
        if not _preview or _preview[0] != stamp or time.monotonic() >= _preview[1]:
            _preview = stamp, time.monotonic() + 20, catalog()
        return _preview[2]


def start(app):
    tasks.checkpoint()
    if sys.platform == "darwin":
        return macapps.start(app)
    if "bin" not in app and "flatID" not in app:
        return call("launch", id=app["id"])
    args = [app["bin"]] if "bin" in app else ["flatpak", "run", app["flatID"]]
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return proc.wait(timeout=0.5) == 0
    except subprocess.TimeoutExpired:
        threading.Thread(target=proc.wait, daemon=True).start()
        return True
    except OSError:
        return False


def aliases(app):
    if sys.platform == "darwin":
        return app["aliases"]
    return [
        alias
        for group, words in NAMES.items()
        if any(normal(token) in ids(app) for token in group.split())
        for alias in words.split("|")
    ]


def ids(app):
    stem = app["id"].removesuffix(".desktop")
    return {normal(stem), normal(stem.split(".")[-1])}


def normal(name):
    return re.sub(r"[ ._–-]+", "", name.casefold().replace("ё", "е"))


def match(query, apps):
    key = normal(query)
    if not key:
        return []

    if sys.platform == "darwin":
        return [
            app
            for app in apps
            if any(
                key == normal(word)
                for word in (app["name"], app["base"], *app["aliases"])
            )
        ]
    if selected := [a for a in apps if query.casefold() == a["id"].casefold()]:
        return selected
    exact = [
        a
        for a in apps
        if key in {normal(a[k]) for k in ("name", "base", "id")} or key in ids(a)
    ]
    if exact:
        return exact
    for group, aliases in NAMES.items():
        if key in map(normal, aliases.split("|")):
            choices = group.split()
            if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
                choices.sort(key=lambda s: s.startswith("org.gnome"))
            for token in choices:
                matches = [a for a in apps if normal(token) in ids(a)]
                if matches:
                    return matches
    return []


class Launch(NamedTuple):
    ok: bool
    text: str
    choices: tuple = ()
    app: dict | None = None


def option(app):
    return {field: app[field] for field in ("id", "name", "flatpak")}


def launch(app):
    tasks.checkpoint("Запускаю программу")
    if start(app):
        return Launch(True, "Передал запрос на запуск — " + app["name"] + ".", app=app)
    return Launch(False, "Приложение не запустилось. Обновите список в «Пилоте».")


def resolve_choice(choice, apps=None):
    """Resolve a click against the current menu, never as a new voice command."""
    if not isinstance(choice, dict) or type(choice.get("flatpak")) is not bool:
        raise ValueError("Выберите приложение из меню.")
    if apps is None:
        apps = catalog()
    matches = [app for app in apps if app["id"] == choice.get("id")]
    if sys.platform == "darwin":
        # Xcode and other apps may have several named versions with one bundle ID.
        matches = [app for app in matches if option(app) == choice]
    if len(matches) != 1 or option(matches[0]) != choice:
        raise ValueError("Меню изменилось. Выберите приложение заново.")
    return matches[0]


def select_app(choice):
    return launch(resolve_choice(choice)).text


def process_identity(pid):
    """Corroborate AT-SPI / X11 window ownership without reading command lines."""
    root = Path("/proc") / str(pid)
    try:
        if root.stat().st_uid != os.getuid():
            return None, None
        binary = (root / "exe").readlink().name
    except OSError:
        return None, None
    try:
        info = configparser.ConfigParser(interpolation=None)
        with (root / "root/.flatpak-info").open(encoding="utf8") as stream:
            info.read_file(stream)
        return binary, info.get("Application", "name")
    except FileNotFoundError:
        return binary, ""
    except (OSError, UnicodeError, configparser.Error):
        return binary, None


def window_match(app, frame):
    """True for confirmed identity, None for a label-only match, False for conflict."""
    key = frame.get("key", [])
    identifier = app["id"].removesuffix(".desktop")
    desktop = frame.get("desktop_id")
    if desktop and desktop != identifier:
        return False
    binary = binary_name(app)
    if binary in {
        "env",
        "flatpak",
        "python",
        "python3",
        "java",
        "sh",
        "bash",
        "electron",
        "wine",
        "node",
        "snap",
        "perl",
        "ruby",
    }:
        binary = ""
    labels = {
        normal(v) for v in (app["name"], app.get("base"), identifier, binary) if v
    }
    similar = normal(frame["app"]) in labels
    if len(key) < 3 or type(key[0]) is not int or key[0] <= 0 or not key[2]:
        return None if similar else False
    exe, flatpak = process_identity(key[0])
    if flatpak:
        expected = app.get("flatpak_id") or app.get("flatID") or identifier
        return bool(app.get("flatpak") and flatpak == expected)
    if flatpak == "" and app.get("flatpak"):
        return False
    if not app.get("flatpak") and flatpak == "":
        if binary and exe and exe != binary:
            return False
        if desktop == identifier or (
            binary and exe == binary and similar and not app.get("shared_binary")
        ):
            return True
    return None if similar else False


def wait_window(app):
    """Never confirm a window solely by its translated label."""
    from . import running

    tasks.checkpoint("Жду окно приложения")
    if sys.platform == "darwin" and "path" in app:
        return macapps.wait_window(app)
    end = time.monotonic() + 3
    for _ in range(12):
        tasks.checkpoint()
        try:
            windows = running.frames()
        except tasks.Cancelled:
            raise
        except ValueError:
            return False
        tasks.checkpoint()
        uncertain = False
        for frame in windows:
            match = window_match(app, frame)
            if match:
                return True
            uncertain |= match is None
        if time.monotonic() >= end:
            break
        tasks.pause(0.18)
    return None if uncertain else False


def confirm_window(app, review):
    match = wait_window(app)
    if match is None and review:
        tasks.checkpoint()
        return review.confirm(
            f"Вижу похожее окно, но не могу проверить приложение «{app['name']}» ({app['id']}). Это нужное окно?",
            "Да, подтверждаю",
        )
    return bool(match)


def open_app(query):
    if len(query) > 120 or looks_secret(query) or any(c in query for c in "/\\;$|<>\n"):
        return Launch(False, "Укажите только название приложения из меню.")
    try:
        apps = catalog()
    except ValueError:
        apps = None
    tasks.checkpoint()
    choices = match(query, apps or [])
    if len(choices) > 1:
        return Launch(
            False,
            "Нашёл несколько приложений. Какое открыть?"
            if len(choices) <= 5
            else "Нашёл несколько приложений. Уточните название в «Пилот → Приложения».",
            tuple(option(app) for app in choices) if len(choices) <= 5 else (),
        )
    if choices:
        return launch(choices[0])
    name = query.lower()
    telegram = ("телеграм", "телеграмм", "telegram", "телегу", "телега", "тг")
    if sys.platform.startswith("linux") and (name in linux.APPS or name in telegram):
        if name in ("телегу", "телега", "тг"):
            name = "телеграм"
        tasks.checkpoint()
        answer = linux.desktop("открой " + name)
        return Launch(answer.startswith("Открываю"), answer)
    if apps is None:
        return Launch(
            False, "Меню приложений недоступно. Запустите jarvis-ai --diagnose."
        )
    close = difflib.get_close_matches(
        normal(query), [normal(a["name"]) for a in apps], n=3, cutoff=0.6
    )
    hints = [a for a in apps if normal(a["name"]) in close][:3]
    if hints:
        names = ", ".join(dict.fromkeys(a["name"] for a in hints))
        return Launch(
            False,
            f"Точного совпадения нет. Возможно, вы имели в виду {names}?",
            tuple(option(app) for app in hints),
        )
    return Launch(
        False, "Не нашёл программу в меню. Выберите её в «Пилот → Приложения»."
    )


def handle(said, review, model, key):
    mac = sys.platform == "darwin"
    if not mac and not sys.platform.startswith("linux"):
        return None
    said = re.sub(
        r"^(?:please[ ,]+)?(?:open|launch|start)(?: the)?(?: app| application)? ",
        "открой ",
        said,
        flags=re.IGNORECASE,
    )
    said = re.sub(
        r"^(?:please[ ,]+)?(?:paste|type)(?: text)? ",
        "вставь ",
        said,
        flags=re.IGNORECASE,
    )
    said = re.sub(
        r"^(?:please[ ,]+)?find in (?:the )?window ",
        "найди в окне ",
        said,
        flags=re.IGNORECASE,
    )
    if said.casefold().startswith("открой "):
        said = re.sub(
            r" and (?:paste|type) ", " и вставь ", said, count=1, flags=re.IGNORECASE
        )
    command = web.clean(said)
    # Punctuation and consecutive spaces in a literal insertion are significant.
    if re.search(r"\b(?:вставь|напечатай|напиши)\s+", said, re.IGNORECASE):
        command = said.strip()
        for _ in range(5):
            command = web.FILLER.sub("", command, count=1)
    phrase = re.sub(r"^(?:режим )?пилот[ ,:]+", "", command, flags=re.IGNORECASE)

    def answer(text):
        return {"source": "Приложения", "private": True, "text": text}

    from . import running, updates

    if mac and phrase.casefold() in running.LIST:
        names = sorted({name for _, name in macapps.running().values()})
        return answer(
            "Запущены — " + ", ".join(names) if names else "Нет видимых приложений."
        )
    if not mac and phrase.casefold() in (
        "обнови приложения",
        "обнови программы",
        "открой центр обновлений",
        "проверь обновления программ",
    ):
        return answer(updates.system_updates())
    if not mac and (steps := pilot.direct(phrase)):
        if review is None:
            return answer(
                "Для выбора элемента и подтверждения откройте приложение Джарвис."
            )
        return answer(review.submit(phrase, steps))
    if not mac and (result := running.handle(phrase, review)):
        return answer(result)
    if phrase.lower() in LIST:
        apps = catalog()
        return answer(
            f"В меню программ — {len(apps)}. "
            + ", ".join(item["name"] for item in apps[:30])
            + ". Полный список в разделе «Пилот → Приложения»."
        )
    if len(linux.legacy_steps(phrase.lower())) > 1:
        return answer(linux.sequence(phrase.lower(), review))
    launch = OPEN.fullmatch(phrase)
    task = None
    if phrase.lower() in linux.SOUND or phrase.lower() in linux.MEDIA:
        if mac:
            return None
        if phrase != command and review:
            return answer(linux.sequence(phrase.lower(), review))
        return answer(linux.desktop(phrase.lower()))
    if launch:
        name = launch[1]
        if mac and name.casefold() == "домашнюю папку":
            return None
        if action := ACTION.fullmatch(name):
            name, verb, body = action.groups()
            verb = {"напечатай": "вставь", "напиши": "вставь"}.get(
                verb.lower(), verb.lower()
            )
            task = verb + " " + body
        else:
            result = open_app(name)
            if result.app and phrase != command:
                if confirm_window(result.app, review):
                    return answer(f"Окно «{result.app['name']}» доступно.")
                return answer(result.text + " Появление окна не подтверждено.")
            response = answer(result.text)
            if result.choices:
                response["appChoices"] = result.choices
            return response
    elif phrase.lower() in pilot.ALIASES or re.fullmatch(
        r"(?:вставь|напечатай|найди в окне) .+", phrase, re.IGNORECASE
    ):
        task = re.sub(
            r"^(?:вставь в окно|напечатай) ", "вставь ", phrase, flags=re.IGNORECASE
        )
    if not task:
        return None
    if review is None:
        return answer(
            "Управление полями и окнами доступно в приложении Джарвис. Запустите jarvis-ai."
        )
    steps = pilot.plan(task, model, key)
    tasks.checkpoint()
    if launch:
        result = open_app(name)
        if not result.ok:
            if result.choices:
                return answer(
                    "Сначала выберите программу в «Пилот → Приложения», "
                    "затем повторите действие в открытом окне."
                )
            return answer(result.text)
        if result.app:
            if not confirm_window(result.app, review):
                return answer(
                    result.text
                    + " Не вижу нужного окна. Вставка или поиск остановлены."
                )
            tasks.completed("Окно приложения доступно.")
        elif not review.confirm(
            result.text + " Окно нужной программы появилось?", "Да, продолжить"
        ):
            return answer("Открытие окна не подтверждено.")
        tasks.checkpoint()
    return answer(review.submit(phrase, steps))

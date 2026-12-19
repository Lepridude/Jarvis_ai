"""macOS application bundles from local installation folders and Launch Services."""

import os
import plistlib
import re
import subprocess
import threading
import time
from pathlib import Path
from xml.parsers.expat import ExpatError

from . import tasks, windows

# Match against bundle names or identifiers only. Ambiguous names need a click.
ALIASES = {
    "com.apple.calculator": "калькулятор|кальк",
    "com.apple.textedit": "редактор|текстовый редактор|блокнот|текст эдит|editor|text editor",
    "com.apple.finder": "файлы|файндер|проводник|файловый менеджер|files",
    "com.apple.safari": "сафари",
    "com.apple.notes": "заметки|ноутс",
    "com.apple.mail": "почта|почту",
    "com.apple.calendar": "календарь",
    "com.apple.ical": "календарь|calendar",
    "com.apple.systempreferences": "настройки|настройки системы|системные настройки|system settings",
    "com.apple.terminal": "терминал|консоль",
    "com.apple.dt.xcode": "икскод|икс код|экс код|икс коуд",
    "com.apple.music": "музыка|музыку",
    "com.apple.photos": "фото|фотографии",
    "com.apple.preview": "просмотр",
    "com.apple.mobilesms": "сообщения|messages",
    "com.apple.reminders": "напоминания",
    "com.apple.appstore": "ап стор|эп стор|магазин приложений",
    "com.apple.quicktimeplayerx": "квик тайм|quicktime",
    "com.apple.activitymonitor": "мониторинг системы|диспетчер задач",
    "com.google.chrome": "хром|гугл хром|chrome|кром",
    "org.mozilla.firefox": "мазила|мазилу|фаерфокс|файрфокс",
    "com.microsoft.vscode": "vs code|вс код|ви эс код|код|visual studio code",
    "com.microsoft.word": "ворд|word",
    "com.microsoft.excel": "эксель|excel",
    "com.microsoft.powerpoint": "презентации|powerpoint",
    "org.telegram.desktop": "телега|телегу|телеграм|телеграмм|тг|telegram",
    "ru.keepcoder.telegram": "телега|телегу|телеграм|телеграмм|тг|telegram",
    "com.tdesktop.telegram": "телега|телегу|телеграм|телеграмм|тг|telegram",
    "com.hnc.discord": "дискорд|дис корд",
    "com.spotify.client": "спотифай|споти фай",
    "net.whatsapp.whatsapp": "ватсап|вотсап",
    "com.valvesoftware.steam": "стим",
    "us.zoom.xos": "зум",
    "com.tinyspeck.slackmacgap": "слак|слэк",
    "com.figma.desktop": "фигма|фигму",
}
_lock = threading.Lock()
_cache = None


def roots():
    return (
        Path("/Applications"),
        Path("/System/Applications"),
        Path.home() / "Applications",
    )


def bundles():
    # Bound traversal and never descend into an app's internal helper bundles.
    for root in roots():
        for directory in (root, *subfolders(root)):
            try:
                for path in directory.iterdir():
                    if path.suffix.casefold() == ".app" and not path.is_symlink():
                        yield path
            except OSError:
                continue
    yield Path("/System/Library/CoreServices/Finder.app")


def subfolders(root):
    try:
        for folder in root.iterdir():
            if (
                not folder.name.startswith(".")
                and not folder.suffix
                and not folder.is_symlink()
                and folder.is_dir()
            ):
                yield folder
    except OSError:
        return


def read_bundle(path):
    try:
        if path.is_symlink() or not path.is_dir():
            return None
        with (path / "Contents/Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        if not isinstance(info, dict) or info.get("CFBundlePackageType") != "APPL":
            return None
        identifier = info.get("CFBundleIdentifier")
        if not isinstance(identifier, str) or not re.fullmatch(
            r"[a-zA-Z0-9._-]{1,240}", identifier
        ):
            return None
        if identifier in (
            "io.github.lepridude.jarvis",
            "io.github.lepridude.jarvis.dev",
        ):
            return None
        name = path.stem
        if not name or not name.isprintable():
            return None
        base = info.get("CFBundleDisplayName") or info.get("CFBundleName")
        if not isinstance(base, str) or not base.isprintable() or "$(" in base:
            base = name
        aliases = ALIASES.get(identifier.casefold())
        return {
            "name": name,
            "base": base,
            "id": identifier,
            "path": path,
            "flatpak": False,
            "aliases": aliases.split("|") if aliases else [],
        }
    except (
        OSError,
        ExpatError,
        ValueError,
        TypeError,
        plistlib.InvalidFileException,
        OverflowError,
    ):
        return None


def catalog():
    global _cache
    with _lock:
        if _cache and time.monotonic() < _cache[0]:
            return _cache[1]
        rows = []
        for path in bundles():
            tasks.checkpoint()
            if app := read_bundle(path):
                rows.append(app)
        rows.sort(key=lambda app: app["name"].casefold())
        _cache = time.monotonic() + 15, rows
        return rows


def start(app):
    # The caller only passes catalog entries. Never execute a client-supplied path.
    path = app["path"]
    if path.parent.is_symlink() or read_bundle(path) != app:
        raise ValueError("Приложение изменилось. Обновите список программ.")
    tasks.checkpoint()
    try:
        subprocess.run(
            ["/usr/bin/open", os.fspath(path)],
            check=True,
            timeout=6,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            f"macOS не открыла «{app['name']}». Проверьте запуск в Finder."
        ) from exc
    return True


def running():
    """Return user applications, without window titles or command lines."""
    import objc
    from AppKit import NSWorkspace

    with objc.autorelease_pool():
        return {
            int(app.processIdentifier()): (
                str(app.bundleIdentifier()),
                str(app.localizedName()),
            )
            for app in NSWorkspace.sharedWorkspace().runningApplications()
            if app.activationPolicy() == 0 and app.bundleIdentifier()
        }


def wait_window(app):
    adapter = windows.Mac()
    for _ in range(20):
        tasks.checkpoint()
        processes = running()
        if any(
            processes.get(w.pid, ("", ""))[0] == app["id"] for w in adapter.windows()
        ):
            return True
        tasks.pause(0.15)
    return False

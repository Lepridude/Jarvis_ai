"""Review one real Linux window, request a normal close, verify disappearance."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import appmenu

LIST = {
    "покажи открытые программы",
    "покажи запущенные программы",
    "покажи запущенные приложения",
    "какие приложения запущены",
    "открытые приложения",
    "открытые программы",
    "покажи открытые окна",
    "покажи открытые приложения",
    "какие программы открыты",
    "какие приложения открыты",
    "что сейчас открыто",
    "что запущено",
    "запущенные приложения",
    "список окон",
    "какие программы запущены",
}
CLOSE = re.compile(
    r"(?:закрой|закрыть|закроешь|заверши работу|выйди из)(?: пожалуйста)?(?: приложение| программу| окно)?[ ,]+(.+)",
    re.IGNORECASE,
)


def frames():
    return appmenu.call("frames", skip=os.getpid())


def active_names():
    # Supplement accessibility windows with processes that have a matching
    # installed launcher. Never send command lines, window titles or PIDs to chat.
    binaries = set()
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if folder.stat().st_uid == os.getuid():
                binaries.add(Path(os.readlink(folder / "exe")).name.casefold())
        except OSError:
            continue
    ignored = {
        "env",
        "python",
        "python3",
        "bash",
        "sh",
        "java",
        "flatpak",
        "electron",
        "wine",
        "node",
        "snap",
        "perl",
        "ruby",
    }
    return binaries - ignored


def is_running(app, names):
    binary = app.get("binary") or Path(app.get("bin", "")).name
    stem = app["id"].removesuffix(".desktop").split(".")[-1]
    return bool({binary.casefold(), stem.casefold()} & names)


def describe():
    try:
        windows = frames()
    except ValueError:
        windows = []
    names = {item["app"] for item in windows}
    try:
        apps = appmenu.catalog()
    except ValueError:
        apps = []
    processes = active_names()
    background = set()
    for app in apps:
        binary = app.get("binary")
        if binary in names:
            names.remove(binary)
            names.add(app["name"])
        if is_running(app, processes):
            background.add(app["name"])
    if steam():
        background.add("Steam")
    lines = []
    if names:
        lines.append("Вижу окна — " + ", ".join(sorted(names)) + ".")
    if background - names:
        lines.append(
            "Есть процесс, возможно в фоне — "
            + ", ".join(sorted(background - names))
            + "."
        )
    return (
        "\n".join(lines)
        or "Не вижу доступных окон. Не все программы поддерживают AT-SPI. Проверьте «Пилот → Приложения»."
    )


def steam():
    # Never match launcher arguments, unrelated helpers, other users or PIDs by title.
    found = []
    for path in Path("/proc").glob("[0-9]*"):
        try:
            if (
                path.stat().st_uid != os.getuid()
                or (path / "comm").read_text().strip() != "steam"
            ):
                continue
            if Path(os.readlink(path / "exe")).name != "steam":
                continue
            sandbox = path / "root/.flatpak-info"
            if (
                sandbox.exists()
                and "name=com.valvesoftware.Steam" not in sandbox.read_text()
            ):
                continue
            found.append(
                (path.name, (path / "stat").read_text().split()[21], sandbox.exists())
            )
        except (OSError, IndexError, UnicodeError):
            continue
    return sorted(found)


def quit_steam(review):
    before = steam()
    if not before:
        return "Не вижу запущенного Steam. Проверьте значок в трее или скажите «Какие программы открыты?»."
    if len({row[2] for row in before}) > 1:
        return "Запущены две версии Steam. Закройте нужную через меню Steam."
    flat = before[0][2]
    binary = shutil.which("flatpak" if flat else "steam")
    if not binary:
        return "Не нашёл команду выхода. Выберите «Steam → Выход» в клиенте."
    if not review:
        return "Выход из Steam требует подтверждения в окне Джарвиса."
    if not review.confirm(
        "Выйти из Steam? Сначала сохраните игру. Загрузки могут приостановиться.",
        "Выйти из Steam",
    ):
        return "Выход из Steam отменён."
    if before != steam():
        return "Процесс Steam изменился. Повторите запрос."
    args = [binary, *(["run", "com.valvesoftware.Steam"] if flat else []), "-shutdown"]
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        if result.returncode:
            return "Steam отклонил запрос на выход."
    except subprocess.TimeoutExpired:
        pass
    except OSError:
        return "Не удалось передать запрос Steam."
    for _ in range(10):
        time.sleep(0.35)
        if not steam():
            return "Steam завершил работу."
    return (
        "Steam всё ещё работает. Проверьте, не ждёт ли он подтверждения выхода из игры."
    )


def handle(phrase, review):
    command = phrase.casefold()
    if command in LIST:
        return describe()
    if re.search(
        r"\b(?:вбей|введи|напиши|вставь|выполни)\b.*\b(?:терминал[ае]?|консол[ьи])\b",
        command,
    ):
        return "В терминал я не ввожу текст и команды. Могу открыть его командой «Открой терминал»."
    closing = CLOSE.fullmatch(phrase)
    if not closing:
        if re.search(
            r"\b(?:закрой|не закрыл[аои]?|закрылся|закрылась|закрытие выполнено)\b",
            command,
        ):
            return "Я не могу подтвердить закрытие по переписке. Скажите «Какие программы открыты?» или «Закрой Steam»."
        return None
    query = closing[1]
    if appmenu.normal(query) in ("стим", "стимклиент", "стима", "стем", "steam"):
        return quit_steam(review)
    if query.casefold() in ("тим", "тем"):
        return "Вы имеете в виду Steam? Скажите «Закрой Стим»."
    windows = frames()
    candidates = [w for w in windows if w["canClose"]]
    apps = [
        {"id": w["app"] + ".desktop", "name": w["app"], "base": w["app"], "window": w}
        for w in candidates
    ]
    matches = appmenu.match(query, apps)
    if not matches:
        return "Не вижу доступного для закрытия окна с таким именем. Скажите «Какие программы открыты?». Принудительно процессы я не завершаю."
    if not review:
        return "Подтвердите закрытие в приложении Джарвис."
    selection = review.choose_close([m["window"]["title"] for m in matches])
    if selection is None:
        return "Закрытие отменено."
    window = matches[selection]["window"]
    if not appmenu.call("close", key=window["key"], skip=os.getpid()):
        return "Окно изменилось или отказалось закрываться."
    for _ in range(4):
        time.sleep(0.25)
        if not any(item["key"][:3] == window["key"][:3] for item in frames()):
            return "Окно закрыто. Приложение может остаться в фоне."
    return "Окно всё ещё открыто. Проверьте, нужно ли сохранить документ."

"""Desktop adapters for X11 and Wayland. Only fixed argv vectors are accepted."""

import os
import shutil
import subprocess
from pathlib import Path

from . import tasks

APPS = {
    "калькулятор": [
        "gnome-calculator",
        "kcalc",
        "kalk",
        "mate-calc",
        "galculator",
        "xcalc",
    ],
    "редактор": [
        "gnome-text-editor",
        "kate",
        "kwrite",
        "gedit",
        "mousepad",
        "xed",
        "pluma",
    ],
    "файлы": ["xdg-open"],
    "домашнюю папку": ["xdg-open"],
    "браузер": ["xdg-open"],
}
MEDIA = {
    "пауза": "pause",
    "включи музыку": "play",
    "следующий трек": "next",
    "предыдущий трек": "previous",
}
SOUND = {
    "громче": (
        ["set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+"],
        ["set-sink-volume", "@DEFAULT_SINK@", "+5%"],
    ),
    "тише": (
        ["set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
        ["set-sink-volume", "@DEFAULT_SINK@", "-5%"],
    ),
    "выключи звук": (
        ["set-mute", "@DEFAULT_AUDIO_SINK@", "1"],
        ["set-sink-mute", "@DEFAULT_SINK@", "1"],
    ),
    "включи звук": (
        ["set-mute", "@DEFAULT_AUDIO_SINK@", "0"],
        ["set-sink-mute", "@DEFAULT_SINK@", "0"],
    ),
}


def desktop(command):
    try:
        if command.startswith(("открой ", "запусти ")):
            name = command.split(" ", 1)[1]
            if name in ("телеграм", "телеграмм", "telegram"):
                binary = next(
                    (
                        x
                        for x in ("telegram-desktop", "Telegram", "telegram")
                        if shutil.which(x)
                    ),
                    None,
                )
                if binary:
                    args = [binary]
                elif (
                    shutil.which("flatpak")
                    and subprocess.run(
                        ["flatpak", "info", "org.telegram.desktop"],
                        timeout=4,
                        capture_output=True,
                        check=False,
                    ).returncode
                    == 0
                ):
                    args = ["flatpak", "run", "org.telegram.desktop"]
                else:
                    return "Не нашёл Telegram Desktop. Проверьте установку приложения."
            elif name not in APPS:
                return "Могу открыть калькулятор, редактор, файлы или браузер."
            else:
                choices = APPS[name]
                if "KDE" in os.getenv("XDG_CURRENT_DESKTOP", "").upper().split(":"):
                    choices = sorted(
                        choices,
                        key=lambda a: a not in ("kate", "kwrite", "kcalc", "kalk"),
                    )
                exe = next((app for app in choices if shutil.which(app)), None)
                if not exe:
                    return f"Нет подходящей программы. Установите {choices[0]}."
                args = [exe]
                if exe == "xdg-open":
                    args.append(
                        "https://duckduckgo.com/"
                        if name == "браузер"
                        else str(Path.home())
                    )
            tasks.checkpoint()
            subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return f"Открываю {name}."
        if command in MEDIA:
            args = ["playerctl", MEDIA[command]]
        elif command in SOUND:
            wp, pa = SOUND[command]
            args = ["wpctl", *wp] if shutil.which("wpctl") else ["pactl", *pa]
        else:
            return None
        tasks.checkpoint()
        subprocess.run(args, check=True, timeout=4, capture_output=True)
        return "Готово."
    except FileNotFoundError:
        return (
            "Установите playerctl."
            if command in MEDIA
            else "Для управления звуком нужен wpctl или pactl."
        )
    except (OSError, subprocess.SubprocessError):
        return "Команда недоступна. Проверьте приложения и звук в текущем сеансе Linux."


def legacy_steps(request):
    """Validate the entire list before launching any of the desktop commands."""
    import re

    steps = re.split(r"\s*(?:,? затем |,? потом |,? и |,|;)\s*", request)
    allowed = (
        set(SOUND)
        | set(MEDIA)
        | {f"{verb} {app}" for verb in ("открой", "запусти") for app in APPS}
    )
    return (
        steps if 1 <= len(steps) <= 5 and all(step in allowed for step in steps) else []
    )


def sequence(request, review=None):
    from .platforms import launch

    steps = legacy_steps(request)
    if not steps:
        return "Выберите до пяти команд для приложений, музыки или звука. Например, «Пилот, открой редактор и выключи звук»."
    import sys

    from . import appmenu, pilot

    def perform(step, label, more):
        tasks.checkpoint(f"{label} · {step}")
        if (
            sys.platform.startswith("linux")
            and (review or tasks.current.get())
            and step.startswith(("открой ", "запусти "))
        ):
            opened = appmenu.open_app(step.split(" ", 1)[1])
            if not opened.ok:
                raise ValueError(opened.text)
            if opened.app:
                if not appmenu.confirm_window(opened.app, review):
                    raise ValueError(opened.text + " Окно не найдено.")
                return f"{step} — окно доступно."
            result = opened.text
        else:
            result = launch(step)
        if not result or not result.startswith(("Готово.", "Открываю", "Переключил")):
            raise ValueError(result or "Программа не ответила.")
        tasks.checkpoint()
        if review or (more and tasks.current.get()):
            if not review or not review.confirm(
                f"Команда «{step}» передана. Результат соответствует запросу?",
                "Подтверждаю",
            ):
                raise ValueError("Результат не подтверждён.")
            return f"{step} — подтверждено пользователем."
        return f"{step} — команда передана."

    return pilot.run_steps(steps, perform)


def wayland():
    import sys

    return sys.platform.startswith("linux") and bool(
        os.getenv("XDG_SESSION_TYPE", "").lower() == "wayland"
        or os.getenv("WAYLAND_DISPLAY")
    )


def distribution():
    """Only show known names. Do not send raw os-release data to the UI."""
    import platform

    try:
        info = platform.freedesktop_os_release()
    except OSError:
        return "Linux"
    name = info.get("ID", "").lower()
    if name == "fedora":
        return {"silverblue": "Fedora Silverblue", "kinoite": "Fedora Kinoite"}.get(
            info.get("VARIANT_ID"), "Fedora"
        )
    return {
        "cachyos": "CachyOS",
        "arch": "Arch Linux",
        "endeavouros": "EndeavourOS",
        "manjaro": "Manjaro",
        "bazzite": "Bazzite",
        "nobara": "Nobara",
        "ubuntu": "Ubuntu",
        "debian": "Debian",
        "linuxmint": "Linux Mint",
        "opensuse-tumbleweed": "openSUSE",
        "opensuse-leap": "openSUSE",
    }.get(name, "Linux")

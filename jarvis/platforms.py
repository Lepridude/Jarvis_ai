"""Portable launchers, system information and offline speech output."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from functools import lru_cache
from pathlib import Path


def data_root():
    if os.getenv("XDG_DATA_HOME"):
        return Path(os.environ["XDG_DATA_HOME"])
    if sys.platform == "win32":
        return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path.home() / ".local/share"


def system_info():
    disk = shutil.disk_usage(Path.home().anchor)
    try:
        import psutil

        ram = psutil.virtual_memory().available / 1024**3
        memory = f"Доступно {ram:.1f} ГиБ оперативной памяти. "
    except (ImportError, OSError):
        memory = ""
    return f"{memory}Свободно {disk.free / 1024**3:.1f} из {disk.total / 1024**3:.1f} ГиБ на системном разделе."


def launch(command):
    """Fixed OS commands only. No shell expansion or model-generated arguments."""
    from . import linux, tasks

    tasks.checkpoint()

    if sys.platform not in ("darwin", "win32"):
        return linux.desktop(command)
    try:
        if command.startswith(("открой ", "запусти ")):
            name = command.split(" ", 1)[1]
            if name not in linux.APPS:
                if sys.platform == "darwin":
                    from . import appmenu

                    return appmenu.open_app(name).text
                return "Откройте приложение вручную и выберите его через «Пилот»."
            if name == "браузер":
                if not webbrowser.open("https://duckduckgo.com/"):
                    return "Не удалось открыть браузер."
            elif sys.platform == "darwin":
                app = {"калькулятор": "Calculator", "редактор": "TextEdit"}.get(name)
                subprocess.run(
                    ["/usr/bin/open", *(["-a", app] if app else [str(Path.home())])],
                    check=True,
                    timeout=8,
                )
            else:
                exe = {"калькулятор": "calc.exe", "редактор": "notepad.exe"}.get(name)
                if exe:
                    subprocess.Popen(
                        [str(Path(os.environ["SystemRoot"]) / "System32" / exe)]
                    )
                else:
                    os.startfile(str(Path.home()))
            return f"Открываю {name}."
        if command not in linux.MEDIA and command not in linux.SOUND:
            return None
        if sys.platform == "win32":
            import ctypes

            if command in ("включи звук", "выключи звук"):
                return "Для включения и отключения звука используйте системный микшер Windows."
            vk = {
                "пауза": 179,
                "включи музыку": 179,
                "следующий трек": 176,
                "предыдущий трек": 177,
                "громче": 175,
                "тише": 174,
            }[command]
            for flags in (0, 2):
                ctypes.windll.user32.keybd_event(vk, 0, flags, 0)
            return "Переключил воспроизведение." if vk == 179 else "Готово."
        scripts = {
            "громче": "set volume output volume ((output volume of (get volume settings)) + 5)",
            "тише": "set volume output volume ((output volume of (get volume settings)) - 5)",
            "выключи звук": "set volume with output muted",
            "включи звук": "set volume without output muted",
            "пауза": 'tell application "Music" to pause',
            "включи музыку": 'tell application "Music" to play',
            "следующий трек": 'tell application "Music" to next track',
            "предыдущий трек": 'tell application "Music" to previous track',
        }
        subprocess.run(
            ["/usr/bin/osascript", "-e", scripts[command]],
            check=True,
            capture_output=True,
            timeout=10,
        )
        return "Готово."
    except (OSError, subprocess.SubprocessError, KeyError):
        return "Система не смогла выполнить команду."


def powershell():
    return str(
        Path(os.environ["SystemRoot"])
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )


def has_voice():
    if sys.platform == "win32":
        return Path(powershell()).is_file()
    return bool(shutil.which("say" if sys.platform == "darwin" else "espeak-ng"))


SAPI = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$ru = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ru-RU' } | Select-Object -First 1
if ($ru) { $s.SelectVoice($ru.VoiceInfo.Name) }
$stream = New-Object System.IO.MemoryStream
$s.SetOutputToWaveStream($stream)
$s.Speak([Console]::In.ReadToEnd())
$s.Dispose()
$bytes = $stream.ToArray()
[Console]::OpenStandardOutput().Write($bytes,0,$bytes.Length)
"""


@lru_cache(maxsize=1)
def mac_voices():
    """Only names advertised by the system may reach say -v."""
    voices = {"ru": [], "en": []}
    try:
        listing = subprocess.run(
            ["/usr/bin/say", "-v", "?"], capture_output=True, check=True, timeout=4
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return voices
    for line in listing.splitlines():
        match = re.match(r"^(.+?)\s+(ru|en)[_-][A-Z]{2}\s+#", line.strip())
        if match:
            name = match[1].strip()
            names = voices[match[2]]
            if name.isprintable() and not name.startswith("-") and name not in names:
                names.append(name)
    return voices


def synthesize(text, *, voice=None, speed="normal", language="ru"):
    raw = text[:1500].encode("utf-8")
    if sys.platform == "darwin":
        names = mac_voices()[language]
        if voice and voice not in names:
            raise ValueError("Голос недоступен. Выберите другой голос macOS.")
        if not voice and names:
            voice = "Milena" if "Milena" in names else names[0]
        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder) / "answer.wav"
            subprocess.run(
                [
                    "/usr/bin/say",
                    *(["-v", voice] if voice else []),
                    "-r",
                    {"slow": "145", "normal": "175", "fast": "210"}[speed],
                    "--file-format=WAVE",
                    "--data-format=LEI16@22050",
                    "-o",
                    str(wav),
                ],
                input=raw,
                check=True,
                timeout=25,
                capture_output=True,
            )
            return wav.read_bytes()
    if sys.platform == "win32":
        return subprocess.run(
            [powershell(), "-NoProfile", "-NonInteractive", "-Command", SAPI],
            input=raw,
            check=True,
            timeout=25,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
    return subprocess.run(
        ["espeak-ng", "-v", "ru", "-s", "165", "--stdout", "--stdin"],
        input=raw,
        capture_output=True,
        check=True,
        timeout=12,
    ).stdout

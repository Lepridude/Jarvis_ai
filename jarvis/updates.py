"""Opt-in updates from the fixed Fedora distribution in this repository."""

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import online, tasks

VERSION = "0.10.0"
ROOT = "/Lepridude/Jarvis_ai/main/dist/"
RPM = "jarvis-ai-x86_64.rpm"
LOCK = threading.Lock()


def download(name, limit):
    try:
        with online.trusted(
            "raw.githubusercontent.com", ROOT + name, timeout=25
        ) as response:
            data = response.read(limit + 1)
            if not data or len(data) > limit:
                raise ValueError("Некорректный размер обновления.")
            return data
    except (http.client.HTTPException, OSError) as exc:
        raise ValueError(
            "GitHub недоступен. Проверьте сеть и повторите позже."
        ) from exc


def version(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", value
    ):
        raise ValueError("Некорректный номер версии.")
    return tuple(map(int, value.split(".")))


def check():
    try:
        manifest = json.loads(download("fedora.json", 4096))
        newest = manifest["version"]
        sha = manifest["sha256"]
        if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError
        newer = version(newest) > version(VERSION)
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Не удалось проверить описание выпуска.") from exc
    return {"version": newest, "sha256": sha, "newer": newer, "current": VERSION}


def package(path, release):
    data = download(RPM, 32 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != release["sha256"]:
        raise ValueError("Контрольная сумма RPM не совпала. Установка отменена.")
    path.write_bytes(data)
    query = subprocess.run(
        ["/usr/bin/rpm", "-qp", "--qf", "%{NAME} %{VERSION} %{ARCH}", str(path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if query.returncode or query.stdout != f"jarvis-ai {release['version']} x86_64":
        raise ValueError("Пакет не соответствует выпуску Jarvis AI.")


def install(release, review=None):
    if not release["newer"]:
        return "Установлена актуальная версия."
    if not sys.platform.startswith("linux") or not Path("/usr/bin/dnf").is_file():
        raise ValueError("Обновление через DNF доступно для Fedora.")
    if not LOCK.acquire(blocking=False):
        raise ValueError("Обновление уже выполняется.")
    try:
        with tempfile.TemporaryDirectory(prefix="jarvis-update-") as folder:
            path = Path(folder) / RPM
            package(path, release)
            if review:
                if not review.confirm(
                    f"Установить Jarvis AI {release['version']} из GitHub Lepridude/Jarvis_ai через DNF? Проверены SHA-256 и версия RPM. Для установки потребуется разрешение системы.",
                    "Установить",
                ):
                    return "Установка отменена."
                if not Path("/usr/bin/pkexec").is_file():
                    raise ValueError("Запустите jarvis-ai --update в терминале.")
                args = ["/usr/bin/pkexec", "/usr/bin/dnf", "-y", "install", str(path)]
            else:
                args = ["sudo", "dnf", "install", str(path)]
            if subprocess.run(args, check=False).returncode:
                raise ValueError(
                    "DNF не подтвердил установку. Повторите в терминале командой jarvis-ai --update."
                )
            installed = subprocess.run(
                ["/usr/bin/rpm", "-q", "--qf", "%{VERSION}", "jarvis-ai"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            if installed.returncode or installed.stdout != release["version"]:
                raise ValueError(
                    "Новая версия не установлена. Проверьте rpm -q jarvis-ai."
                )
            return "Обновление установлено. Закройте Джарвиса и запустите снова."
    finally:
        LOCK.release()


def system_updates():
    apps = [
        ("gnome-software", "--mode=updates"),
        ("plasma-discover", "--mode", "Update"),
    ]
    if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        apps.reverse()
    for name, *args in apps:
        if exe := shutil.which(name):
            tasks.checkpoint()
            proc = subprocess.Popen(
                [exe, *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                if proc.wait(timeout=0.4) != 0:
                    continue
            except subprocess.TimeoutExpired:
                threading.Thread(target=proc.wait, daemon=True).start()
            return "Открываю центр обновлений. Выберите приложения для установки."
    return "Не нашёл GNOME Software или Discover. Проверьте доступные обновления в терминале через dnf check-upgrade и flatpak remote-ls --updates."

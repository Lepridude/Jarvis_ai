"""Offline speech for Linux and macOS. Piper is invoked as a separate CLI."""

import hashlib
import http.client
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from . import platforms, storage

REVISION = "890beba2eedb4aa016bdea94cd4f8b0b47dfd359"
VOICES = {
    "dmitri": (
        "Дмитрий",
        "9ed9941bac7373f2ec1be36627e0e71a349a59ca5522d4363fd50701db05193a",
        "c3741c9c1558fc38e902fd80d39155c32a7d019d7d17e3a43eac66b7bd3fbe09",
    ),
    "denis": (
        "Денис",
        "879bc365cb14d1380e3f5ed6044162ccf54c99f6161871569b7f830aec3ce841",
        "5891b94580ae739a8cdc5d17591db6800333f85164d13599aca893883d99b9eb",
    ),
    "ryan": (
        "Ryan",
        "33b53106e049f68a51f014e4fa10bf5a04e0f7d6668692dc05228cc4554c1d71",
        "d29061675e660113d51f81650e922134d94cab750271f9ce2bcb05121f925a60",
    ),
    "alba": (
        "Alba",
        "1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7",
        "ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b",
    ),
    "ruslan": (
        "Руслан",
        "0e1ca670683224328d07a6b28d45295dd00de18f50d4b94b62882b8e39681ffa",
        "430d08ebafe33b6d187a7d7918517b9ab410534230d426db94452b32ebb13de1",
    ),
}
ENGLISH = {"alba": "en_GB", "ryan": "en_US"}
SPEED = {"normal": "1.03", "slow": "1.14", "fast": "0.92"}
_lock = threading.Lock()
_play = threading.Lock()


def supported():
    return (
        sys.platform.startswith("linux") or sys.platform == "darwin"
    ) and importlib.util.find_spec("piper_tts") is not None


def folder():
    return storage.data_dir() / "voices" / REVISION


def model(name):
    if not isinstance(name, str) or name not in VOICES:
        raise ValueError("Неизвестный голос.")
    return folder() / f"{ENGLISH.get(name, 'ru_RU')}-{name}-medium.onnx"


def installed(name):
    path = model(name)
    return path.is_file() and path.with_suffix(".onnx.json").is_file()


def valid_voice(name, english=False, *, verify=False):
    if not isinstance(name, str):
        return False
    if sys.platform == "darwin" and name.startswith("mac:") and name[4:]:
        return (
            not verify or name[4:] in platforms.mac_voices()["en" if english else "ru"]
        )
    if english:
        return name in ENGLISH or not name
    return name == "system" or (name in VOICES and name not in ENGLISH)


def settings():
    try:
        data = json.loads(
            (storage.account_dir() / "speech.json").read_text(encoding="utf-8")
        )
        if (
            valid_voice(data["voice"])
            and data["speed"] in SPEED
            and valid_voice(data.get("english", ""), True)
        ):
            return data["voice"], data["speed"], data.get("english", "")
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return "dmitri", "normal", ""


def preferences():
    return settings()[:2]


def status(*, quick=False):
    name, speed, english = settings()
    piper = supported()
    mac = sys.platform == "darwin"
    if mac and not piper:
        if name in VOICES:
            name = "system"
        if english in VOICES:
            english = ""
    ready = [key for key in VOICES if installed(key)] if piper else []
    return {
        "voice": name,
        "speed": speed,
        "installed": ready,
        "english": english,
        "supported": piper or mac,
        "piper": piper,
        "native": platforms.mac_voices() if mac and not quick else None,
        "system": platforms.has_voice(),
    }


class VoiceRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        address = urlsplit(urljoin(req.full_url, newurl))
        host = address.hostname or ""
        if (
            address.scheme != "https"
            or address.username is not None
            or address.port not in (None, 443)
            or not (
                host == "huggingface.co" or host.endswith((".hf.co", ".huggingface.co"))
            )
        ):
            raise ValueError("Неизвестный источник модели голоса.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def install(name):
    path = model(name)
    if not supported():
        raise ValueError("Piper не установлен. Повторите установку Jarvis AI.")
    with _lock:
        if installed(name):
            return
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        locale = ENGLISH.get(name, "ru_RU")
        base = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REVISION}/{locale[:2]}/{locale}/{name}/medium/"
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            for suffix, digest, limit in [
                (".json", VOICES[name][2], 100_000),
                ("", VOICES[name][1], 75_000_000),
            ]:
                dest = path.name + suffix
                checksum = hashlib.sha256()
                with (
                    build_opener(VoiceRedirect).open(base + dest, timeout=90) as res,
                    open(os.path.join(temp, dest), "wb") as out,
                ):
                    while block := res.read(262144):
                        limit -= len(block)
                        if limit < 0:
                            raise ValueError("Размер модели превышает ожидаемый.")
                        checksum.update(block)
                        out.write(block)
                if checksum.hexdigest() != digest:
                    raise ValueError("Не совпала контрольная сумма голоса.")
            for suffix in (".json", ""):
                os.replace(
                    os.path.join(temp, path.name + suffix),
                    path.parent / (path.name + suffix),
                )


def configure(name, speed, english=""):
    if (
        not valid_voice(name, verify=True)
        or not valid_voice(english, True, verify=True)
        or not isinstance(speed, str)
        or speed not in SPEED
    ):
        raise ValueError("Проверьте голос и темп.")
    for key in (name, english):
        if key not in VOICES:
            continue
        try:
            install(key)
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError(
                "Не удалось скачать голос с Hugging Face. Проверьте сеть и повторите."
            ) from exc
    root = storage.account_dir()
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = os.path.join(tmp, "speech.json")
        with open(path, "w", encoding="utf-8") as file:
            json.dump({"voice": name, "english": english, "speed": speed}, file)
        os.replace(path, root / "speech.json")


def spoken(text):
    text = re.sub(r"```.*?```", " Код приведён в чате. ", text, flags=re.DOTALL)
    text = re.sub(r"https?://\S+", " ссылка в чате ", text)
    text = re.sub(r"\bOllama\b", "Оллама", text, flags=re.IGNORECASE)
    text = re.sub(r"\bJarvis\b", "Джарвис", text, flags=re.IGNORECASE)
    text = text.replace("°C", " градусов Цельсия").replace("м/с", " метров в секунду")
    text = re.sub(r"[`*#_•]+", " ", text)
    return " ".join(text.split())[:1500]


def is_english(text):
    return bool(re.search(r"[a-zA-Z]", text) and not re.search(r"[а-яёА-ЯЁ]", text))


def spoken_en(text):
    text = re.sub(r"\x60{3}.*?\x60{3}", " Code in chat. ", text, flags=re.DOTALL)
    text = re.sub(r"https?://\S+", " Link in chat. ", text)
    return " ".join(re.sub(r"[\x60*#_•]+", " ", text).split())[:1500]


def render(text):
    name, speed, english = settings()
    if english and is_english(text):
        name = english
    if sys.platform == "darwin" and (name == "system" or name.startswith("mac:")):
        return platforms.synthesize(
            text,
            voice=name[4:] if name.startswith("mac:") else None,
            speed=speed,
            language="en" if name == english else "ru",
        )
    if name == "system" or not supported() or not installed(name):
        return platforms.synthesize(text)
    with _play:
        audio = subprocess.run(
            [
                sys.executable,
                "-m",
                "piper_tts",
                "-m",
                str(model(name)),
                "--length-scale",
                SPEED[speed],
                "--sentence-silence",
                "0.20",
                "--noise-scale",
                "0.45",
                "--noise-w-scale",
                "0.32",
                "-f",
                "-",
            ],
            input=(spoken_en(text) if name in ENGLISH else spoken(text)).encode(
                "utf-8"
            ),
            capture_output=True,
            check=True,
            timeout=100,
            env={**os.environ, "PYTHONUTF8": "1"},
        ).stdout
    if not audio.startswith(b"RIFF") or len(audio) <= 44:
        raise ValueError("Piper не вернул звук.")
    return audio


if __name__ == "__main__" and supported():
    chosen, _ = preferences()
    if chosen in VOICES:
        try:
            install(chosen)
            print("Локальная озвучка готова.", VOICES[chosen][0])
        except (OSError, ValueError, http.client.HTTPException):
            print(
                "Не удалось скачать нейроголос. Доступен системный голос. Повторите загрузку в настройках."
            )

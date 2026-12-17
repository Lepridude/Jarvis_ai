"""Offline Russian speech. Downloads only run during explicit setup."""

import hashlib
import json
import re
import shutil
import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from .storage import data_dir

NAME = "vosk-model-small-ru-0.22"
SHA = "961d5ff98a17f4aa6de69864d0aa71fa5bac682301d2b5d17a3f24c5c99a46d4"
lock = threading.Lock()


def install():
    folder = data_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (folder / NAME / "am/final.mdl").is_file():
        return
    print("Скачиваю русскую модель Vosk…")
    with TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "ru.zip"
        with (
            urlopen(f"https://alphacephei.com/vosk/models/{NAME}.zip", timeout=90) as r,
            path.open("wb") as out,
        ):
            shutil.copyfileobj(r, out)
        if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
            raise RuntimeError("Не совпала контрольная сумма модели Vosk.")
        with ZipFile(path) as archive:
            archive.extractall(temp)
        (Path(temp) / NAME).rename(folder / NAME)


@lru_cache(maxsize=1)
def model():
    import vosk

    vosk.SetLogLevel(-1)
    return vosk.Model(str(data_dir() / NAME))


def recognize(pcm):
    from vosk import KaldiRecognizer

    if not pcm or len(pcm) % 2:
        raise ValueError("Неверный формат аудио")
    with lock:
        rec = KaldiRecognizer(model(), 16000)
        parts = []
        for i in range(0, len(pcm), 8000):
            if rec.AcceptWaveform(pcm[i : i + 8000]):
                parts.append(json.loads(rec.Result())["text"])
        parts.append(json.loads(rec.FinalResult())["text"])
        text = " ".join(parts).strip()
        # Vosk sometimes inflects the wake word even before a direct command.
        return re.sub(
            r"^помощника (?=который час|сколько времени|открой|напомни|посчитай|какая погода)",
            "помощник ",
            text,
        )


def speak(text):
    return subprocess.run(
        ["espeak-ng", "-v", "ru", "-s", "165", "--stdout", "--stdin"],
        input=text[:1500].encode("utf-8"),
        capture_output=True,
        check=True,
        timeout=12,
    ).stdout


if __name__ == "__main__":
    install()
    model()
    print("Распознавание речи готово.")

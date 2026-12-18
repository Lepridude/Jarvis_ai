"""Offline Russian and English recognition. Models install only on request."""

import hashlib
import http.client
import json
import re
import shutil
import threading
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .online import trusted
from .storage import data_dir

NAME = "vosk-model-small-ru-0.22"
SHA = "961d5ff98a17f4aa6de69864d0aa71fa5bac682301d2b5d17a3f24c5c99a46d4"
MODELS = {
    "ru": (NAME, SHA),
    "en": (
        "vosk-model-small-en-us-0.15",
        "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
    ),
}
lock = threading.Lock()
download = threading.Lock()


def ready(lang):
    return (data_dir() / MODELS[lang][0] / "am/final.mdl").is_file()


def install(lang="ru"):
    name, digest = MODELS[lang]
    folder = data_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with download:
        if ready(lang):
            return
        print("Скачиваю модель Vosk", name)
        with TemporaryDirectory(dir=folder) as temp:
            path = Path(temp) / "model.zip"
            with (
                trusted("alphacephei.com", f"/vosk/models/{name}.zip", timeout=90) as r,
                path.open("wb") as out,
            ):
                shutil.copyfileobj(r, out, length=262144)
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("Не совпала контрольная сумма модели Vosk.")
            with ZipFile(path) as archive:
                archive.extractall(temp)
            (Path(temp) / name).rename(folder / name)


@lru_cache(maxsize=2)
def model(lang="ru"):
    import vosk

    vosk.SetLogLevel(-1)
    return vosk.Model(str(data_dir() / MODELS[lang][0]))


def decode(pcm, lang):
    from vosk import KaldiRecognizer

    rec = KaldiRecognizer(model(lang), 16000)
    rec.SetWords(True)
    words = []
    for i in range(0, len(pcm), 8000):
        if rec.AcceptWaveform(pcm[i : i + 8000]):
            words.extend(json.loads(rec.Result()).get("result", []))
    words.extend(json.loads(rec.FinalResult()).get("result", []))
    return words


def transcript(words):
    return " ".join(word["word"] for word in words)


def confidence(words):
    return sum(word["conf"] for word in words) / max(1, len(words))


# Combine only a short launch/close imperative with a confidently heard app.
# Never rewrite free dictation, pasted content or the body of a search.
APPS = {
    "chrome",
    "chromium",
    "firefox",
    "telegram",
    "steam",
    "discord",
    "spotify",
    "calculator",
    "terminal",
    "youtube",
    "google",
    "blender",
    "brave",
    "zoom",
}
RU = r"^(?:(?:джарвис|джервис|помощник) )?(?:включи|открой|закрой|запусти) "
EN = r"^(?:jarvis|open|launch|start|visit|go to|close|quit|show|click|search|scroll|paste|select|next|previous|zoom|what|where|who|when|how|why|please|stop|cancel|run routine|routine|do not|don't)\b"


def choose(ru, en):
    russian, english = transcript(ru), transcript(en)
    if russian.startswith("не "):
        return russian
    if re.match(r"^(?:do not|don't|never)\b", english) and confidence(en) > 0.8:
        return english
    if head := re.match(RU, russian):
        if (
            en
            and en[-1]["word"] in APPS
            and en[-1]["conf"] >= 0.88
            and len(russian[head.end() :].split()) <= 2
            and ru[-1]["conf"] < 0.84
            and abs(ru[-1]["end"] - en[-1]["end"]) < 0.35
        ):
            return head[0] + en[-1]["word"]
        return russian
    if russian in ("мои напоминания", "мои напоминание", "моей напоминание"):
        return "мои напоминания"
    if re.match(
        r"^(?:джарвис|джервис|джар вис|джарвиз|помощник[а]?|покажи|вставь|найди|нажми|перейди|прокрути|погода|посчитай|напомни|который|сколько|стоп|останови|сценарий|команд[ау]|запусти сценарий|выполни сценарий)\b",
        russian,
    ):
        return russian
    if re.match(EN, english) and confidence(en) >= 0.65:
        return english
    return english if confidence(en) > confidence(ru) + 0.13 else russian


STOP = re.compile(
    r"(?:(?:джарвис|джервис|помощник|jarvis) )?"
    r"(?:стоп|стоп задач[ау]|останови(?: задач[ау]| сценарий| выполнение)?|отмени задач[ау]|"
    r"прекрати выполнение|stop(?: task| the task)?|cancel(?: task| the task)?)"
)
FAST = re.compile(
    r"(?:(?:джарвис|джервис|помощник) )?"
    r"(?:который час|сколько времени|время|какая сегодня дата|дата|привет|"
    r"что ты умеешь|помощь|состояние системы|мои напоминания|мои заметки|"
    r"покажи приложения|стоп|стоп чат|останови задачу)"
)


def recognize(pcm, language="auto", *, stop_only=False):
    if not pcm or len(pcm) % 2 or language not in ("auto", "ru", "en"):
        raise ValueError("Неверный формат аудио или язык.")
    with lock:
        if stop_only:
            languages = (
                ("ru", "en")
                if language == "auto" and ready("en")
                else ("en" if language == "en" and ready("en") else "ru",)
            )
            for lang in languages:
                heard = transcript(decode(pcm, lang))
                if STOP.fullmatch(heard):
                    return True
            return False
        if language == "auto" and ready("en"):
            ru = decode(pcm, "ru")
            text = transcript(ru)
            # Never skip the second pass for desktop actions or free dictation.
            if not (FAST.fullmatch(text) and all(w["conf"] >= 0.9 for w in ru)):
                text = choose(ru, decode(pcm, "en"))
        else:
            text = transcript(
                decode(pcm, "en" if language == "en" and ready("en") else "ru")
            )
        return re.sub(
            r"^помощника (?=который час|сколько времени|открой|напомни|посчитай|какая погода)",
            "помощник ",
            text,
        )


if __name__ == "__main__":
    install()
    model()
    try:
        install("en")
    except (OSError, ValueError, http.client.HTTPException):
        print("Английскую речь можно добавить позже в настройках.")
    print("Распознавание речи готово.")

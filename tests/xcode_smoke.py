"""Run from the built macOS executable without a microphone or a model download."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from jarvis import (
    __main__,
    assistant,
    desktop,
    macapps,
    pilot,
    platforms,
    review,
    speech,
    voice,
)


def check_mac_services():
    # Only the ephemeral macOS runner should open a real app.
    result = assistant.reply("Открой калькулятор", [], "qwen3:4b")
    assert result["source"] == "Приложения", result
    for _ in range(50):
        if any(
            key.lower() == "com.apple.calculator"
            for key, _ in macapps.running().values()
        ):
            break
        time.sleep(0.1)
    else:
        raise AssertionError(result)
    print("Calculator launch verified via NSWorkspace")
    assert speech.supported()
    subprocess.run(
        [sys.executable, "-m", "piper_tts", "--version"], check=True, timeout=30
    )
    native = platforms.mac_voices()
    assert native["en"], native
    speech.configure("system", "normal", "mac:" + native["en"][0])
    wav = speech.render("Hello.")
    assert wav.startswith(b"RIFF") and len(wav) > 44
    print("macOS speech verified:", len(wav), "bytes")


def main():
    root = Path.cwd()
    assert Path(sys.prefix).resolve() == (root / ".venv").resolve()
    assert Path(__main__.__file__).resolve().parent == root / "jarvis"
    assert desktop.Page and review.Review and voice.MODELS
    for resource in ("/app.js", "/tasks.js", "/routines.js", "/style.css"):
        assert __main__.ASSETS[resource].is_file(), resource
    assert 'id="demoPlan"' in __main__.INDEX
    with (
        tempfile.TemporaryDirectory() as data,
        patch("jarvis.storage.data_dir", return_value=Path(data)),
        patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI")),
    ):
        result = assistant.reply(
            "Пилот, план следующая вкладка, затем прокрути вниз два раза",
            [],
            "qwen3:4b",
        )
        assert pilot.validate(result["plan"]) == (
            ("next", ""),
            ("down", ""),
            ("down", ""),
        )
        print(result["text"])
        if sys.platform == "darwin" and os.getenv("GITHUB_ACTIONS") == "true":
            check_mac_services()
    print("Jarvis Xcode smoke test passed")


if __name__ == "__main__":
    main()

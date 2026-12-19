"""Run from the built macOS executable without a microphone or a model download."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from jarvis import __main__, assistant, desktop, pilot, review, voice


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
    print("Jarvis Xcode smoke test passed")


if __name__ == "__main__":
    main()

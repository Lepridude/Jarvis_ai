"""Run only on an isolated test display. This test replaces the clipboard."""

import base64
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from jarvis import linux, review


def choose(text):
    def click():
        prompt = QApplication.activeModalWidget()
        for button in prompt.buttons():
            if button.text() == text:
                button.click()
                return
        prompt.reject()

    QTimer.singleShot(100, click)


def main():
    if os.getenv("JARVIS_TEST_DISPLAY") != "1":
        raise SystemExit("Требуется отдельный тестовый дисплей.")
    app = QApplication([])
    view = QWidget()
    view.show()
    assert linux.wayland()
    clipboard = app.clipboard()
    clipboard.setText("исходный текст")
    steps = (("paste", "Джарвис"),)
    choose("Отмена")
    try:
        review.manual(view, "вставь", steps)
        raise AssertionError("Ожидалась отмена")
    except ValueError as exc:
        assert "отменено" in str(exc)
    assert clipboard.text() == "исходный текст"
    choose("Скопировать")
    assert "Ctrl+V" in review.manual(view, "вставь", steps)
    assert clipboard.text() == "Джарвис"
    choose("Скопировать")
    assert "Ctrl+F" in review.manual(view, "найди", (("find", "пример"),))
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "пример.png")
        image = QPixmap(100, 100)
        image.fill()
        assert image.save(path)
        with patch.object(
            review.QFileDialog, "getOpenFileName", return_value=(path, "")
        ):
            choose("Анализировать")
            result = review.manual(view, "Опиши снимок", ())
            assert base64.b64decode(result).startswith(b"\xff\xd8")
    print(linux.distribution(), app.platformName(), "OK")


if __name__ == "__main__":
    main()

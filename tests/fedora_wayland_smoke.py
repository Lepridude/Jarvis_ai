"""Only on a disposable Fedora Wayland desktop with an empty GNOME Text Editor."""

import os
import threading
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QWidget

from jarvis import appmenu, assistant, brain, linux, review


def main():
    if os.getenv("JARVIS_TEST_DISPLAY") != "1" or not linux.wayland():
        raise SystemExit("Требуется отдельный тестовый дисплей Wayland.")
    app = QApplication([])
    view = QWidget()
    view.show()
    prompt = review.Review(view)
    pending = ["Отмена", "Обновить", "Выполнить", "Выполнить"]
    results = []

    def actions():
        for cmd in (
            "Вставь отменённый текст",
            "Вставь Привет из Джарвиса",
            "Найди в окне Джарвиса",
        ):
            result = assistant.reply(cmd, [], brain.DEFAULT, review=prompt)
            print(result, flush=True)
            results.append(result["text"])

    def respond():
        if len(results) == 3:
            app.quit()
            return
        window = app.activeModalWidget()
        if not window or not pending:
            return
        picker = window.findChild(QComboBox)
        if not picker:
            window.reject()
            return
        for i in range(picker.count()):
            if "Text Editor" in picker.itemText(i) and "Документ" in picker.itemText(i):
                picker.setCurrentIndex(i)
                break
        for button in window.findChildren(QPushButton):
            if button.text() == pending[0] and button.isEnabled():
                pending.pop(0)
                button.click()
                return

    assert any("TextEditor" in item["id"] for item in appmenu.catalog())
    timer = QTimer()
    timer.timeout.connect(respond)
    timer.start(140)
    QTimer.singleShot(30000, app.quit)
    QTimer.singleShot(
        100, lambda: threading.Thread(target=actions, daemon=True).start()
    )
    app.exec()
    assert not pending and len(results) == 3
    assert (
        "отменено" in results[0]
        and "вставлен" in results[1]
        and "выделил" in results[2]
    )
    print("Fedora + Wayland + GNOME Text Editor OK", time.monotonic())


if __name__ == "__main__":
    main()

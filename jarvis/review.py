"""Desktop-only review dialog. HTTP clients cannot approve a pilot request."""

import base64
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
)

from . import pilot, windows


def select(view, task, steps):
    adapter = windows.adapter()
    items = [w for w in adapter.windows() if w.pid != os.getpid() and w.pid > 0]
    if not items:
        raise ValueError("Сначала откройте нужное приложение и документ.")
    dialog = QDialog(view)
    dialog.setWindowTitle("Джарвис · Проверка действия")
    dialog.resize(540, 370)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Выберите окно. Проверьте запрос и все шаги."))
    picker = QComboBox()
    picker.setPlaceholderText("Выбрать приложение…")
    for w in items:
        picker.addItem(f"{w.title}   ·   PID {w.pid}")
    picker.setCurrentIndex(-1)
    layout.addWidget(picker)
    lines = [task, ""]
    if steps:
        lines.extend(
            f"{i}. {pilot.LABELS[action]}{(' — ' + text) if text else ''}"
            for i, (action, text) in enumerate(steps, 1)
        )
        if any(text for _, text in steps):
            lines.append(
                "\nТекст заменит буфер обмена. Проверьте выбранное поле. Не выбирайте консоль или поле пароля."
            )
    else:
        lines.append(
            "Разовый снимок выбранного окна для локальной Qwen3-VL. Уберите личные данные и перекрывающие окна. Снимок не отправляется в облако."
        )
    preview = QPlainTextEdit()
    preview.setReadOnly(True)
    preview.setPlainText("\n".join(lines))
    layout.addWidget(preview)
    buttons = QDialogButtonBox()
    cancel = buttons.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
    approve = buttons.addButton(
        "Выполнить" if steps else "Сделать снимок",
        QDialogButtonBox.ButtonRole.AcceptRole,
    )
    approve.setEnabled(False)
    approve.setAutoDefault(False)
    cancel.setDefault(True)
    picker.currentIndexChanged.connect(lambda index: approve.setEnabled(index >= 0))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    QTimer.singleShot(90000, dialog, dialog.reject)
    ok = dialog.exec()
    index = picker.currentIndex()
    dialog.deleteLater()
    if not ok or index < 0:
        raise ValueError("Действие отменено.")
    target = items[index]
    if target not in adapter.windows():
        raise ValueError("Окно изменилось. Повторите запрос.")
    return adapter, target


def capture(view, adapter, target):
    pilot.execute(adapter, target, (("focus", ""),), None, QTest.qWait)
    if adapter.active() != target:
        raise ValueError("Фокус изменился. Снимок отменён.")
    if sys.platform == "darwin":
        with tempfile.TemporaryDirectory() as folder:
            name = str(Path(folder) / "window.png")
            subprocess.run(
                ["/usr/sbin/screencapture", "-x", "-l", str(target.handle), name],
                check=True,
                timeout=10,
            )
            picture = QPixmap(name)
    else:
        picture = view.screen().grabWindow(target.handle)
    if picture.isNull() or adapter.active() != target:
        raise ValueError("Не удалось получить снимок выбранного окна.")
    if picture.width() > 960 or picture.height() > 720:
        picture = picture.scaled(
            960,
            720,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not picture.save(buffer, "JPEG", 86):
        raise ValueError("Не удалось подготовить изображение.")
    return base64.b64encode(buffer.data().data()).decode("ascii")


class Review(QObject):
    requested = Signal(object)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.requested.connect(self.handle)
        self.lock = threading.Lock()

    def submit(self, task, steps):
        if not self.lock.acquire(blocking=False):
            raise ValueError("Завершите предыдущую проверку.")
        try:
            job = {"task": task, "steps": steps, "done": threading.Event()}
            self.requested.emit(job)
            job["done"].wait()
            if "error" in job:
                raise ValueError(job["error"])
            return job["result"]
        finally:
            self.lock.release()

    @Slot(object)
    def handle(self, job):
        try:
            steps = job["steps"]
            adapter, target = select(self.view, job["task"], steps)
            if steps:
                job["result"] = pilot.execute(
                    adapter, target, steps, QApplication.clipboard(), QTest.qWait
                )
            else:
                job["result"] = capture(self.view, adapter, target)
        except ValueError as exc:
            job["error"] = str(exc)
        except Exception:  # noqa: BLE001 - native OS APIs may raise library-specific exceptions
            job["error"] = (
                "Операционная система не предоставила доступ к окну. Проверьте разрешения и тип сеанса."
            )
        finally:
            job["done"].set()

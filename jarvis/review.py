"""Desktop-only review dialog. HTTP clients cannot approve a pilot request."""

import base64
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from . import appmenu, linux, pilot, tasks, windows


def execute_dialog(dialog):
    tasks.checkpoint()
    job = tasks.current.get()
    timer = QTimer(dialog)
    if job:
        timer.timeout.connect(lambda: dialog.reject() if job.stop.is_set() else None)
        timer.start(80)
    try:
        return dialog.exec()
    finally:
        timer.stop()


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
    ok = execute_dialog(dialog)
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
    return encode(picture)


def encode(picture):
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


def manual(view, task, steps):
    """Wayland keeps focus and screenshots under the user's control."""
    if not steps:
        path, _ = QFileDialog.getOpenFileName(
            view,
            "Выберите снимок для локальной Qwen3-VL",
            "",
            "Снимки экрана (*.png *.jpg *.jpeg *.webp)",
        )
        if not path:
            raise ValueError("Выбор снимка отменён.")
        reader = QImageReader(path)
        size = reader.size()
        if (
            reader.format().data() not in (b"png", b"jpeg", b"webp")
            or not size.isValid()
            or size.width() * size.height() > 40_000_000
        ):
            raise ValueError("Выберите снимок PNG, JPEG или WebP до 40 мегапикселей.")
        picture = QPixmap.fromImage(reader.read())
        if picture.isNull():
            raise ValueError("Не удалось прочитать снимок.")
    elif len(steps) != 1 or steps[0][0] not in ("find", "paste"):
        raise ValueError(
            "Не найден доступный элемент Wayland. Откройте нужное окно и запросите одно действие. Программа должна поддерживать AT-SPI."
        )

    dialog = QMessageBox(view)
    dialog.setWindowTitle("Джарвис · Выбор действия")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    cancel = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(cancel)
    if steps:
        action, text = steps[0]
        shortcut = "Ctrl+F, затем Ctrl+V" if action == "find" else "Ctrl+V"
        dialog.setText("Заменить содержимое буфера обмена?\n\n" + text)
        dialog.setInformativeText("В нужном окне нажмите " + shortcut + ".")
        label = "Скопировать"
    else:
        dialog.setIconPixmap(
            picture.scaled(260, 200, Qt.AspectRatioMode.KeepAspectRatio)
        )
        dialog.setText("Передать выбранный снимок локальной Qwen3-VL?")
        dialog.setInformativeText(task)
        label = "Анализировать"
    ok = dialog.addButton(label, QMessageBox.ButtonRole.AcceptRole)
    ok.setAutoDefault(False)
    QTimer.singleShot(90000, dialog, dialog.reject)
    execute_dialog(dialog)
    accepted = dialog.clickedButton() == ok
    dialog.deleteLater()
    if not accepted:
        raise ValueError("Действие отменено.")
    if not steps:
        return encode(picture)
    clipboard = QApplication.clipboard()
    tasks.checkpoint()
    clipboard.setText(text)
    if not clipboard.ownsClipboard():
        raise ValueError(
            "Wayland не разрешил копирование. Проверьте буфер обмена и повторите запрос."
        )
    return "Текст скопирован. Перейдите в нужное окно и нажмите " + shortcut + "."


def choose_field(view, task, step, targets):
    action, text = step
    dialog = QDialog(view)
    dialog.setWindowTitle("Джарвис · Выбор действия")
    dialog.resize(540, 335)
    layout = QVBoxLayout(dialog)
    layout.addWidget(
        QLabel("Выберите окно и элемент. Проверьте действие перед запуском.")
    )
    picker = QComboBox()
    picker.setPlaceholderText("Выбрать поле или окно…")
    for item in targets:
        picker.addItem(item["label"])
    picker.setCurrentIndex(-1)
    layout.addWidget(picker)
    preview = QPlainTextEdit()
    preview.setReadOnly(True)
    detail = (
        "Поиск читает текст выбранного поля локально."
        if action == "find"
        else "Действие будет выполнено только в выбранном элементе."
    )
    if action == "press":
        detail = (
            "Нажатие может изменить данные. Проверьте приложение и надпись на кнопке."
        )
        picker.currentIndexChanged.connect(
            lambda i: (
                preview.setPlainText(
                    task
                    + "\n\n"
                    + detail
                    + "\n\n"
                    + targets[i]["app"]
                    + " — "
                    + targets[i]["name"]
                )
                if i >= 0
                else None
            )
        )
    preview.setPlainText(
        task
        + "\n\n"
        + (pilot.LABELS | pilot.DIRECT)[action]
        + "\n"
        + text
        + "\n\n"
        + detail
    )
    layout.addWidget(preview)
    buttons = QDialogButtonBox()
    cancel = buttons.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
    cancel.setDefault(True)
    approve = buttons.addButton("Выполнить", QDialogButtonBox.ButtonRole.AcceptRole)
    approve.setAutoDefault(False)
    approve.setEnabled(False)
    picker.currentIndexChanged.connect(lambda index: approve.setEnabled(index >= 0))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    refresh = buttons.addButton("Обновить", QDialogButtonBox.ButtonRole.ActionRole)
    refresh.setAutoDefault(False)
    refresh.clicked.connect(lambda: dialog.done(3))
    if action in ("find", "paste"):
        copy = buttons.addButton("Через буфер", QDialogButtonBox.ButtonRole.ActionRole)
        copy.setAutoDefault(False)
        copy.clicked.connect(lambda: dialog.done(2))
    layout.addWidget(buttons)
    QTimer.singleShot(90000, dialog, dialog.reject)
    code = execute_dialog(dialog)
    index = picker.currentIndex()
    dialog.deleteLater()
    if code == 3:
        return "refresh"
    if code == 2:
        return None
    if code != 1 or index < 0:
        raise ValueError("Действие отменено.")
    return targets[index]["key"]


class Review(QObject):
    requested = Signal(object)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.requested.connect(self.handle)
        self.lock = threading.Lock()

    def confirm(self, text, accept):
        return self._decision({"text": text, "accept": accept})

    def choose_close(self, titles):
        return self._decision({"titles": titles})

    def _decision(self, details):
        if not self.lock.acquire(blocking=False):
            raise ValueError("Завершите предыдущую проверку.")
        try:
            event = threading.Event()
            job = {"decision": details, "done": event}
            self.dispatch(job)
            if "error" in job:
                raise ValueError(job["error"])
            return job["result"]
        finally:
            self.lock.release()

    def dispatch(self, job):
        tasks.checkpoint("Жду подтверждения в окне Джарвиса")
        job["run"] = tasks.current.get()
        self.requested.emit(job)
        job["done"].wait()
        tasks.checkpoint()

    def submit(self, task, steps):
        if not steps:
            return self._submit(task, steps)
        if len(steps) == 1:
            return self.checked(task, steps[0], False)
        plan = "\n".join(
            f"{i}. {pilot.LABELS[action]} {text}".rstrip()
            for i, (action, text) in enumerate(steps, 1)
        )
        return pilot.run_steps(
            steps,
            lambda step, label, more: self.checked(
                f"{task}\n{plan}\n\n{label}", step, more
            ),
        )

    def checked(self, task, step, more):
        outcome = self._submit(task, (step,))
        tasks.checkpoint()
        if not outcome["verified"]:
            if not self.confirm(
                outcome["text"] + "\nШаг выполнен правильно?",
                "Да, продолжить" if more else "Да, выполнено",
            ):
                raise ValueError("Результат не подтверждён.")
            return "Результат подтверждён пользователем."
        return outcome["text"]

    def _submit(self, task, steps):
        tasks.checkpoint("Проверяю доступные окна")
        if not self.lock.acquire(blocking=False):
            raise ValueError("Завершите предыдущую проверку.")
        try:
            job = {"task": task, "steps": steps, "done": threading.Event()}
            while True:
                if len(steps) == 1 and (linux.wayland() or steps[0][0] in pilot.DIRECT):
                    try:
                        job["targets"] = appmenu.call(
                            "targets", action=steps[0][0], skip=os.getpid()
                        )
                    except ValueError:
                        job["targets"] = []
                    action, text = steps[0]
                    if action == "press" and text:
                        job["targets"] = [
                            t
                            for t in job["targets"]
                            if t["name"].strip().casefold() == text.casefold()
                        ]
                        if not job["targets"]:
                            raise ValueError(
                                "Кнопку с таким названием не вижу. Скажите «Покажи кнопки» и выберите её из списка."
                            )
                    if action in pilot.DIRECT and not job["targets"]:
                        raise ValueError(
                            "Программы не предоставили подходящий элемент через AT-SPI. Откройте нужное окно и повторите запрос."
                        )
                job["done"].clear()
                self.dispatch(job)
                if job.get("approved") != "refresh":
                    break
                job.pop("approved")
            if "error" in job:
                raise ValueError(job["error"])
            if "approved" in job:
                action, text = steps[0]
                try:
                    tasks.checkpoint("Выполняю действие и проверяю результат")
                    outcome = appmenu.call(
                        "apply",
                        action=action,
                        text=text,
                        key=job["approved"],
                        skip=os.getpid(),
                    )
                except tasks.Cancelled:
                    raise
                except ValueError as exc:
                    raise ValueError(
                        "Нет подтверждения от программы. Проверьте результат перед повтором."
                    ) from exc
                if isinstance(outcome, str):
                    raise ValueError(outcome)
                return outcome
            if steps:
                return {"verified": steps[0][0] == "focus", "text": job["result"]}
            return job["result"]
        finally:
            self.lock.release()

    @Slot(object)
    def handle(self, job):
        token = tasks.current.set(job.get("run"))
        try:
            tasks.checkpoint()
            if details := job.get("decision"):
                if "titles" in details:
                    dialog = QDialog(self.view)
                    layout = QVBoxLayout(dialog)
                    layout.addWidget(
                        QLabel("Какое окно закрыть? Сначала сохраните работу.")
                    )
                    picker = QComboBox()
                    picker.addItems(details["titles"])
                    picker.setCurrentIndex(-1 if len(details["titles"]) > 1 else 0)
                    layout.addWidget(picker)
                    buttons = QDialogButtonBox()
                    buttons.addButton(
                        "Отмена", QDialogButtonBox.ButtonRole.RejectRole
                    ).setDefault(True)
                    ok = buttons.addButton(
                        "Закрыть окно", QDialogButtonBox.ButtonRole.AcceptRole
                    )
                    ok.setAutoDefault(False)
                    ok.setEnabled(picker.currentIndex() >= 0)
                    picker.currentIndexChanged.connect(
                        lambda index: ok.setEnabled(index >= 0)
                    )
                    buttons.accepted.connect(dialog.accept)
                    buttons.rejected.connect(dialog.reject)
                    layout.addWidget(buttons)
                    QTimer.singleShot(90000, dialog, dialog.reject)
                    job["result"] = (
                        picker.currentIndex()
                        if execute_dialog(dialog) and picker.currentIndex() >= 0
                        else None
                    )
                else:
                    dialog = QMessageBox(self.view)
                    dialog.setTextFormat(Qt.TextFormat.PlainText)
                    dialog.setText(details["text"])
                    ok = dialog.addButton(
                        details["accept"], QMessageBox.ButtonRole.AcceptRole
                    )
                    ok.setAutoDefault(False)
                    dialog.setDefaultButton(
                        dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
                    )
                    QTimer.singleShot(90000, dialog, dialog.reject)
                    execute_dialog(dialog)
                    job["result"] = dialog.clickedButton() == ok
                dialog.deleteLater()
                return
            steps = job["steps"]
            if linux.wayland() or job.get("targets"):
                if job.get("targets"):
                    selected = choose_field(
                        self.view, job["task"], steps[0], job["targets"]
                    )
                    if selected is not None:
                        job["approved"] = selected
                        return
                job["result"] = manual(self.view, job["task"], steps)
                return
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
            tasks.current.reset(token)
            job["done"].set()

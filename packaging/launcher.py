#!/usr/bin/python3
"""Bootstrap user-local Qt and speech dependencies on first desktop launch."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def runtime(root):
    data = (
        Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "jarvis-ai"
    )
    version = hashlib.sha256((root / "requirements.txt").read_bytes()).hexdigest()[:10]
    return data / f"runtime-{sys.implementation.cache_tag}-{version}"


def install(target, root, log):
    def run(*command):
        subprocess.run(
            command, stdout=log, stderr=subprocess.STDOUT, check=True, cwd=root
        )

    run(sys.executable, "-m", "venv", str(target))
    python = str(target / "bin/python")
    run(
        python,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-cache-dir",
        "-r",
        "requirements.txt",
    )
    run(python, "-c", "import jarvis.desktop")
    run(python, "-m", "jarvis.voice")
    run(python, "-m", "jarvis.speech")
    (target / "ready").touch()


def first_run(target, root):
    import threading
    import tkinter as tk
    from tkinter import messagebox, ttk

    window = tk.Tk()
    window.title("Джарвис · Первый запуск")
    window.resizable(False, False)
    box = ttk.Frame(window, padding=24)
    box.pack()
    ttk.Label(box, text="Подготовка Jarvis AI", font=("Sans", 16, "bold")).pack(
        anchor="w"
    )
    label = ttk.Label(
        box,
        wraplength=390,
        justify="left",
        text="Для окна и голосового чата нужно скачать Qt, Vosk и Piper из PyPI, модели речи с alphacephei.com и Hugging Face (около 490 МБ). Файлы установятся в личную папку. Ollama устанавливается отдельно.",
    )
    label.pack(pady=18)
    progress = ttk.Progressbar(box, mode="indeterminate", length=390)
    progress.pack(pady=6)
    errors = []

    def download():
        try:
            with tempfile.TemporaryFile() as log:
                try:
                    install(target, root, log)
                except subprocess.CalledProcessError:
                    log.seek(0)
                    errors.append(log.read()[-600:].decode(errors="replace"))
        except OSError as exc:
            errors.append(str(exc))

    def start():
        button.config(state="disabled")
        label.config(
            text="Скачиваю компоненты и проверяю модель. Это может занять несколько минут…"
        )
        progress.start(15)
        worker = threading.Thread(target=download)
        worker.start()
        window.protocol("WM_DELETE_WINDOW", lambda: None)

        def check():
            if worker.is_alive():
                window.after(250, check)
                return
            progress.stop()
            if errors:
                messagebox.showerror(
                    "Установка не завершена",
                    "Проверьте интернет и свободное место. Затем откройте Джарвиса снова.\n\n"
                    + errors[0],
                    parent=window,
                )
            window.destroy()

        check()

    button = ttk.Button(box, text="Скачать и запустить", command=start)
    button.pack(anchor="e", pady=8)
    window.mainloop()


def main():
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    os.chdir(root)
    target = runtime(root)
    args = sys.argv[1:]
    if not (3, 10) <= sys.version_info[:2] < (3, 15):
        raise SystemExit("Для Jarvis AI требуется Python 3.10–3.14.")
    if args == ["--setup"]:
        if not (target / "ready").exists():
            install(target, root, sys.stdout)
        else:
            subprocess.run(
                [str(target / "bin/python"), "-m", "jarvis.voice"], check=True, cwd=root
            )
        print("Джарвис готов. Запустите jarvis-ai.")
        return
    if not (target / "ready").exists():
        if not os.getenv("DISPLAY"):
            raise SystemExit(
                "Для первой установки без XWayland выполните jarvis-ai --setup"
            )
        first_run(target, root)
    if (target / "ready").exists():
        python = str(target / "bin/python")
        os.execv(python, [python, "-m", "jarvis", *(args or ["--desktop"])])


if __name__ == "__main__":
    main()

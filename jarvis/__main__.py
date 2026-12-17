"""Local desktop server for Jarvis AI."""

import argparse
import importlib.util
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import appmenu, assistant, brain, journal, linux, online, speech, storage, voice
from .weather import Weather

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/" + p.name: p
    for p in STATIC.iterdir()
    if p.suffix in (".js", ".css", ".svg", ".webp")
}
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")


class Server(ThreadingHTTPServer):
    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.token = secrets.token_urlsafe(32)
        self.entry = "/"
        self.review = None
        self.weather = Weather()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, status=200, kind="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; media-src blob:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send({}, 403)
        if self.path == self.server.entry:
            return self.send(
                INDEX.replace("__TOKEN__", self.server.token).encode(),
                kind="text/html; charset=utf-8",
            )
        if file := ASSETS.get(self.path):
            return self.send(
                file.read_bytes(),
                kind={
                    ".js": "text/javascript",
                    ".css": "text/css",
                    ".svg": "image/svg+xml",
                    ".webp": "image/webp",
                }[file.suffix],
            )
        self.send({}, 404)

    def do_POST(self):
        host = self.server.host
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("X-Jarvis") != self.server.token
        ):
            return self.send({}, 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (1_000_000 if self.path == "/listen" else 65536):
                return self.send({}, 413)
            raw = self.rfile.read(size)
            if self.path == "/listen":
                return self.send({"text": voice.recognize(raw)})
            data = json.loads(raw)
            if not isinstance(data, dict):
                return self.send({}, 400)
            if self.path == "/apps" and sys.platform.startswith("linux"):
                try:
                    return self.send({"apps": appmenu.catalog()})
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 503)
            if self.path in ("/history", "/profile"):
                try:
                    if self.path == "/history":
                        return self.send(journal.library(data))
                    return self.send(
                        journal.update(data) if data else journal.profile()
                    )
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/speech":
                try:
                    speech.configure(data.get("voice"), data.get("speed"))
                    return self.send(speech.status())
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/status":
                status = brain.probe()
                sound = speech.status()
                return self.send(
                    {
                        "models": list(
                            dict.fromkeys([*brain.MODELS, *status["available"]])
                        ),
                        "ollama": status,
                        "desktop": self.server.review is not None,
                        "platform": sys.platform,
                        "distribution": linux.distribution()
                        if sys.platform.startswith("linux")
                        else None,
                        "wayland": linux.wayland(),
                        "default": brain.DEFAULT,
                        "available": status["available"],
                        "tts": sound["system"] or sound["voice"] in sound["installed"],
                        "speech": sound,
                        "stt": bool(
                            importlib.util.find_spec("vosk")
                            and (
                                storage.data_dir() / voice.NAME / "am/final.mdl"
                            ).exists()
                        ),
                    }
                )
            if self.path == "/download":
                try:
                    brain.download(data.get("model"))
                    return self.send({"done": True})
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/weather":
                try:
                    return self.send({"report": self.server.weather.update(data)})
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/events":
                return self.send(storage.pop_due())
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 4000:
                return self.send({}, 400)
            if self.path == "/speak":
                return self.send(speech.render(text), kind="audio/wav")
            if self.path == "/ask":
                model = data.get("model", brain.DEFAULT)
                history = data.get("history", [])
                if (
                    model != online.ROUTER and not brain.local_name(model)
                ) or not isinstance(history, list):
                    return self.send({}, 400)
                if (
                    "chat" in data
                    and data["chat"] is not None
                    and not journal.valid_id(data["chat"])
                ):
                    return self.send({}, 400)
                profile = journal.profile() if "chat" in data else None
                result = assistant.reply(
                    text.strip(),
                    history,
                    model,
                    self.server.weather,
                    key=data.get("key"),
                    review=self.server.review,
                    profile=profile,
                )
                if profile and profile["history"] and data.get("save") is True:
                    try:
                        result["chat"] = journal.append(
                            data["chat"], text.strip(), result
                        )
                    except (ValueError, sqlite3.Error, OSError):
                        result["save_error"] = True
                return self.send(result)
            self.send({}, 404)
        except sqlite3.Error:
            return self.send(
                {
                    "error": "Не удалось открыть историю. Проверьте доступ к файлу базы данных."
                },
                503,
            )
        except (ValueError, TypeError):
            self.send({}, 400)
        except (OSError, ImportError, RuntimeError, subprocess.SubprocessError):
            self.send({"error": "Проверьте установку компонентов Jarvis AI."}, 503)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Джарвис · Jarvis AI")
    parser.add_argument(
        "--no-browser", action="store_true", help="не открывать браузер"
    )
    parser.add_argument(
        "--browser", action="store_true", help="открыть обычный браузер"
    )
    parser.add_argument("--desktop", action="store_true", help="открыть приложение Qt")
    parser.add_argument("--port", type=int, default=0, help="порт на 127.0.0.1")
    parser.add_argument("--ask", help="один запрос без интерфейса")
    parser.add_argument(
        "--diagnose", action="store_true", help="проверить Ollama и озвучку"
    )
    args = parser.parse_args()
    if args.diagnose:
        status = brain.probe()
        sound = speech.status()
        if sys.platform.startswith("linux"):
            print(
                linux.distribution(),
                "Wayland"
                if linux.wayland()
                else "X11"
                if os.getenv("DISPLAY")
                else "нет графического сеанса",
            )
            try:
                print("Программ в меню —", len(appmenu.catalog()))
                if linux.wayland():
                    print("AT-SPI, доступных приложений —", appmenu.call("check"))
            except ValueError:
                print(
                    "Проверьте сеанс рабочего стола. На Fedora нужны python3-gobject-base, gobject-introspection и at-spi2-core."
                )
        print(status["detail"])
        print("Локальные модели —", ", ".join(status["available"]) or "нет")
        print(
            "Нейроголоса —",
            ", ".join(speech.VOICES[key][0] for key in sound["installed"]) or "нет",
        )
        return
    if args.ask:
        available = brain.available()
        model = (
            brain.DEFAULT
            if brain.DEFAULT in available or not available
            else available[0]
        )
        print(assistant.reply(args.ask, [], model)["text"])
        return
    with Server(args.port) as server:
        if not args.no_browser and not args.browser:
            if importlib.util.find_spec("PySide6"):
                from .desktop import run

                server.entry = "/" + secrets.token_urlsafe(32)
                return run(server, STATIC / "mark.svg")
            if args.desktop:
                parser.error("Запустите install.py для установки Qt.")
        url = "http://" + server.host
        print(f"Джарвис запущен — {url}\nДля выхода нажмите Ctrl+C.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

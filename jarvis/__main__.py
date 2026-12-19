"""Local desktop server for Jarvis AI."""

import argparse
import http.client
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

from . import (
    appmenu,
    assistant,
    brain,
    journal,
    linux,
    macapps,
    online,
    pilot,
    routines,
    running,
    speech,
    storage,
    tasks,
    updates,
    voice,
)
from .accounts import Accounts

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
        self.accounts = Accounts()
        self.jobs = tasks.Registry()

    def service_actions(self):
        self.jobs.check_connections()

    def server_close(self):
        self.jobs.stop_all()
        super().server_close()

    @property
    def weather(self):
        return self.accounts.primary_weather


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
            if (
                not 0
                < size
                <= (1_000_000 if self.path in ("/listen", "/listen-stop") else 65536)
            ):
                return self.send({}, 413)
            raw = self.rfile.read(size)
            token = self.headers.get("X-Account", "")
            if self.path == "/accounts":
                try:
                    request = json.loads(raw)
                    if not isinstance(request, dict):
                        return self.send({}, 400)
                    return self.send(self.server.accounts.handle(request, token))
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            session = self.server.accounts.resolve(token)
            if not session:
                return self.send({"error": "Войдите в аккаунт."}, 401)
            account, weather = session
            storage.account.set(account)
            if self.path == "/listen-stop":
                if identifier := self.headers.get("X-Job"):
                    job = self.server.jobs.listening((account, token), identifier)
                    final = self.headers.get("X-Final") == "1"
                    with job.voice_lock:
                        if self.headers.get("X-First") == "1":
                            job.detector = voice.StopDetector(
                                journal.profile()["language"]
                            )
                        if not job.detector:
                            raise ValueError("Нет начала фразы.")
                        result = job.detector.feed(raw, final)
                        if final:
                            job.detector = None
                            if result["stop"]:
                                job.stop.set()
                    return self.send(result)
                return self.send(
                    {
                        "stop": voice.recognize(
                            raw, journal.profile()["language"], stop_only=True
                        )
                    }
                )
            if self.path == "/listen":
                return self.send(
                    {"text": voice.recognize(raw, journal.profile()["language"])}
                )
            data = json.loads(raw)
            if not isinstance(data, dict):
                return self.send({}, 400)
            owner = account, token
            if self.path in ("/task", "/routines"):
                try:
                    if self.path == "/task":
                        return self.send(self.server.jobs.control(owner, data))
                    return self.send(routines.manage(data))
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/pilot":
                # A preview is data, never approval. Revalidate under current desktop
                # capabilities and require the usual Qt review for each step.
                if set(data) != {"job", "steps"} or not isinstance(data["job"], str):
                    return self.send({}, 400)
                try:
                    with self.server.jobs.run(owner, data["job"], self.connection):
                        steps = pilot.validate(data["steps"])
                        if not self.server.review:
                            raise ValueError(
                                "Для выполнения плана откройте приложение Qt."
                            )
                        result = self.server.review.submit(
                            "План из предпросмотра", steps
                        )
                    return self.send(
                        {"source": "Пилот", "private": True, "text": result}
                    )
                except tasks.Cancelled as exc:
                    return self.send({"cancelled": True, "text": str(exc)})
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/updates":
                try:
                    if data.get("action") == "system" and sys.platform.startswith(
                        "linux"
                    ):
                        return self.send({"message": updates.system_updates()})
                    release = updates.check()
                    if data.get("action") == "install":
                        if not self.server.review or release["version"] != data.get(
                            "version"
                        ):
                            raise ValueError("Проверьте версию в приложении Джарвис.")
                        return self.send(
                            {"message": updates.install(release, self.server.review)}
                        )
                    return self.send(release)
                except (ValueError, subprocess.SubprocessError, OSError) as exc:
                    return self.send(
                        {"error": str(exc) or "Ошибка проверки выпуска."}, 400
                    )
            if self.path == "/apps" and (
                sys.platform.startswith("linux") or sys.platform == "darwin"
            ):
                try:
                    if data:
                        identifier = data.pop("job", None)
                        if set(data) != {"launch"}:
                            return self.send({}, 400)
                        try:
                            with self.server.jobs.run(
                                owner, identifier, self.connection
                            ):
                                message = appmenu.select_app(data["launch"])
                        except tasks.Cancelled as exc:
                            return self.send({"cancelled": True, "text": str(exc)})
                        except ValueError as exc:
                            return self.send({"error": str(exc)}, 400)
                        return self.send(
                            {"source": "Приложения", "private": True, "text": message}
                        )
                    mac = sys.platform == "darwin"
                    processes = (
                        {key for key, _ in macapps.running().values()}
                        if mac
                        else running.active_names()
                    )
                    return self.send(
                        {
                            "apps": [
                                {
                                    **appmenu.option(a),
                                    "base": a["base"],
                                    "aliases": appmenu.aliases(a),
                                    "active": a["id"] in processes
                                    if mac
                                    else running.is_running(a, processes),
                                }
                                for a in (
                                    appmenu.catalog() if mac else appmenu.preview()
                                )
                            ]
                        }
                    )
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
            if self.path == "/recognition":
                try:
                    voice.install("en")
                    return self.send({"english": voice.ready("en")})
                except (ValueError, OSError, http.client.HTTPException):
                    return self.send(
                        {
                            "error": "Не удалось скачать английскую модель Vosk. Проверьте сеть."
                        },
                        400,
                    )
            if self.path == "/speech":
                try:
                    speech.configure(
                        data.get("voice"), data.get("speed"), data.get("english", "")
                    )
                    return self.send(speech.status())
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
            if self.path == "/warmup" and sys.platform == "darwin":
                voice.preload()
                return self.send({})
            if self.path == "/status":
                quick = sys.platform == "darwin" and data.get("quick") is True
                status = (
                    {"available": [], "connected": False, "detail": "Проверяю Ollama…"}
                    if quick
                    else brain.probe()
                )
                sound = speech.status(quick=quick)
                return self.send(
                    {
                        "quick": quick,
                        "models": list(
                            dict.fromkeys([*brain.MODELS, *status["available"]])
                        ),
                        "ollama": status,
                        "desktop": self.server.review is not None,
                        "version": updates.VERSION,
                        "fedora": sys.platform.startswith("linux")
                        and Path("/usr/bin/dnf").exists(),
                        "platform": sys.platform,
                        "distribution": linux.distribution()
                        if sys.platform.startswith("linux")
                        else None,
                        "wayland": linux.wayland(),
                        "default": status.get("auto", brain.DEFAULT),
                        "available": status["available"],
                        "tts": sound["system"] or sound["voice"] in sound["installed"],
                        "speech": sound,
                        "english": voice.ready("en"),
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
                    return self.send({"report": weather.update(data)})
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
                try:
                    with self.server.jobs.run(owner, data.get("job"), self.connection):
                        result = assistant.reply(
                            text.strip(),
                            history,
                            model,
                            weather,
                            key=data.get("key"),
                            review=self.server.review,
                            profile=profile,
                            routine=data.get("routine"),
                        )
                except tasks.Cancelled as exc:
                    return self.send(
                        {
                            "text": str(exc),
                            "private": True,
                            "cancelled": True,
                            "source": "Система",
                        }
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
        except (BrokenPipeError, ConnectionResetError):
            # The user can interrupt a pending speech request.
            return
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
    parser.add_argument(
        "--update", action="store_true", help="проверить и установить обновление Fedora"
    )
    args = parser.parse_args()
    if args.update:
        try:
            release = updates.check()
            print(
                f"Jarvis AI {updates.VERSION} · Последняя версия {release['version']}"
            )
            print(updates.install(release))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            parser.error(str(exc))
        return
    if args.diagnose:
        status = brain.probe()
        sound = speech.status()
        if sys.platform == "darwin":
            print("Приложения macOS —", len(macapps.catalog()))
            print("Голоса macOS —", ", ".join(sound["native"]["ru"]) or "системный")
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
        if status.get("auto"):
            print(
                f"ОЗУ {status['ram']} ГБ · Автовыбор {status['auto']} · Рекомендация {status['recommended']}"
            )
        print(status["detail"])
        print(
            "Языки Vosk —",
            ", ".join(lang for lang in voice.MODELS if voice.ready(lang)) or "нет",
        )
        print("Локальные модели —", ", ".join(status["available"]) or "нет")
        print(
            "Нейроголоса —",
            ", ".join(speech.VOICES[key][0] for key in sound["installed"]) or "нет",
        )
        return
    if args.ask:
        if not Accounts().resolve(""):
            parser.error("Для доступа к защищённому профилю войдите в приложении.")
        model = brain.probe().get("auto", brain.DEFAULT)
        print(assistant.reply(args.ask, [], model)["text"])
        return
    if sys.platform != "darwin":
        voice.preload()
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

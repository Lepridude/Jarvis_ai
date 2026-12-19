import http.client
import json
import plistlib
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jarvis import appmenu, assistant, macapps, online, platforms, speech, tasks
from jarvis.__main__ import Server


class MacTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="Jarvis Mac ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for override in (
            patch("sys.platform", "darwin"),
            patch("jarvis.macapps._cache", None),
            patch("jarvis.macapps.roots", return_value=(self.root,)),
            patch("jarvis.storage.data_dir", return_value=self.root),
            patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI")),
            patch(
                "jarvis.appmenu.call",
                side_effect=AssertionError("unexpected Linux bridge"),
            ),
        ):
            override.start()
            self.addCleanup(override.stop)
        self.app = self.bundle("Telegram", "ru.keepcoder.Telegram")
        self.bundle("Utilities/My App", "net.example.test")
        self.bundle("Safari", "com.apple.Safari")
        self.bundle("Xcode", "com.apple.dt.Xcode")
        self.bundle("Telegram.app/Helpers/Hidden", "net.example.helper")

    def bundle(self, name, key):
        path = self.root / (name + ".app")
        (path / "Contents").mkdir(parents=True, exist_ok=True)
        (path / "Contents/Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": key, "CFBundlePackageType": "APPL"})
        )
        return path

    @patch("jarvis.macapps.subprocess.run")
    def test_explicit_launch_in_two_languages(self, run):
        for phrase, target in [
            ("Джарвис, открой телеграм", self.app),
            ("Open Telegram", self.app),
            ("включи Сафари", self.root / "Safari.app"),
            ("запусти приложение икс код", self.root / "Xcode.app"),
            ("launch My App", self.root / "Utilities/My App.app"),
        ]:
            with self.subTest(phrase=phrase):
                result = assistant.reply(phrase, [], online.ROUTER)
                self.assertTrue(result["private"])
                run.assert_called_once_with(
                    ["/usr/bin/open", str(target)],
                    check=True,
                    timeout=6,
                    capture_output=True,
                )
                run.reset_mock()
        self.assertNotIn(
            "Hidden", assistant.reply("покажи приложения", [], online.ROUTER)["text"]
        )

    @patch("jarvis.macapps.subprocess.run")
    def test_choice_and_revalidation(self, run):
        self.bundle("Telegram Desktop", "org.telegram.desktop")
        result = assistant.reply("Открой телеграм", [], online.ROUTER)
        self.assertEqual(len(result["appChoices"]), 2)
        for query in (
            "открой телеграм; ls",
            "открой /Applications/Safari.app",
            "Открой телеграм и сделай что-то",
        ):
            assistant.reply(query, [], online.ROUTER)
        self.assertTrue(
            assistant.reply("открой Safar", [], online.ROUTER)["appChoices"]
        )
        choice = result["appChoices"][0]
        self.assertNotIn("path", choice)
        with self.assertRaises(ValueError):
            appmenu.select_app({**choice, "path": str(self.app)})
        self.bundle(choice["name"], "org.changed.app")
        with self.assertRaises(ValueError):
            appmenu.select_app(choice)
        run.assert_not_called()

    @patch(
        "jarvis.macapps.running",
        return_value={123: ("ru.keepcoder.Telegram", "Telegram")},
    )
    @patch("jarvis.macapps.windows.Mac")
    @patch("jarvis.macapps.tasks.pause")
    @patch("jarvis.macapps.subprocess.run")
    def test_verify_window_before_next_step(self, run, pause, adapter, processes):
        review = Mock()
        adapter.return_value.windows.return_value = [Mock(pid=321)]
        result = assistant.reply(
            "Открой Telegram и вставь тест", [], online.ROUTER, review=review
        )
        self.assertIn("остановлены", result["text"])
        review.submit.assert_not_called()
        adapter.return_value.windows.return_value = [Mock(pid=123)]
        assistant.reply(
            "Открой Telegram и вставь тест", [], online.ROUTER, review=review
        )
        review.submit.assert_called_once()
        self.assertEqual(run.call_count, 2)

    @patch(
        "jarvis.macapps.subprocess.run",
        side_effect=subprocess.TimeoutExpired("open", 6),
    )
    def test_error_and_cancellation(self, run):
        result = assistant.reply("открой Telegram", [], online.ROUTER)
        self.assertIn("macOS не открыла", result["text"])
        job = tasks.Job()
        with tasks.bind(job), self.assertRaises(tasks.Cancelled):
            job.stop.set()
            appmenu.open_app("Телеграм")
        run.assert_called_once()

    @patch("jarvis.brain.probe", side_effect=AssertionError("blocking probe"))
    @patch(
        "jarvis.macapps.running",
        return_value={123: ("ru.keepcoder.Telegram", "Telegram")},
    )
    @patch("jarvis.macapps.subprocess.run")
    def test_local_startup_does_not_wait_for_ollama_or_say(self, run, running, probe):
        with Server() as server:
            worker = threading.Thread(
                target=server.serve_forever, args=(0.02,), daemon=True
            )
            worker.start()

            def post(path, body):
                con = http.client.HTTPConnection(server.host, timeout=5)
                try:
                    con.request(
                        "POST",
                        path,
                        json.dumps(body),
                        {"Origin": "http://" + server.host, "X-Jarvis": server.token},
                    )
                    reply = con.getresponse()
                    self.assertEqual(reply.status, 200)
                    return json.loads(reply.read())
                finally:
                    con.close()

            try:
                status = post("/status", {"quick": True})
                self.assertTrue(status["quick"])
                self.assertTrue(status["speech"]["supported"])
                menu = post("/apps", {})["apps"]
                app = next(a for a in menu if a["name"] == "Telegram")
                self.assertTrue(app["active"])
                self.assertIn("телеграм", app["aliases"])
                self.assertNotIn("path", app)
                run.assert_not_called()
                post(
                    "/apps",
                    {
                        "launch": appmenu.option(app),
                        "job": post("/task", {"action": "begin"})["id"],
                    },
                )
                run.assert_called_once()
            finally:
                server.shutdown()

    @patch("jarvis.platforms.subprocess.run")
    def test_system_voices_and_language(self, run):
        platforms.mac_voices.cache_clear()
        self.addCleanup(platforms.mac_voices.cache_clear)
        run.return_value.stdout = b"Milena           ru_RU  # Hi\nYuri (Enhanced) ru_RU  # Hi\nAlex en_US # Hi\nOther fr_FR # Hi\n"
        self.assertEqual(
            platforms.mac_voices(),
            {"ru": ["Milena", "Yuri (Enhanced)"], "en": ["Alex"]},
        )
        speech.configure("mac:Yuri (Enhanced)", "fast", "mac:Alex")
        self.assertEqual(speech.settings(), ("mac:Yuri (Enhanced)", "fast", "mac:Alex"))
        for bad in ["mac:Missing", "mac:Alex", "mac:../../path"]:
            with self.assertRaises(ValueError):
                speech.configure(bad, "normal")
        with patch("pathlib.Path.read_bytes", return_value=b"wav"):
            for phrase, expected in [("Привет", "Yuri (Enhanced)"), ("Hello", "Alex")]:
                self.assertEqual(speech.render(phrase), b"wav")
                argv = run.call_args.args[0]
                self.assertEqual(
                    argv[:5], ["/usr/bin/say", "-v", expected, "-r", "210"]
                )
                self.assertNotIn(phrase, argv)
                self.assertEqual(run.call_args.kwargs["input"], phrase.encode())

    @patch("jarvis.speech.importlib.util.find_spec", return_value=object())
    def test_neural_voices_available_on_mac(self, spec):
        self.assertTrue(speech.supported())
        with patch("jarvis.speech.install") as install:
            speech.configure("denis", "normal", "alba")
            self.assertEqual(install.call_count, 2)
            self.assertEqual(speech.settings(), ("denis", "normal", "alba"))


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class NativeMac(unittest.TestCase):
    def test_discover_apple_apps(self):
        rows = macapps.catalog()
        self.assertTrue(appmenu.match("калькулятор", rows))
        self.assertTrue(appmenu.match("редактор", rows))
        self.assertTrue(
            appmenu.match("икс код", rows) or appmenu.match("терминал", rows)
        )
        self.assertIsInstance(macapps.running(), dict)

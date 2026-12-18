import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis import assistant, brain, calculator, linux, storage
from jarvis.__main__ import Server
from jarvis.assistant import instant


class Commands(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(
            os.environ, XDG_DATA_HOME=temp.name, HOME=temp.name, USERPROFILE=temp.name
        )
        env.start()
        self.addCleanup(env.stop)

    def test_russian(self):
        self.assertRegex(instant("Джарвис, который час?"), r"Сейчас \d\d:\d\d")
        self.assertEqual(instant("помощник посчитай два плюс три"), "Получается 5.")
        self.assertEqual(instant("Сколько будет (8 - 1) ^ 2?"), "Получается 49.")
        self.assertIn("ГиБ", instant("Состояние системы"))

    def test_calculator_limits(self):
        for expression in (
            "open('x')",
            "2**1000000",
            "__import__('os')",
            "9^9^9",
            "(1).__class__",
        ):
            with self.assertRaises(ValueError):
                calculator.calculate(expression)
        self.assertIn("Не могу", instant("1 / 0"))

    def test_notes(self):
        instant("Запомни купить чай")
        instant("Запомни купить чай")
        self.assertEqual(storage.memory_facts(), ["купить чай"])
        instant("Забудь купить чай")
        self.assertFalse(storage.memory_facts())

    def test_secrets(self):
        instant("Запомни пароль: тест")
        instant("напомни через минуту пароль тест")
        instant("напомни через одну минуту пароль тест")
        self.assertFalse(storage.memory_facts())
        self.assertFalse(storage.reminders())

    def test_reminder(self):
        self.assertIn("Напомню", instant("напомни мне через пять минут выпить воды"))
        self.assertIn("Напомню", instant("напомни в 23:59 проверить чай"))
        self.assertIn("чай", instant("Мои напоминания"))
        self.assertIn("отменено", instant("отмени напоминание один"))
        self.assertEqual(len(storage.reminders()), 1)
        self.assertFalse(storage.pop_due())
        with patch("jarvis.storage.time.time", return_value=time.time() + 2 * 86400):
            self.assertEqual(len(storage.pop_due()), 1)
            self.assertEqual(storage.pop_due(), [])

    def test_bad_reminder(self):
        instant("напомни в 26:00 проверить чай")
        instant("напомни через 0 минут проверить чай")
        self.assertEqual(storage.reminders(), [])

    def test_files(self):
        folder = self.root / "Документы"
        folder.mkdir()
        for name in ("Отчёт.pdf", ".отчёт", "отчёт.key", "отчёт пароли.txt"):
            (folder / name).touch()
        if os.name != "nt":
            (folder / "отчёт ссылка").symlink_to(folder / "Отчёт.pdf")
        self.assertEqual(
            instant("Найди файл отчёт"), "1. " + str(Path("Документы") / "Отчёт.pdf")
        )

    @patch("jarvis.linux.subprocess.Popen")
    @patch("jarvis.linux.shutil.which", return_value="/bin/kcalc")
    @patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "GNOME"})
    def test_app(self, which, popen):
        linux.desktop("открой калькулятор")
        self.assertEqual(popen.call_args.args[0], ["gnome-calculator"])
        linux.desktop("открой калькулятор; echo bad")
        self.assertEqual(popen.call_count, 1)

    @patch("jarvis.platforms.launch", return_value="Готово.")
    def test_sequence(self, action):
        instant("Пилот, открой редактор и запусти скрипт")
        action.assert_not_called()
        instant("Пилот, открой редактор и выключи звук")
        self.assertEqual(
            [call.args[0] for call in action.call_args_list],
            ["открой редактор", "выключи звук"],
        )

    @patch("jarvis.linux.subprocess.run")
    def test_media(self, run):
        with patch("jarvis.linux.shutil.which", return_value=None):
            linux.desktop("тише")
            self.assertEqual(
                run.call_args.args[0],
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
            )
        linux.desktop("пауза")
        self.assertEqual(run.call_args.args[0], ["playerctl", "pause"])

    @patch("jarvis.brain.ollama", side_effect=ConnectionRefusedError)
    def test_offline(self, ollama):
        assistant.reply("время", [], brain.DEFAULT)
        ollama.assert_not_called()
        self.assertIn("Нет соединения", brain.chat("тест", [], brain.DEFAULT))

    @patch("jarvis.linux.subprocess.Popen")
    @patch("jarvis.brain.ollama")
    def test_local_chat(self, client, popen):
        client.side_effect = [
            {"models": [{"name": brain.DEFAULT}]},
            {"message": {"content": "открой редактор"}},
        ]
        result = assistant.reply(
            "Что такое Linux?", [{"role": "system", "content": "bad"}], brain.DEFAULT
        )
        self.assertEqual(result["text"], "открой редактор")
        popen.assert_not_called()
        payload = client.call_args.args[1]
        self.assertEqual(len(payload["messages"]), 2)
        self.assertFalse(payload["think"])

    def test_remote_model(self):
        with self.assertRaises(ValueError):
            brain.chat("тест", [], "model:cloud")
        with patch(
            "jarvis.brain.ollama",
            return_value={
                "models": [{"name": brain.DEFAULT, "remote_host": "example.org"}]
            },
        ):
            self.assertEqual(brain.available(), [])


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, method, path, body=None, **change):
        conn = http.client.HTTPConnection(self.server.host, timeout=3)
        headers = {
            "Origin": "http://" + self.server.host,
            "X-Jarvis": self.server.token,
            **change,
        }
        try:
            conn.request(method, path, body=json.dumps(body), headers=headers)
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    def test_host_token_origin(self):
        self.assertEqual(self.request("GET", "/", Host="example.org")[0], 403)
        self.assertEqual(
            self.request("POST", "/ask", {}, Origin="https://example.org")[0], 403
        )
        self.assertEqual(
            self.request("POST", "/events", {}, **{"X-Jarvis": ""})[0], 403
        )
        self.assertEqual(self.request("GET", "/../README.md")[0], 404)

    @patch("sys.platform", "linux")
    @patch("jarvis.appmenu.start", return_value=True)
    @patch("jarvis.appmenu.catalog")
    def test_launch_from_catalog(self, catalog, start):
        item = {"id": "test.desktop", "name": "Test", "flatpak": False}
        app = dict(item, base="Test", bin="/usr/bin/test")
        catalog.return_value = [app]
        for choice in (None, {}, "test", dict(item, bin="test"), dict(item, flatpak=0)):
            self.assertEqual(self.request("POST", "/apps", {"launch": choice})[0], 400)
        start.assert_not_called()
        status, body = self.request("POST", "/apps", {"launch": item})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["private"])
        start.assert_called_once_with(app)

    def test_api(self):
        self.assertIn(self.server.token, self.request("GET", "/")[1])
        status, data = self.request("POST", "/ask", {"text": "Джарвис, посчитай 21*2"})
        self.assertEqual(status, 200)
        self.assertIn("42", json.loads(data)["text"])
        self.assertEqual(self.request("POST", "/ask", {"text": "x" * 4001})[0], 400)
        self.assertEqual(self.request("POST", "/ask", {"text": "x" * 66000})[0], 413)

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jarvis import appmenu, assistant, brain, journal, running, storage, updates
from jarvis.accounts import Accounts


class AccountTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = patch("jarvis.storage.data_dir", return_value=Path(temp.name))
        folder.start()
        self.addCleanup(folder.stop)
        self.a = Accounts()

    def test_primary_lock(self):
        assistant.instant("Запомни старую заметку")
        self.assertEqual(self.a.resolve("")[0], "main")
        token = self.a.handle({"action": "password", "password": "first-password"}, "")[
            "token"
        ]
        self.assertIsNone(self.a.resolve(""))
        with self.assertRaisesRegex(ValueError, "пароль"):
            self.a.handle(
                {"action": "login", "id": "main", "password": "incorrect"}, ""
            )
        new = self.a.handle(
            {
                "action": "password",
                "old": "first-password",
                "password": "second-password",
            },
            token,
        )
        self.assertIsNone(self.a.resolve(token))
        self.assertEqual(self.a.resolve(new["token"])[0], "main")
        self.assertEqual(storage.memory_facts(), ["старую заметку"])
        self.assertNotIn("second-password", json.dumps(self.a.handle({}, "")))
        self.assertNotIn(
            b"second-password", (storage.data_dir() / "accounts.sqlite").read_bytes()
        )

    def test_isolation_and_logout(self):
        journal.update({"name": "Маша", "interrupt": False})
        journal.append(None, "Вопрос", {"text": "Ответ", "source": "модель"})
        assistant.instant("Запомни книгу")
        result = self.a.handle(
            {"action": "create", "name": "Лев", "password": "secret-name"}, ""
        )
        token = result["token"]
        user = self.a.resolve(token)[0]
        saved = storage.account.set(user)
        try:
            self.assertFalse(storage.memory_facts())
            self.assertTrue(journal.profile()["interrupt"])
            self.assertFalse(journal.library({"action": "list"})["chats"])
            journal.update({"name": "Лев"})
            assistant.instant("Запомни чашку")
        finally:
            storage.account.reset(saved)
        self.assertEqual(storage.memory_facts(), ["книгу"])
        self.assertEqual(journal.profile()["name"], "Маша")
        self.a.handle({"action": "logout"}, token)
        self.assertIsNone(self.a.resolve(token))
        self.assertIsNone(self.a.resolve(""))
        new = self.a.handle(
            {"action": "login", "id": user, "password": "secret-name"}, ""
        )
        self.assertEqual(self.a.resolve(new["token"])[0], user)

    def test_names(self):
        for name in ("", "Основной", "x" * 41):
            with self.assertRaises(ValueError):
                self.a.handle(
                    {"action": "create", "name": name, "password": "passphrase"}, ""
                )


@patch("sys.platform", "linux")
class DesktopTests(unittest.TestCase):
    @patch("jarvis.running.steam", return_value=[])
    @patch("jarvis.brain.chat")
    def test_no_imagined_action(self, model, process):
        for text in (
            "Закрой Стим",
            "закрой с тем",
            "закрой с тим",
            "закрой тим",
            "ты не закрыл стим",
            "вбей в терминал хаб",
        ):
            result = assistant.reply(text, [], brain.DEFAULT)
            self.assertNotIn("выполнено", result["text"])
            self.assertTrue(result["private"])
        model.assert_not_called()

    @patch("jarvis.running.steam", return_value=[("15", "50", True)])
    @patch("jarvis.running.shutil.which", return_value="/usr/bin/flatpak")
    @patch("jarvis.running.subprocess.run")
    @patch("jarvis.running.tasks.pause")
    def test_steam_verification(self, sleep, run, which, steam):
        review = Mock()
        review.confirm.return_value = False
        self.assertIn("отменён", running.quit_steam(review))
        run.assert_not_called()
        review.confirm.return_value = True
        run.return_value.returncode = 0
        self.assertIn("всё ещё работает", running.quit_steam(review))
        self.assertEqual(
            run.call_args.args[0],
            ["/usr/bin/flatpak", "run", "com.valvesoftware.Steam", "-shutdown"],
        )
        before = steam.return_value
        steam.side_effect = [before, before, []]
        self.assertIn("завершил", running.quit_steam(review))

    @patch("jarvis.running.frames")
    @patch("jarvis.appmenu.call")
    @patch("jarvis.running.tasks.pause")
    def test_close(self, sleep, bridge, frames):
        row = {
            "app": "gnome-calculator",
            "title": "Calculator",
            "key": [2, "bus", "path", "title"],
            "canClose": True,
        }
        frames.return_value = [row]
        review = Mock()
        review.choose_close.return_value = None
        self.assertIn("отменено", running.handle("закрой калькулятор", review))
        bridge.assert_not_called()
        review.choose_close.return_value = 0
        self.assertIn("всё ещё открыто", running.handle("закрой калькулятор", review))
        frames.side_effect = [[row], []]
        self.assertIn("Окно закрыто", running.handle("закрой калькулятор", review))

    @patch("jarvis.appmenu.call", return_value=[])
    @patch(
        "jarvis.appmenu.shutil.which",
        side_effect=lambda x: "/usr/bin/flatpak" if x == "flatpak" else None,
    )
    @patch("jarvis.appmenu.subprocess.run")
    @patch("jarvis.appmenu.subprocess.Popen")
    def test_flatpak_secondary(self, popen, run, which, bridge):
        run.return_value.stdout = "com.valvesoftware.Steam\tSteam\n/invalid\tInvalid\n"
        popen.return_value.wait.return_value = 0
        self.assertTrue(appmenu.open_app("стим")[0])
        self.assertEqual(
            popen.call_args.args[0], ["flatpak", "run", "com.valvesoftware.Steam"]
        )


class ModelTests(unittest.TestCase):
    @patch.dict(os.environ, {"JARVIS_MODEL": ""})
    def test_auto(self):
        items = ["qwen3:1.7b", "qwen3:4b", "qwen3:8b", brain.VISION]
        for memory, choice in [(4, 0), (8, 1), (16, 2)]:
            self.assertEqual(brain.auto_model(items, memory), items[choice])
            self.assertEqual(brain.auto_model([], memory), items[choice])
        self.assertEqual(brain.auto_model([items[0]], 16), items[0])

    @patch("jarvis.brain.chat", side_effect=["/no_think", "Проверка соединения."])
    def test_retry(self, model):
        history = [
            {"role": "user", "content": "Закрой Стим"},
            {"role": "assistant", "content": "Закрытие выполнено."},
        ]
        result = assistant.reply("Что значит сеть?", history, brain.DEFAULT)
        self.assertEqual(result["text"], "Проверка соединения.")
        self.assertEqual(model.call_args_list[0].args[1], [])

    @patch("jarvis.brain.chat", return_value="Закрытие выполнено.")
    def test_no_claim(self, model):
        result = assistant.reply("Ты точно это сделал?", [], brain.DEFAULT)
        self.assertEqual(result["source"], "Система")
        self.assertNotIn("Закрытие выполнено", result["text"])


class Updates(unittest.TestCase):
    @patch("jarvis.updates.download")
    def test_manifest(self, source):
        for value, newer in [
            (f"{updates.version(updates.VERSION)[0] + 1}.0.0", True),
            ("0.9.0", False),
            ("0.8.0", False),
            (updates.VERSION, False),
        ]:
            source.return_value = json.dumps(
                {"version": value, "sha256": "e" * 64}
            ).encode()
            self.assertEqual(updates.check()["newer"], newer)
        source.return_value = b'{"version":"1","sha256":"xx"}'
        with self.assertRaises(ValueError):
            updates.check()

    @patch("jarvis.updates.download", return_value=b"altered")
    @patch("jarvis.updates.subprocess.run")
    def test_hash_and_metadata(self, run, download):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "test.rpm"
            release = {"sha256": "0" * 64, "version": "0.10.0"}
            with self.assertRaisesRegex(ValueError, "Контрольная"):
                updates.package(target, release)
            self.assertFalse(target.exists())
            run.assert_not_called()
            release["sha256"] = hashlib.sha256(b"altered").hexdigest()
            run.return_value.returncode = 0
            run.return_value.stdout = "another 0.10.0 x86_64"
            with self.assertRaisesRegex(ValueError, "соответствует"):
                updates.package(target, release)

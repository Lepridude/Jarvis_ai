import os
import tempfile
import unittest
from unittest.mock import patch

from jarvis import assistant, brain, journal, online, storage

ANSWER = {"source": "llama:local", "text": "Ответ", "conversation": True}


class JournalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, XDG_DATA_HOME=folder.name)
        env.start()
        self.addCleanup(env.stop)

    def test_existing_database(self):
        assistant.instant("Запомни купить чай")
        assistant.instant("Напомни через 5 минут отдохнуть")
        journal.update(
            {"name": "Рома", "tone": "friendly", "light": True, "model": "qwen3:4b"}
        )
        self.assertEqual(journal.profile()["name"], "Рома")
        self.assertEqual(journal.profile()["model"], "qwen3:4b")
        self.assertTrue(journal.profile()["light"])
        journal.append(None, "Привет", ANSWER)
        journal.library({"action": "clear"})
        self.assertEqual(storage.memory_facts(), ["купить чай"])
        self.assertIn("отдохнуть", storage.reminders()[0])
        self.assertEqual(journal.profile()["tone"], "friendly")

    def test_separate_chats_resume_and_delete(self):
        first = journal.append(None, "Утро", ANSWER)
        journal.append(first, "Следующий вопрос", ANSWER)
        journal.library({"action": "new"})
        self.assertIsNone(journal.library({"action": "resume"})["chat"])
        second = journal.append(None, "Вечер", ANSWER)
        self.assertEqual(journal.library({"action": "resume"})["chat"], second)
        self.assertEqual(
            len(journal.library({"action": "open", "chat": first})["turns"]), 2
        )
        self.assertEqual(journal.library({"action": "resume"})["chat"], first)
        journal.library({"action": "delete", "chat": first})
        self.assertIsNone(journal.library({"action": "resume"})["chat"])
        self.assertEqual(len(journal.library({"action": "list"})["chats"]), 1)
        with journal.database() as con:
            self.assertEqual(con.execute("select count(*) from turns").fetchone()[0], 1)
        with self.assertRaises(ValueError):
            journal.append(first, "stale request", ANSWER)

    def test_no_private_turns(self):
        for question, result in [
            ("пароль: фраза", ANSWER),
            ("вопрос", {**ANSWER, "text": "sk-or-" + "example" * 5}),
            ("Окно", {"text": "секретные данные", "source": brain.VISION}),
            ("Джарвис, Пилот, вставь текст", {"source": "Система", "text": "Отмена"}),
        ]:
            self.assertIsNone(journal.append(None, question, result))
        for question in (
            "Мои координаты",
            "Мои напоминания",
            "Запомни кофе",
            "Где я?",
            "что ты помнишь",
        ):
            result = assistant.reply(question, [], brain.DEFAULT)
            self.assertIsNone(journal.append(None, question, result))
        self.assertEqual(journal.library({"action": "list"})["chats"], [])

    def test_toggle_recording(self):
        chat = journal.append(None, "Сохранено", ANSWER)
        journal.update({"history": False})
        journal.append(chat, "Не записывать", ANSWER)
        self.assertIsNone(journal.library({"action": "resume"})["chat"])
        self.assertEqual(
            len(journal.library({"action": "open", "chat": chat})["turns"]), 1
        )
        journal.update({"history": True})
        self.assertIsNone(journal.library({"action": "resume"})["chat"])

    def test_pages_context_and_cloud(self):
        chat = None
        for i in range(55):
            chat = journal.append(chat, str(i), ANSWER)
        journal.append(chat, "в облако", {**ANSWER, "source": online.ROUTER})
        journal.append(chat, "Команда", {"source": "Команда", "text": "Да"})
        page = journal.library({"action": "resume"})
        self.assertTrue(page["more"])
        self.assertEqual(len(page["turns"]), 50)
        self.assertEqual(
            [m["content"] for m in page["context"] if m["role"] == "user"],
            ["52", "53", "54"],
        )
        older = journal.library(
            {"action": "older", "chat": chat, "before": page["turns"][0]["id"]}
        )
        self.assertFalse(older["more"])
        self.assertEqual(len(older["turns"]), 7)
        self.assertEqual(older["turns"][0]["question"], "0")

    @patch("jarvis.brain.chat", return_value="Ответ")
    def test_local_profile_only(self, chat):
        settings = journal.update(
            {
                "name": "Лев",
                "instructions": "Используй DNF",
                "length": "brief",
                "tone": "butler",
            }
        )
        self.assertIn(
            "Лев",
            assistant.reply("Привет", [], brain.DEFAULT, profile=settings)["text"],
        )
        assistant.reply("Расскажи о Linux", [], brain.DEFAULT, profile=settings)
        prompt = chat.call_args.kwargs["system"]
        for phrase in ["Лев", "DNF", "иронией", "предложениях"]:
            self.assertIn(phrase, prompt)
        assistant.reply("Расскажи о Linux", [], online.ROUTER, profile=settings)
        self.assertEqual(chat.call_args.kwargs["system"], brain.SYSTEM)

    def test_invalid_settings(self):
        for changes in [
            {"key": "secret"},
            {"history": "true"},
            {"name": "!" * 41},
            {"instructions": "пароль: секретный"},
            {"tone": "admin"},
            {"model": "test:cloud"},
        ]:
            with self.assertRaises(ValueError):
                journal.update(changes)

    @patch("sys.platform", "linux")
    @patch("jarvis.linux.subprocess.Popen")
    @patch("jarvis.linux.shutil.which")
    @patch("jarvis.linux.subprocess.run")
    def test_telegram(self, run, which, popen):
        which.side_effect = lambda name: name == "telegram-desktop"
        self.assertIn("Открываю", assistant.instant("ярость открой телеграм"))
        self.assertEqual(popen.call_args.args[0], ["telegram-desktop"])
        which.side_effect = lambda name: name == "flatpak"
        run.return_value.returncode = 0
        assistant.instant("Открой Telegram")
        self.assertEqual(
            popen.call_args.args[0], ["flatpak", "run", "org.telegram.desktop"]
        )
        run.return_value.returncode = 1
        self.assertIn("Не нашёл", assistant.instant("Открой Телеграм"))
        self.assertEqual(popen.call_count, 2)

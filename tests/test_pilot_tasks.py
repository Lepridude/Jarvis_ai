import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jarvis import (
    appmenu,
    assistant,
    journal,
    online,
    pilot,
    routines,
    storage,
    tasks,
    voice,
)


def step(action, value=""):
    return {"action": action, "value": value}


class Routines(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_DATA_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)

    def expected(self):
        items = routines.manage({})["items"]
        if items:
            return {key: items[0][key] for key in ("id", "version")}

    def save(self, *steps):
        return routines.manage(
            {
                "action": "save",
                "name": "Утро",
                "steps": list(steps),
                "expected": self.expected(),
            }
        )

    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI"))
    def test_local_command(self, chat):
        self.save(step("time"), step("notes"))
        for phrase in (
            "Джарвис, сценарий утро",
            "Команда утро",
            "Запусти сценарий утро",
        ):
            reply = assistant.reply(phrase, [], online.ROUTER)
            self.assertIn("1. Сейчас", reply["text"])
            self.assertIn("2. Нет заметок", reply["text"])
            self.assertFalse(journal.keep(phrase, reply))

    def test_profile_and_delete(self):
        self.save(step("time"))
        token = storage.account.set("other")
        try:
            self.assertFalse(routines.manage({})["items"])
        finally:
            storage.account.reset(token)
        self.assertEqual(len(routines.manage({})["items"]), 1)
        self.save(step("notes"))
        self.assertEqual(routines.manage({})["items"][0]["steps"], [step("notes")])
        self.assertFalse(
            routines.manage(
                {"action": "delete", "name": "утро", "expected": self.expected()}
            )["items"]
        )

    def test_reject_invalid_before_save(self):
        for plan in (
            [],
            [step("notes")] * 9,
            [step("wait", "31")],
            [step("time"), step("command", "echo")],
            [step("paste", "пароль: 12345")],
            [step("open", "unknown")],
            [step("find", "")],
            [step("press", "7")],
        ):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.save(*plan)
        self.assertEqual(routines.manage({})["items"], [])

    @patch("jarvis.platforms.system_info")
    def test_approximation_never_runs(self, system):
        self.save(step("system"))
        reply = assistant.reply("сценарий утра", [], online.ROUTER)
        self.assertEqual(reply["routineChoices"], ["утро"])
        system.assert_not_called()

    @patch("jarvis.platforms.system_info")
    def test_no_partial_on_missing_qt(self, system):
        self.save(step("system"), step("paste", "Привет"))
        self.assertIn("Qt", assistant.reply("Сценарий утро", [], online.ROUTER)["text"])
        system.assert_not_called()

    def test_step_failure_stops_next(self):
        self.save(step("time"), step("find", "отчёт"), step("paste", "текст"))
        review = Mock()
        review.checked.side_effect = ValueError("Нет поля.")
        result = routines.execute("утро", review)
        self.assertIn("1. Сейчас", result)
        self.assertIn("Шаг 2 из 3", result)
        self.assertEqual(review.checked.call_count, 1)

    @patch("jarvis.platforms.system_info", return_value="OK")
    def test_focus_routine_across_sessions(self, system):
        steps = [step("system"), step("focus")]
        review = Mock()
        with patch("jarvis.linux.wayland", return_value=False):
            self.assertIn("focus", self.save(*steps)["tools"])
        with patch("jarvis.linux.wayland", return_value=True):
            result = routines.manage({})
            self.assertNotIn("focus", result["tools"])
            self.assertIn("Wayland", result["unavailable"]["focus"])
            self.assertIn("find", result["tools"])
            with self.assertRaisesRegex(ValueError, "Wayland"):
                self.save(step("focus"))
            self.assertEqual(routines.manage({})["items"][0]["steps"], steps)
            with self.assertRaisesRegex(ValueError, "Wayland"):
                routines.execute("утро", review)
            system.assert_not_called()
            review.checked.assert_not_called()
        with patch("jarvis.linux.wayland", return_value=False):
            review.checked.return_value = "Окно активно."
            self.assertIn("2. Окно активно.", routines.execute("утро", review))
            system.assert_called_once()

    @patch("sys.platform", "linux")
    @patch("jarvis.linux.wayland", return_value=True)
    @patch(
        "jarvis.brain.chat",
        return_value='{"steps":[{"action":"next"},{"action":"focus"}]}',
    )
    def test_wayland_rejects_focus_before_review(self, chat, wayland):
        review = Mock()
        for phrase in (
            "Покажи окно",
            "Пилот, покажи окно",
            "Пилот, смени вкладку и покажи окно",
        ):
            with self.subTest(phrase=phrase):
                result = assistant.reply(phrase, [], online.ROUTER, review=review)
                self.assertIn("Wayland", result["text"])
        review.submit.assert_not_called()
        chat.assert_called_once()
        self.assertNotIn("focus", chat.call_args.kwargs["system"])

    @patch("jarvis.appmenu.process_identity", return_value=("kate", ""))
    @patch(
        "jarvis.running.frames",
        side_effect=[
            [],
            [{"app": "Kate", "key": [10, "x11", 45], "desktop_id": "org.kde.kate"}],
        ],
    )
    @patch("jarvis.tasks.pause")
    def test_wait_for_window(self, pause, frames, identity):
        self.assertTrue(
            appmenu.wait_window(
                {"name": "Kate", "id": "org.kde.kate.desktop", "base": "Kate"}
            )
        )
        self.assertEqual(frames.call_count, 2)
        pause.assert_called_once()

    @patch("jarvis.appmenu.wait_window", return_value=False)
    @patch("jarvis.appmenu.start", return_value=True)
    @patch(
        "jarvis.appmenu.catalog",
        return_value=[
            {
                "name": "Kate",
                "id": "org.kde.kate.desktop",
                "base": "Kate",
                "flatpak": False,
            }
        ],
    )
    @patch("sys.platform", "linux")
    def test_failed_launch_stops_insert(self, catalog, start, wait):
        review = Mock()
        result = assistant.reply(
            "Открой Kate и вставь тест", [], online.ROUTER, review=review
        )
        self.assertIn("остановлены", result["text"])
        review.submit.assert_not_called()


class TaskControl(unittest.TestCase):
    def test_owner_and_one_shot(self):
        reg = tasks.Registry()
        key = reg.control("owner", {"action": "begin"})["id"]
        with reg.run("owner", key):
            reg.control("different", {"action": "stop", "id": key})
            tasks.checkpoint("Проверка")
            with self.assertRaises(ValueError), reg.run("owner", key):
                pass
        self.assertIsNone(tasks.current.get())
        with self.assertRaises(ValueError), reg.run("owner", key):
            pass

    def test_cancel_during_wait(self):
        reg = tasks.Registry()
        key = reg.control("owner", {"action": "begin"})["id"]
        ready = threading.Event()
        actions = []

        def perform(step, label, more):
            if step == "wait":
                ready.set()
                tasks.pause(15)
            actions.append(step)
            return step

        def worker():
            try:
                with reg.run("owner", key):
                    pilot.run_steps(["first", "wait", "last"], perform)
            except tasks.Cancelled as exc:
                actions.append(str(exc))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(2))
        result = reg.control("owner", {"action": "stop", "id": key})
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["steps"], ("1. first",))
        self.assertEqual(len(actions), 2)
        self.assertIn("остановлена", actions[-1])

    def test_cancel_between_find_and_paste(self):
        job = tasks.Job()
        adapter = Mock()
        adapter.active.return_value = "target"
        clipboard = Mock()
        with self.assertRaises(tasks.Cancelled), tasks.bind(job):
            pilot.execute(
                adapter,
                "target",
                (("find", "word"),),
                clipboard,
                lambda ms: job.stop.set() if ms == 350 else None,
            )
        adapter.shortcut.assert_called_once_with("find")
        clipboard.setText.assert_not_called()


class VoiceTests(unittest.TestCase):
    @staticmethod
    def words(text, score=1):
        return [{"word": w, "conf": score, "end": 1} for w in text.split()]

    @patch("jarvis.voice.ready", return_value=True)
    @patch("jarvis.voice.decode")
    def test_shortcut_only_for_clear_safe_speech(self, decode, ready):
        decode.return_value = self.words("который час")
        self.assertEqual(voice.recognize(b"00"), "который час")
        decode.assert_called_once_with(b"00", "ru")
        decode.side_effect = [
            self.words("открой хром"),
            self.words("do not open chrome"),
        ]
        self.assertEqual(voice.recognize(b"00"), "do not open chrome")
        self.assertEqual(decode.call_count, 3)

    @patch("jarvis.voice.decode")
    def test_stop_only(self, decode):
        for text, expected in [
            ("стоп", True),
            ("останови задача", True),
            ("джарвис останови задачу", True),
            ("не останови", False),
            ("который час", False),
            ("стоп музыка", False),
        ]:
            decode.return_value = self.words(text)
            self.assertIs(voice.recognize(b"00", "ru", stop_only=True), expected)

    def test_routine_language(self):
        self.assertEqual(
            voice.choose(
                self.words("сценарий утра", 0.6), self.words("some that he would prob")
            ),
            "сценарий утра",
        )


class BridgeTests(unittest.TestCase):
    def test_retry_only_readback(self):
        import runpy
        from pathlib import Path

        with patch.dict("sys.modules", {"gi": Mock(), "gi.repository": Mock()}):
            bridge = runpy.run_path(
                str(Path(appmenu.__file__).with_name("gnome_bridge.py"))
            )
        perform = bridge["perform"]
        get_text = Mock(side_effect=["тест", "мир!"])
        perform.__globals__.update(
            eligible=lambda *args: True,
            A=SimpleNamespace(Text=SimpleNamespace(get_text=get_text)),
        )
        node = Mock()
        node.get_caret_offset.return_value = 0
        node.get_n_selections.return_value = 0
        node.get_character_count.side_effect = [0, 0, 4, 4]
        node.insert_text.return_value = True
        outcome = perform(node, "paste", "мир!")
        node.insert_text.assert_called_once()
        self.assertTrue(outcome["verified"])
        self.assertEqual(get_text.call_count, 2)
        node.get_n_selections.return_value = 1
        node.get_selection.return_value = SimpleNamespace(start_offset=2, end_offset=4)
        self.assertTrue(bridge["selected"](node, 2, 4))
        self.assertFalse(bridge["selected"](node, 2, 5))

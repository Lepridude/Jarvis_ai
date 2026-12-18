"""Regression checks for cancellation, stale plans and window identity."""

import json
import os
import socket
import tempfile
import unittest
from typing import ClassVar
from unittest.mock import Mock, patch

from jarvis import appmenu, assistant, online, routines, storage, tasks, voice


class Interruptions(unittest.TestCase):
    @patch("jarvis.linux.desktop")
    def test_stop_during_discovery_blocks_fallback(self, launch):
        job = tasks.Job()

        def delayed_menu():
            job.stop.set()
            return []

        with (
            patch("jarvis.appmenu.catalog", side_effect=delayed_menu),
            tasks.bind(job),
            self.assertRaises(tasks.Cancelled),
        ):
            appmenu.open_app("калькулятор")
        launch.assert_not_called()

    def test_disconnect_before_next_step(self):
        registry = tasks.Registry()
        key = registry.control("me", {"action": "begin"})["id"]
        reader, writer = socket.socketpair()
        with (
            reader,
            writer,
            self.assertRaises(tasks.Cancelled),
            registry.run("me", key, reader),
        ):
            writer.close()
            tasks.pause(1)
        self.assertFalse(registry.jobs)

    def test_heartbeat_does_not_revive_stale_job(self):
        registry = tasks.Registry()
        reader, writer = socket.socketpair()
        with (
            reader,
            writer,
            patch("jarvis.tasks.time.monotonic", return_value=0) as clock,
        ):
            key = registry.control("me", {"action": "begin"})["id"]
            status = {"action": "status", "id": key}
            with self.assertRaises(tasks.Cancelled), registry.run("me", key, reader):
                clock.return_value = 2.8
                self.assertFalse(registry.control("me", status)["stopped"])
                clock.return_value = 5.5
                tasks.checkpoint()
                registry.control("other", status)
                clock.return_value = 6
                self.assertTrue(registry.control("me", status)["stopped"])
                tasks.checkpoint()
        self.assertFalse(registry.jobs)

    def test_stop_does_not_claim_a_blocked_worker_finished(self):
        registry = tasks.Registry()
        key = registry.control("me", {"action": "begin"})["id"]
        with self.assertRaises(tasks.Cancelled), registry.run("me", key):
            with self.assertRaises(ValueError):
                registry.listening("other", key)
            result = registry.control("me", {"action": "stop", "id": key})
            self.assertTrue(result["pending"])
            with self.assertRaises(ValueError):
                registry.listening("me", key)
        self.assertFalse(registry.jobs)

    @patch("jarvis.voice.model")
    def test_partial_is_not_a_stop(self, model):
        vosk = Mock()
        rec = vosk.KaldiRecognizer.return_value
        rec.AcceptWaveform.return_value = False
        rec.PartialResult.return_value = json.dumps({"partial": "стоп"})
        rec.FinalResult.return_value = json.dumps({"text": "стоп музыка"})
        with patch.dict("sys.modules", {"vosk": vosk}):
            detector = voice.StopDetector("ru")
            self.assertEqual(detector.feed(b"00", False), {"candidate": True})
            self.assertEqual(detector.feed(b"00", True), {"stop": False})

    def test_stop_phrases(self):
        for command in ("хватит", "отмена", "прекрати", "замолчи", "джарвис стоп"):
            self.assertIsNotNone(voice.STOP.fullmatch(command))
        for command in ("не прекращай", "не стоп", "стоп музыка", "отмена подписки"):
            self.assertIsNone(voice.STOP.fullmatch(command))


class Revisions(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=directory.name))

    def save(self, action, expected=None):
        item = routines.manage(
            {
                "action": "save",
                "name": "утро",
                "steps": [{"action": action, "value": ""}],
                "expected": expected,
            }
        )["items"][0]
        return {"version": item["version"], "id": item["id"]}

    def test_migrate_and_restore(self):
        steps = [{"action": "time", "value": ""}]
        with storage.db() as db:
            db.execute(
                "CREATE TABLE routines(name TEXT PRIMARY KEY, steps TEXT NOT NULL)"
            )
            db.execute("INSERT INTO routines VALUES(?,?)", ("утро", json.dumps(steps)))
        first = routines.manage({})["items"][0]
        self.assertEqual(first["steps"], steps)
        second = self.save("notes", {"id": first["id"], "version": 1})
        old = routines.manage(
            {"action": "history", "name": "утро", "expected": second}
        )["history"][0]
        self.assertEqual(old["steps"], steps)
        third = self.save(old["steps"][0]["action"], second)
        self.assertEqual(third, {"id": first["id"], "version": 3})

    @patch("jarvis.platforms.system_info")
    def test_stale_launch_edit_and_delete(self, system):
        first = self.save("time")
        choices = assistant.reply("сценарий утра", [], online.ROUTER)
        self.assertEqual(choices["routineVersions"]["утро"], first)
        second = self.save("system", first)
        reply = assistant.reply("Сценарий утро", [], online.ROUTER, routine=first)
        self.assertIn("изменён", reply["text"])
        system.assert_not_called()
        for expected in (None, first):
            with self.assertRaisesRegex(ValueError, "изменён"):
                self.save("time", expected)
            with self.assertRaisesRegex(ValueError, "изменён"):
                routines.manage(
                    {"action": "delete", "name": "утро", "expected": expected}
                )
        routines.manage({"action": "delete", "name": "утро", "expected": second})
        new = self.save("system")
        self.assertNotEqual(new["id"], first["id"])
        with self.assertRaisesRegex(ValueError, "изменён"):
            routines.execute("утро", None, first)
        system.assert_not_called()
        with storage.db() as con:
            self.assertEqual(
                con.execute("SELECT count(*) FROM routine_history").fetchone()[0], 0
            )

    def test_history_bounded(self):
        expected = None
        for _ in range(13):
            expected = self.save("time", expected)
        rows = routines.manage(
            {"action": "history", "name": "утро", "expected": expected}
        )["history"]
        self.assertEqual([r["version"] for r in rows], list(range(12, 2, -1)))

    @unittest.skipUnless("open" in routines.TOOLS, "Linux launchers")
    def test_shared_preflight_fresh_launch(self):
        entry = {"name": "Test", "base": "Test", "flatpak": False, "id": "test.desktop"}
        step = {"action": "open", "value": appmenu.option(entry)}
        routines.manage({"action": "save", "name": "утро", "steps": [step, step]})
        with (
            patch(
                "jarvis.appmenu.catalog", side_effect=[[entry], [entry], []]
            ) as catalog,
            patch("jarvis.appmenu.start", return_value=True) as launch,
            patch("jarvis.appmenu.wait_window", return_value=True),
        ):
            self.assertIn("Меню изменилось", routines.execute("утро", None))
            self.assertEqual(catalog.call_count, 3)
            launch.assert_called_once_with(entry)


class WindowIdentity(unittest.TestCase):
    entry: ClassVar = {
        "name": "Editor",
        "id": "org.example.Edit.desktop",
        "binary": "editor",
        "flatpak": False,
    }
    frame: ClassVar = {"app": "Editor", "key": [321, "x11", 42]}

    @patch("jarvis.appmenu.process_identity")
    def test_native_and_flatpak(self, identity):
        identity.return_value = ("other", "")
        self.assertFalse(appmenu.window_match(self.entry, self.frame))
        self.assertFalse(
            appmenu.window_match(
                self.entry, dict(self.frame, desktop_id="org.example.Edit")
            )
        )
        identity.return_value = ("editor", "")
        self.assertIsNone(
            appmenu.window_match(dict(self.entry, shared_binary=True), self.frame)
        )
        self.assertTrue(appmenu.window_match(self.entry, self.frame))
        self.assertFalse(
            appmenu.window_match(self.entry, dict(self.frame, desktop_id="different"))
        )
        identity.return_value = ("editor", "org.example.Edit")
        self.assertFalse(appmenu.window_match(self.entry, self.frame))
        self.assertTrue(
            appmenu.window_match(dict(self.entry, flatpak=True), self.frame)
        )
        identity.return_value = ("editor", "org.example.Other")
        self.assertFalse(
            appmenu.window_match(dict(self.entry, flatpak=True), self.frame)
        )

    @patch("jarvis.tasks.pause")
    @patch("jarvis.running.frames", return_value=[{"app": "Editor"}])
    def test_name_only_requires_review(self, frames, pause):
        review = Mock()
        review.confirm.return_value = False
        self.assertFalse(appmenu.confirm_window(self.entry, None))
        self.assertFalse(appmenu.confirm_window(self.entry, review))
        review.confirm.assert_called_once()

    @patch("jarvis.appmenu._preview", None)
    @patch(
        "jarvis.appmenu.menu_stamp", side_effect=["same", "same", "changed", "changed"]
    )
    @patch("jarvis.appmenu.catalog", side_effect=[[1], [2], [3], []])
    def test_preview_invalidation_and_fresh_choice(self, catalog, stamp):
        with patch("jarvis.appmenu.time.monotonic", return_value=0) as clock:
            self.assertEqual(appmenu.preview(), [1])
            self.assertEqual(appmenu.preview(), [1])
            self.assertEqual(appmenu.preview(), [2])
            clock.return_value = 21
            self.assertEqual(appmenu.preview(), [3])
            with self.assertRaises(ValueError):
                appmenu.resolve_choice(appmenu.option(self.entry))

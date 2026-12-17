import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis import assistant, brain, speech


class Connection(unittest.TestCase):
    def test_local_addresses(self):
        for value, expected in (
            ("http://127.0.0.1:12345/", ("127.0.0.1", 12345)),
            ("0.0.0.0:1234", ("127.0.0.1", 1234)),
            ("[::1]:11435", ("::1", 11435)),
            ("localhost", ("localhost", 11434)),
        ):
            with patch.dict(
                os.environ, {"OLLAMA_HOST": value, "JARVIS_OLLAMA_HOST": ""}
            ):
                self.assertEqual(brain.endpoint(), expected)

    def test_reject_remote(self):
        for value in [
            "https://example.com",
            "http://127.0.0.1:88/path",
            "https://127.0.0.1",
            "localhost:0",
            "127.0.0.1:99999",
            "user@localhost",
        ]:
            with (
                patch.dict(os.environ, {"JARVIS_OLLAMA_HOST": value}),
                patch("http.client.HTTPConnection") as conn,
            ):
                self.assertFalse(brain.probe()["connected"])
                conn.assert_not_called()

    @patch("jarvis.brain.ollama")
    def test_status(self, client):
        client.return_value = {"models": []}
        empty = brain.probe()
        self.assertTrue(empty["connected"])
        self.assertIn("список моделей пуст", empty["detail"])
        client.side_effect = TimeoutError
        self.assertIn("5 секунд", brain.probe()["detail"])
        client.side_effect = ConnectionRefusedError
        reply = assistant.reply("Ответь на вопрос", [], brain.DEFAULT)
        self.assertNotIn("conversation", reply)
        self.assertEqual(reply["source"], "Система")

    @patch("jarvis.brain.ollama")
    def test_other_models(self, client):
        client.return_value = {
            "models": [
                {"model": "llama3.2:latest"},
                {"name": "qwen3:latest"},
                {"name": "some:cloud"},
                {"name": "fake", "remote_model": "xyz"},
                {"name": "nomic-embed-text:latest"},
                {"name": "abc", "capabilities": ["embedding"]},
                {"name": "../../file"},
            ]
        }
        self.assertEqual(brain.available(), ["llama3.2:latest", "qwen3:latest"])
        self.assertIn("Ollama работает", brain.chat("тест", [], brain.DEFAULT))
        client.side_effect = [client.return_value, {"message": {"content": "Привет"}}]
        self.assertEqual(brain.chat("тест", [], "llama3.2:latest"), "Привет")
        self.assertNotIn("think", client.call_args.args[1])

    @patch("jarvis.brain.ollama")
    def test_automatic_recovery(self, client):
        client.side_effect = [
            ConnectionRefusedError,
            {"models": [{"name": brain.DEFAULT}]},
        ]
        self.assertFalse(brain.available())
        self.assertEqual(brain.available(), [brain.DEFAULT])


class Speech(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch("jarvis.storage.data_dir", return_value=Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)

    def test_settings(self):
        self.assertEqual(speech.preferences(), ("dmitri", "normal"))
        speech.configure("system", "fast")
        self.assertEqual(speech.preferences(), ("system", "fast"))
        for key, speed in [("bad", "normal"), ("denis", "0"), ("../x", "fast")]:
            with self.assertRaises(ValueError):
                speech.configure(key, speed)

    @patch("jarvis.speech.supported", return_value=True)
    @patch("jarvis.speech.build_opener")
    def test_corrupt(self, opener, _):
        opener.return_value.open.return_value.__enter__.return_value.read.side_effect = [
            b"bad",
            b"",
        ]
        with self.assertRaisesRegex(ValueError, "контрольная"):
            speech.install("denis")
        self.assertFalse(speech.installed("denis"))

    @patch("jarvis.speech.installed", return_value=True)
    @patch("jarvis.speech.supported", return_value=True)
    @patch("jarvis.speech.subprocess.run")
    def test_private_input(self, run, *_):
        run.return_value = subprocess.CompletedProcess([], 0, b"RIFF" + b"0" * 50)
        speech.configure("denis", "slow")
        self.assertTrue(speech.render("Привет, **мир**").startswith(b"RIFF"))
        self.assertNotIn("Привет", str(run.call_args.args))
        self.assertEqual(run.call_args.kwargs["input"].decode(), "Привет, мир")
        self.assertIn(speech.SPEED["slow"], run.call_args.args[0])

    @patch("jarvis.platforms.synthesize", return_value=b"wav")
    def test_fallback(self, system):
        self.assertEqual(speech.render("Привет"), b"wav")
        system.assert_called_once_with("Привет")

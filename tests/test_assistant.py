import os
import unittest
from unittest.mock import Mock, patch

from jarvis import assistant, brain, online, pilot, platforms
from jarvis.windows import Window

KEY = "sk-or-" + "example" * 5


class OnlineTests(unittest.TestCase):
    @patch("jarvis.online.request")
    def test_explicit_free_provider(self, request):
        request.return_value = {"choices": [{"message": {"content": "Привет!"}}]}
        result = assistant.reply(
            "Как дела?", [{"role": "system", "content": "bad"}], online.ROUTER, key=KEY
        )
        self.assertEqual(result["text"], "Привет!")
        payload = request.call_args.kwargs["payload"]
        self.assertEqual(payload["model"], "openrouter/free")
        self.assertEqual(len(payload["messages"]), 2)
        self.assertNotIn(KEY, str(payload))
        self.assertNotIn("bad", str(payload))
        self.assertEqual(request.call_args.args[0], "openrouter.ai")

    @patch("jarvis.online.request")
    def test_no_cloud_leaks(self, request):
        assistant.reply("время", [], online.ROUTER, key=KEY)
        assistant.reply("Мой пароль: abc", [], online.ROUTER, key=KEY)
        assistant.reply("Пилот, найди договор", [], online.ROUTER, key=KEY)
        assistant.reply("Вопрос без ключа", [], online.ROUTER)
        assistant.reply("Посмотри окно", [], online.ROUTER, key=KEY)
        request.assert_not_called()

    def test_host_redirect(self):
        with self.assertRaises(ValueError):
            online.trusted("unknown.example", "/", timeout=1)
        self.assertIsNone(
            online.NoRedirect().redirect_request(
                None, None, None, None, None, "https://unknown.example"
            )
        )

    @patch("jarvis.online.request")
    def test_wiki(self, request):
        request.return_value = {
            "query": {
                "pages": [
                    {
                        "title": "Тест",
                        "pageid": 123,
                        "index": 1,
                        "extract": "Объяснение",
                    }
                ]
            }
        }
        result = assistant.reply("Вики тест", [], brain.DEFAULT)
        self.assertEqual(result["url"], "https://ru.wikipedia.org/?curid=123")
        self.assertIn("Объяснение", result["text"])

    @patch("jarvis.online.request")
    @patch("jarvis.brain.ollama")
    def test_image_local_only(self, client, network):
        client.side_effect = [
            {"models": [{"name": brain.VISION}]},
            {"models": [{"name": brain.VISION}]},
            {"message": {"content": "Ответ"}},
        ]
        review = Mock()
        review.submit.return_value = "image"
        result = assistant.reply(
            "Посмотри окно", [], online.ROUTER, key=KEY, review=review
        )
        network.assert_not_called()
        self.assertEqual(result["text"], "Ответ")
        self.assertEqual(client.call_args.args[1]["messages"][-1]["images"], ["image"])


class PilotTests(unittest.TestCase):
    def test_reject_unsafe(self):
        for steps in [
            [],
            [{"action": "paste", "text": "line\nline"}],
            [{"action": "shell"}],
            [{"action": "paste", "text": "пароль abc"}],
            [{"action": "open", "url": "https://example.com"}],
            [{"action": "next"}] * 5,
            [{"action": "find", "text": "a" * 601}],
        ]:
            with self.assertRaises(ValueError):
                pilot.validate(steps)

    @patch(
        "jarvis.brain.chat",
        return_value='{"steps":[{"action":"find","text":"план"},{"action":"zoom_in"}]}',
    )
    def test_plan_review(self, model):
        review = Mock()
        review.submit.return_value = "Отменено"
        result = assistant.reply(
            "Пилот, отыщи план и увеличь", [], brain.DEFAULT, review=review
        )
        self.assertEqual(result["text"], "Отменено")
        review.submit.assert_called_once_with(
            "отыщи план и увеличь", (("find", "план"), ("zoom_in", ""))
        )
        self.assertTrue(model.call_args.kwargs["structured"])

    @patch("jarvis.brain.chat", return_value="Добрый день!")
    def test_draft(self, _):
        self.assertEqual(
            pilot.plan("составь приветствие", brain.DEFAULT),
            (("paste", "Добрый день!"),),
        )

    def test_focus_guard(self):
        target = Window(11, 121, "Document")
        adapter = Mock()
        adapter.active.side_effect = [target, target, target, Window(12, 122, "Other")]
        clip = Mock()
        with self.assertRaises(ValueError):
            pilot.execute(adapter, target, (("find", "word"),), clip, lambda t: None)
        clip.setText.assert_not_called()
        adapter.shortcut.assert_called_once_with("find")

    def test_confirmed_paste(self):
        target = Window(11, 121, "Document")
        adapter = Mock()
        adapter.active.return_value = target
        clip = Mock()
        pilot.execute(adapter, target, (("paste", "Привет"),), clip, lambda t: None)
        clip.setText.assert_called_once_with("Привет")
        adapter.shortcut.assert_called_once_with("paste")


class PortableTests(unittest.TestCase):
    @patch("jarvis.platforms.subprocess.run")
    def test_mac_launch(self, run):
        with patch("sys.platform", "darwin"):
            platforms.launch("открой редактор")
            platforms.launch("открой редактор; другое")
        run.assert_called_once_with(
            ["/usr/bin/open", "-a", "TextEdit"], check=True, timeout=8
        )

    @patch("jarvis.platforms.subprocess.Popen")
    def test_win_launch(self, popen):
        with (
            patch("sys.platform", "win32"),
            patch.dict(os.environ, SystemRoot="Windows"),
        ):
            platforms.launch("открой редактор")
            platforms.launch("открой любое.exe")
        self.assertEqual(popen.call_count, 1)
        self.assertTrue(popen.call_args.args[0][0].endswith("notepad.exe"))

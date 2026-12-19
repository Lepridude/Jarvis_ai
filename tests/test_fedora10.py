"""Regression coverage for bilingual commands and reviewed Linux actions."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jarvis import (
    appmenu,
    assistant,
    brain,
    journal,
    pilot,
    running,
    speech,
    voice,
    web,
)


class Sites(unittest.TestCase):
    @patch("jarvis.web.launch", return_value="Chrome")
    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected chat"))
    def test_direct(self, chat, launch):
        for phrase in (
            "Включи Chrome",
            "включи хром",
            "Jarvis, open Chrome",
            "запусти Google Chrome",
        ):
            with self.subTest(phrase=phrase):
                reply = assistant.reply(phrase, [], brain.DEFAULT)
                self.assertEqual(reply["source"], "Браузер")
                self.assertFalse(journal.keep(phrase, reply))
                self.assertEqual(launch.call_args.args[0].browser, "Chrome")

    def test_addresses(self):
        for phrase, url, browser in [
            ("открой сайт пример.рф", "https://xn--e1afmkfd.xn--p1ai/", ""),
            ("открой яндекс точка ру в Chrome", "https://yandex.ru/", "Chrome"),
            (
                "открой в хроме https://example.com:443/A+B?a=1&b=2#Top",
                "https://example.com:443/A+B?a=1&b=2#Top",
                "Chrome",
            ),
            ("открой хром и вбей example.org", "https://example.org/", "Chrome"),
            (
                "Open Chrome and go to docs.python.org/3/",
                "https://docs.python.org/3/",
                "Chrome",
            ),
            ("Open github dot com in Firefox", "https://github.com/", "Firefox"),
            ("http://127.0.0.1:8080/path", "http://127.0.0.1:8080/path", ""),
            ("visit http://[::1]:8080", "http://[::1]:8080/", ""),
            (
                "в Firefox открой docs.fedoraproject.org/ru/",
                "https://docs.fedoraproject.org/ru/",
                "Firefox",
            ),
            ("Open example.org/Case?q=Happy!", "https://example.org/Case?q=Happy!", ""),
            ("открой http://localhost:3000", "http://localhost:3000/", ""),
        ]:
            with self.subTest(phrase=phrase):
                target = web.parse(phrase)
                self.assertEqual((target.url, target.browser), (url, browser))

    @patch("jarvis.web.launch")
    def test_site_name_fallback(self, launch):
        review = Mock()
        review.confirm.return_value = False
        self.assertEqual(web.parse("open website youtube.com").url, web.YOUTUBE)
        self.assertIn("q=Fedora+Project", web.parse("открой сайт Fedora Project").url)
        assistant.reply("открой сайт Fedora Project", [], brain.DEFAULT, review=review)
        review.confirm.assert_called_once()
        launch.assert_not_called()

    def test_no_invalid_or_accidental_navigation(self):
        for phrase in [
            "don't open chrome",
            "do not open example.org",
            "How to open Chrome",
            "не открывай example.org",
            "открой org.gnome.TextEditor.desktop",
            "включи музыку",
            "open file:///etc/shadow",
            "open javascript:alert(1)",
            "open data:text/html,hi",
            "open https://a@b.example",
            "открой https://a:pass@b.example",
            "open https://example.org:65536",
            "open https://[::1]evil.com",
            "open https://localhost\\evil",
            "open -bad.example",
            "open /tmp/test.com",
            "open https://host.example\nnext",
            "open https://example.org;touch",
        ]:
            self.assertIsNone(web.parse(phrase), phrase)
        with self.assertRaises(ValueError):
            web.parse("open https://example.org/ok?token=secret")
        self.assertEqual(
            web.parse("Open YouTube and search for Fedora").url,
            web.YOUTUBE + "results?search_query=Fedora",
        )
        self.assertIn("q=Linux+%26+Fedora", web.parse("search for Linux & Fedora").url)

    @patch("jarvis.web.launch")
    def test_spoken_url_review(self, launch):
        review = Mock()
        review.confirm.return_value = False
        result = assistant.reply(
            "открой сайт пример точка рф", [], brain.DEFAULT, review=review
        )
        self.assertIn("отменено", result["text"])
        self.assertIn("xn--", review.confirm.call_args.args[0])
        launch.assert_not_called()


class Actions(unittest.TestCase):
    @patch("sys.platform", "linux")
    @patch("jarvis.brain.chat", side_effect=AssertionError)
    def test_direct(self, chat):
        for phrase, step in [
            ("Покажи кнопки", ("press", "")),
            ("Нажми кнопку семь", ("press", "7")),
            ("Jarvis click button seven", ("press", "7")),
            ("Выдели всё", ("select_all", "")),
            ("Select all", ("select_all", "")),
            ("Minimize window", ("minimize", "")),
            ("new tab", ("new_tab", "")),
            ("next tab", ("next", "")),
            ("Scroll down", ("down", "")),
            ("Paste Hi  there!", ("paste", "Hi  there!")),
            ("find in window Fedora", ("find", "Fedora")),
        ]:
            with self.subTest(phrase=phrase):
                review = Mock()
                reply = assistant.reply(phrase, [], brain.DEFAULT, review=review)
                self.assertTrue(reply["private"])
                self.assertEqual(review.submit.call_args.args[1], (step,))
        for action in pilot.DIRECT:
            with self.assertRaises(ValueError):
                pilot.validate([{"action": action}])
        self.assertIsNone(pilot.direct("don't click Delete"))
        self.assertIsNone(pilot.direct("не нажимай кнопку да"))

    @patch("sys.platform", "linux")
    @patch("jarvis.appmenu.start", return_value=True)
    @patch("jarvis.appmenu.catalog")
    def test_launch(self, catalog, start):
        calc = {
            "id": "org.gnome.Calculator.desktop",
            "name": "Калькулятор",
            "base": "Calculator",
        }
        catalog.return_value = [calc]
        for phrase in ("open calculator", "launch calculator", "включи calculator"):
            assistant.reply(phrase, [], brain.DEFAULT)
            start.assert_called_with(calc)
            start.reset_mock()

    @patch("jarvis.appmenu.catalog", side_effect=AssertionError("unexpected GIO"))
    def test_linux_controls_are_not_routed_to_other_desktops(self, catalog):
        review = Mock()
        for platform in ("darwin", "win32"):
            with self.subTest(platform=platform), patch("sys.platform", platform):
                unsupported = ["Покажи кнопки", "Закрой окно"]
                if platform == "win32":
                    unsupported.append("open calculator")
                for phrase in unsupported:
                    self.assertIsNone(
                        appmenu.handle(phrase, review, brain.DEFAULT, None)
                    )
        catalog.assert_not_called()
        review.submit.assert_not_called()
        review.choose_close.assert_not_called()

    @patch("sys.platform", "linux")
    @patch("jarvis.running.tasks.pause")
    @patch("jarvis.running.xclients")
    @patch("jarvis.running.frames")
    def test_xwayland(self, frames, xclients, sleep):
        row = {
            "key": [15, "x11", 345, "Title", "Google-chrome"],
            "app": "Google-chrome",
            "title": "Title",
            "canClose": True,
        }
        frames.return_value = [row]
        review = Mock()
        review.choose_close.return_value = None
        self.assertIn("отменено", running.handle("Закрой окно", review))
        xclients.assert_not_called()
        review.choose_close.return_value = 0
        xclients.side_effect = [True, [row], [row], [], True, ValueError()]
        self.assertIn("Окно закрыто", running.handle("Закрой Хром", review))
        self.assertIn("Не могу подтвердить", running.handle("Close Chrome", review))
        self.assertEqual(xclients.call_args_list[0].args[0], row["key"])

    @patch("jarvis.brain.chat", return_value="I closed the app.")
    def test_model_cannot_report_closing(self, chat):
        result = assistant.reply("What happened?", [], brain.DEFAULT)
        self.assertNotEqual(result["text"], "I closed the app.")
        self.assertIn("на английском", chat.call_args.kwargs["system"])

    def test_no_unintended_close(self):
        for phrase in (
            "don't close steam",
            "не закрывай хром",
            "выключи звук",
            "включи музыку",
            "как закрыть окно",
        ):
            self.assertIsNone(running.handle(phrase, None))


class Speech(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = patch("jarvis.storage.data_dir", return_value=Path(tmp.name))
        directory.start()
        self.addCleanup(directory.stop)

    @staticmethod
    def words(text, score=1):
        return [{"word": word, "conf": score, "end": 1} for word in text.split()]

    def test_mixed(self):
        ru = self.words("включи шум", 0.5)
        en = self.words("could you chrome")
        self.assertEqual(voice.choose(ru, en), "включи chrome")
        self.assertEqual(
            voice.choose(self.words("помощник который час"), en), "помощник который час"
        )
        self.assertEqual(
            voice.choose(ru, self.words("do not open chrome")), "do not open chrome"
        )
        self.assertEqual(
            voice.choose(self.words("не открывай хром"), self.words("open chrome")),
            "не открывай хром",
        )
        self.assertEqual(
            voice.choose(self.words("скалки", 0.6), self.words("close calculator")),
            "close calculator",
        )
        self.assertEqual(voice.choose([], []), "")

    def test_preview_wins_over_competing_live_command(self):
        for ru, en, expected in (
            ("пилот план в начало", "open chrome", "пилот план в начало"),
            ("открой хром", "pilot preview scroll up", "pilot preview scroll up"),
        ):
            self.assertEqual(voice.choose(self.words(ru), self.words(en)), expected)

    @patch("jarvis.voice.ready", return_value=False)
    @patch("jarvis.voice.decode")
    def test_missing_english(self, decode, ready):
        pcm = b"00"
        decode.return_value = self.words("привет")
        self.assertEqual(voice.recognize(pcm), "привет")
        decode.assert_called_once_with(pcm, "ru")
        self.assertEqual(journal.update({"language": "en"})["language"], "en")
        with self.assertRaises(ValueError):
            journal.update({"language": "../test"})

    @patch("jarvis.speech.install")
    @patch("jarvis.speech.supported", return_value=True)
    @patch("jarvis.speech.installed", return_value=True)
    @patch("jarvis.speech.subprocess.run")
    def test_speaker_and_language(self, run, *_):
        run.return_value.stdout = b"RIFF" + b"0" * 48
        speech.configure("ruslan", "normal", "alba")
        self.assertEqual(speech.status()["english"], "alba")
        for text, model in [
            ("Сейчас запущен Chrome", "ru_RU-ruslan"),
            ("Hello Jarvis", "en_GB-alba"),
        ]:
            speech.render(text)
            self.assertIn(model, str(run.call_args.args[0]))
            self.assertEqual(run.call_args.kwargs["input"].decode(), text)
        self.assertIn("en_US-ryan", speech.model("ryan").name)
        for ru, en in [("ryan", ""), ("dmitri", "dmitri"), ("system", "../foo")]:
            with self.assertRaises(ValueError):
                speech.configure(ru, "normal", en)

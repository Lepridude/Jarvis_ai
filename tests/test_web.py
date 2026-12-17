import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from jarvis import assistant, brain, journal, online, web


class BrowserCommands(unittest.TestCase):
    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected LLM"))
    @patch("jarvis.web.launch", return_value="Chrome")
    def test_screenshot(self, launch, chat):
        phrase = "хорошо открой браузер хром и вбей ютюб"
        for model in (brain.DEFAULT, online.ROUTER):
            result = assistant.reply(phrase, [], model)
            launch.assert_called_with(web.Target("YouTube", web.YOUTUBE, "Chrome"))
            self.assertIn("YouTube в Chrome", result["text"])
            self.assertFalse(journal.keep(phrase, result))
            self.assertIn(
                "Проверь интернет",
                assistant.reply("далее что ты можешь", [], model)["text"],
            )
        chat.assert_not_called()

    def test_spelling(self):
        for name in (
            "Ютуб",
            "ютюб",
            "ютьюб",
            "ю туб",
            "YouTube",
            "you tube",
            "youtube.com",
        ):
            with self.subTest(name=name):
                self.assertEqual(web.parse(f"Открой {name} в хроме!").url, web.YOUTUBE)
        self.assertEqual(web.parse("Можешь открыть в Хроме ютуб?").browser, "Chrome")
        self.assertEqual(web.parse("открой браузер").url, web.HOME)
        self.assertEqual(web.parse("Запусти Гугл Хром").browser, "Chrome")
        self.assertEqual(web.parse("зайди на гитхаб").url, "https://github.com/")

    def test_youtube_queries(self):
        for phrase in (
            "найди на ютубе Как чинить кран",
            "открой YouTube и найди Как чинить кран",
            "найди Как чинить кран на Ютубе",
            "найди на ютубе Как чинить кран в Firefox",
        ):
            with self.subTest(phrase=phrase):
                parts = urlsplit(web.parse(phrase).url)
                self.assertEqual(
                    (parts.netloc, parts.path), ("www.youtube.com", "/results")
                )
                self.assertEqual(
                    parse_qs(parts.query), {"search_query": ["Как чинить кран"]}
                )

    def test_google_terms_are_data(self):
        terms = "C++ & Go #1 $(date) --foo"
        for phrase in [
            f"Найди в интернете {terms}",
            f"Загугли {terms}",
            f"Открой хром и вбей {terms}",
            f"Найди {terms} в интернете",
        ]:
            parts = urlsplit(web.parse(phrase).url)
            self.assertEqual(
                (parts.scheme, parts.netloc, parts.path),
                ("https", "www.google.com", "/search"),
            )
            self.assertEqual(parse_qs(parts.query), {"q": [terms]})

    def test_no_accidental_actions(self):
        for phrase in (
            "не открывай хром",
            "как открыть ютуб",
            "открой браузер и выключи звук",
            "найди файл договор",
            "открой file:///etc/passwd",
            "открой хром javascript:alert(1)",
            "вбей пароль",
        ):
            self.assertIsNone(web.parse(phrase), phrase)

    @patch("jarvis.web.launch")
    @patch("jarvis.brain.chat")
    def test_no_network_for_invalid_search(self, chat, launch):
        for phrase in [
            "найди в интернете пароль: секрет123",
            "загугли " + "а" * 351,
            "найди на ютубе",
        ]:
            result = assistant.reply(phrase, [], brain.DEFAULT)
            self.assertEqual(result["source"], "Система")
        launch.assert_not_called()
        chat.assert_not_called()

    @patch("jarvis.online.wiki", return_value={"source": "Википедия"})
    def test_wiki(self, wiki):
        assistant.reply(
            "Джарвис, пожалуйста, узнай в интернете про Линукс", [], brain.DEFAULT
        )
        wiki.assert_called_once_with("Линукс")

    @patch("jarvis.web.sys.platform", "linux")
    @patch(
        "jarvis.web.shutil.which",
        side_effect=lambda n: (
            "/usr/bin/" + n if n in ("chromium-browser", "xdg-open") else None
        ),
    )
    @patch("jarvis.web.start", side_effect=[True, False, True, False, False])
    def test_fedora_chrome_fallback(self, start, which):
        target = web.parse("Открой хром и вбей ютуб")
        self.assertIn("в Chromium", web.navigate(target)["text"])
        start.assert_called_with(["/usr/bin/chromium-browser"], web.YOUTUBE)
        self.assertIn("по умолчанию", web.navigate(target)["text"])
        start.assert_called_with(["/usr/bin/xdg-open"], web.YOUTUBE)
        self.assertIn("Не удалось", web.navigate(target)["text"])

    @patch("jarvis.web.sys.platform", "linux")
    @patch(
        "jarvis.web.shutil.which",
        side_effect=lambda n: "/usr/bin/flatpak" if n == "flatpak" else None,
    )
    @patch("jarvis.web.subprocess.run")
    @patch("jarvis.web.subprocess.Popen")
    def test_flatpak(self, popen, run, which):
        run.return_value.returncode = 0
        popen.return_value.wait.return_value = 0
        result = assistant.reply("Джарвис, открой ютуб в хроме", [], brain.DEFAULT)
        self.assertEqual(result["source"], "Браузер")
        self.assertEqual(
            popen.call_args.args[0],
            ["/usr/bin/flatpak", "run", "com.google.Chrome", web.YOUTUBE],
        )
        self.assertFalse(popen.call_args.kwargs.get("shell"))

    def test_connection_partial_failures(self):
        def probe(host, path, *, timeout):
            self.assertEqual(path, "/")
            if host == "www.youtube.com":
                raise HTTPError(web.YOUTUBE, 403, "Forbidden", {}, None)
            if host == "ru.wikipedia.org":
                raise URLError("unavailable")
            response = MagicMock()
            response.__enter__.return_value.status = 200
            return response

        with patch("jarvis.online.trusted", side_effect=probe) as request:
            result = assistant.reply("Проверь интернет", [], brain.DEFAULT)
        self.assertEqual(request.call_count, 3)
        self.assertIn("Google — есть ответ (HTTP 200)", result["text"])
        self.assertIn("YouTube — ошибка HTTP 403", result["text"])
        self.assertIn("Википедия — нет ответа", result["text"])

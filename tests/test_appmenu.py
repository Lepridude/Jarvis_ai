import os
import unittest
from unittest.mock import Mock, patch

from jarvis import appmenu, assistant, brain, journal, online


def entry(identifier, name):
    return {"id": identifier + ".desktop", "base": name, "name": name, "flatpak": True}


APPS = [
    entry("org.telegram.desktop", "Telegram Desktop"),
    entry("com.discordapp.Discord", "Discord"),
    entry("org.gnome.TextEditor", "Text Editor"),
    entry("org.kde.kate", "Kate"),
    entry("com.visualstudio.code", "Visual Studio Code"),
    entry("com.valvesoftware.Steam", "Steam"),
    entry("org.gnome.Ptyxis", "Terminal"),
    entry("example.Custom", "Моя программа"),
]


@patch("sys.platform", "linux")
class Applications(unittest.TestCase):
    def setUp(self):
        catalog = patch("jarvis.appmenu.catalog", return_value=APPS)
        self.catalog = catalog.start()
        self.addCleanup(catalog.stop)
        bridge = patch("jarvis.appmenu.call", return_value=True)
        self.call = bridge.start()
        self.addCleanup(bridge.stop)
        llm = patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI"))
        self.chat = llm.start()
        self.addCleanup(llm.stop)

    @patch("jarvis.appmenu.process_identity", return_value=("kate", "org.kde.kate"))
    @patch(
        "jarvis.running.frames", return_value=[{"app": "Kate", "key": [321, "x11", 42]}]
    )
    def test_commands(self, frames, identity):
        for phrase, index in [
            ("Джарвис, хорошо, открой телегу", 0),
            ("Пожалуйста, запусти мне приложение Дискорд!", 1),
            ("Пилот, открой Kate", 3),
            ("можешь открыть ви эс код?", 4),
            ("запусти стим", 5),
            ("открой терминал", 6),
            ("Запусти Моя программа", 7),
            ("открой example.Custom.desktop", 7),
        ]:
            with self.subTest(phrase=phrase):
                result = assistant.reply(phrase, [], online.ROUTER)
                self.call.assert_called_with("launch", id=APPS[index]["id"])
                self.assertIn(APPS[index]["name"], result["text"])
                self.assertFalse(journal.keep(phrase, result))

    def test_catalog(self):
        result = assistant.reply("Какие программы установлены?", [], brain.DEFAULT)
        self.assertIn("Telegram Desktop", result["text"])
        self.assertFalse(journal.keep("Покажи приложения", result))
        self.call.assert_not_called()

    def test_kde(self):
        for desktop, ix in (("KDE", 3), ("GNOME", 2)):
            with patch.dict(os.environ, XDG_CURRENT_DESKTOP=desktop):
                assistant.reply("Открой редактор", [], brain.DEFAULT)
                self.call.assert_called_with("launch", id=APPS[ix]["id"])

    def test_ambiguity(self):
        self.catalog.return_value = [
            entry("a.steam", "Steam"),
            entry("b.steam", "Steam"),
        ]
        self.assertIn(
            "несколько", assistant.reply("Запусти Steam", [], brain.DEFAULT)["text"]
        )
        self.call.assert_not_called()
        assistant.reply("открой b.steam.desktop", [], brain.DEFAULT)
        self.call.assert_called_once_with("launch", id="b.steam.desktop")

    def test_offer_choices_without_starting_or_saving(self):
        apps = [entry("a.steam", "Steam"), entry("b.steam", "Steam")]
        apps[0].update(flatpak=False, bin="/usr/bin/steam")
        self.catalog.return_value = apps
        for phrase in ("Открой Steam", "Open Steam", "Запусти Stean"):
            with self.subTest(phrase=phrase):
                result = assistant.reply(phrase, [], online.ROUTER)
                self.assertFalse(journal.keep(phrase, result))
                self.assertEqual(
                    list(result["appChoices"]),
                    [
                        {"id": a["id"], "name": "Steam", "flatpak": a["flatpak"]}
                        for a in apps
                    ],
                )
        self.call.assert_not_called()
        self.assertIn("Steam", appmenu.select_app(result["appChoices"][1]))
        self.call.assert_called_once_with("launch", id="b.steam.desktop")

    def test_selection_rechecks_current_catalog(self):
        choice = appmenu.option(APPS[0])
        for rows in (
            [],
            [dict(APPS[0], name="New")],
            [dict(APPS[0], flatpak=False)],
            [APPS[0], APPS[0]],
            [entry("other", APPS[0]["name"])],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.catalog.return_value = rows
                appmenu.select_app(choice)
        self.call.assert_not_called()

    def test_no_partial_launch_choices(self):
        review = Mock()
        self.catalog.return_value = [
            entry("a.steam", "Steam"),
            entry("b.steam", "Steam"),
        ]
        result = assistant.reply(
            "Открой Steam и вставь текст", [], brain.DEFAULT, review=review
        )
        self.assertNotIn("appChoices", result)
        self.assertIn("Сначала выберите", result["text"])
        self.call.assert_not_called()
        review.submit.assert_not_called()

    def test_large_choice_set_uses_catalog(self):
        self.catalog.return_value = [entry(f"a{i}.steam", "Steam") for i in range(6)]
        result = assistant.reply("Открой Steam", [], brain.DEFAULT)
        self.assertNotIn("appChoices", result)
        self.assertIn("Пилот", result["text"])
        self.call.assert_not_called()

    def test_reject_unsafe_and_unknown(self):
        for item in [
            "Дискор",
            "программа; echo test",
            "/tmp/test.desktop",
            "$(echo)",
            "стим --foo",
            "терминал и выполни ls",
            "вот пароль: 12345",
        ]:
            result = assistant.reply("Открой " + item, [], brain.DEFAULT)
            self.assertTrue(result["private"])
        self.call.assert_not_called()

    @patch("jarvis.appmenu.wait_window", return_value=True)
    def test_open_then_paste(self, wait):
        review = Mock()
        review.submit.return_value = "Вставлено"
        phrase = "Открой Kate и напиши Добрый  день!"
        result = assistant.reply(phrase, [], brain.DEFAULT, review=review)
        wait.assert_called_once_with(APPS[3])
        review.submit.assert_called_once_with(phrase, (("paste", "Добрый  день!"),))
        self.call.assert_called_once_with("launch", id=APPS[3]["id"])
        self.assertFalse(journal.keep(phrase, result))

    def test_no_partial_execution(self):
        review = Mock()
        for phrase in (
            "Открой Kate и вставь пароль: 12345",
            "Открой несуществующее и вставь текст",
        ):
            assistant.reply(phrase, [], brain.DEFAULT, review=review)
        review.submit.assert_not_called()
        self.call.assert_not_called()

    def test_actions_without_wake(self):
        review = Mock()
        for phrase, action, text in [
            ("Найди в окне Отчёт", "find", "Отчёт"),
            ("Вставь Привет!", "paste", "Привет!"),
            ("Следующая вкладка", "next", ""),
            ("Прокрути вниз", "down", ""),
        ]:
            assistant.reply(phrase, [], brain.DEFAULT, review=review)
            review.submit.assert_called_with(phrase, ((action, text),))

    def test_cancel_is_private(self):
        review = Mock()
        review.submit.side_effect = ValueError("Действие отменено.")
        result = assistant.reply("Вставь Привет", [], brain.DEFAULT, review=review)
        self.assertTrue(result["private"])
        self.assertIn("отменено", result["text"])

    def test_not_a_command(self):
        for phrase in ("не открывай стим", "как открыть Kate", "расскажи о дискорде"):
            self.assertIsNone(appmenu.handle(phrase, None, brain.DEFAULT, None))
        self.call.assert_not_called()

    def test_offline_error(self):
        self.catalog.side_effect = ValueError("нет GIO")
        result = assistant.reply("Запусти Discord", [], brain.DEFAULT)
        self.assertIn("--diagnose", result["text"])
        self.call.assert_not_called()

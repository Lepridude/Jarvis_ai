import http.client
import json
import threading
import unittest
from unittest.mock import Mock, patch

from jarvis import assistant, journal, online, pilot, tasks
from jarvis.__main__ import Server


class PreviewTests(unittest.TestCase):
    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI"))
    @patch("jarvis.appmenu.handle", side_effect=AssertionError("unexpected action"))
    @patch("jarvis.web.parse", side_effect=AssertionError("unexpected navigation"))
    def test_preview_precedes_all_tools(self, *_):
        review = Mock()
        text = "Джарвис, Пилот, план следующая вкладка, затем прокрути вниз два раза"
        result = assistant.reply(text, [], online.ROUTER, review=review)
        self.assertEqual(
            pilot.validate(result["plan"]), (("next", ""), ("down", ""), ("down", ""))
        )
        self.assertFalse(journal.keep(text, result))
        self.assertIn("Ничего не выполнено", result["text"])
        for task in (
            "",
            "открой приложение",
            "открой github.com",
            "нажми кнопку 7",
            "найди пароль: a1234",
        ):
            answer = assistant.reply(
                "Пилот, покажи план " + task, [], online.ROUTER, review=review
            )
            self.assertNotIn("plan", answer)
            self.assertTrue(answer["private"])
        self.assertFalse(review.mock_calls)

    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI"))
    def test_chains_and_literal_tail(self, _):
        for phrase in (
            "прокрути вверх на две страницы и увеличь масштаб",
            "scroll up 2 pages and then zoom in",
        ):
            result = pilot.plan(phrase, online.ROUTER)
            self.assertEqual(result, (("up", ""), ("up", ""), ("zoom_in", "")))
        text = "А,  затем открой файл и нажми кнопку!"
        result = pilot.plan("в начало, потом вставь " + text, online.ROUTER)
        self.assertEqual(result, (("start", ""), ("paste", text)))
        reply = assistant.reply(
            "Pilot preview zoom out twice then find in window Report", [], online.ROUTER
        )
        self.assertEqual(
            pilot.validate(reply["plan"]),
            (("zoom_out", ""), ("zoom_out", ""), ("find", "Report")),
        )

    @patch("jarvis.brain.chat", side_effect=AssertionError("unexpected AI"))
    def test_live_chain_is_checked_as_a_whole(self, _):
        review = Mock()
        for bad in (
            "прокрути вверх пять раз",
            "прокрути вверх 4 раза, затем в конец",
            "в начало затем неизвестный шаг",
            "в конец, затем",
            "в начало и вставь токен: secret",
        ):
            result = assistant.reply("Пилот, " + bad, [], online.ROUTER, review=review)
            self.assertEqual(result["source"], "Система", bad)
        review.submit.assert_not_called()
        assistant.reply(
            "Пилот, следующая вкладка и в конец", [], online.ROUTER, review=review
        )
        review.submit.assert_called_once_with(
            "следующая вкладка и в конец", (("next", ""), ("end", ""))
        )

    @patch("jarvis.brain.chat")
    def test_ai_preview_is_explicit_and_never_approves_actions(self, model):
        model.return_value = '{"steps":[{"action":"find","text":"отчёт"}]}'
        review = Mock()
        phrase = "Пилот, план с ИИ отыщи отчёт"
        result = assistant.reply(phrase, [], online.ROUTER, review=review)
        self.assertEqual(result["plan"], [{"action": "find", "text": "отчёт"}])
        self.assertFalse(journal.keep(phrase, result))
        model.return_value = '{"steps":[{"action":"press","text":"7"}]}'
        self.assertNotIn(
            "plan", assistant.reply(phrase, [], online.ROUTER, review=review)
        )
        self.assertFalse(review.mock_calls)

    @patch("jarvis.brain.chat")
    def test_cancel_during_planning(self, model):
        job = tasks.Job()

        def cancel(*args, **kwargs):
            job.stop.set()
            return '{"steps":[{"action":"next"}]}'

        model.side_effect = cancel
        with tasks.bind(job), self.assertRaises(tasks.Cancelled):
            pilot.preview("Пилот, план с ИИ смени вкладку", online.ROUTER, None)


class ExecutePreviewTests(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.addCleanup(self.server.server_close)
        self.server.accounts.resolve = Mock(return_value=("main", None))
        self.server.review = Mock()
        self.server.review.submit.return_value = "Подтверждено"
        worker = threading.Thread(
            target=self.server.serve_forever, args=(0.02,), daemon=True
        )
        worker.start()
        self.addCleanup(self.server.shutdown)

    def send(self, path, body):
        con = http.client.HTTPConnection(self.server.host, timeout=4)
        try:
            con.request(
                "POST",
                path,
                json.dumps(body),
                {"Origin": "http://" + self.server.host, "X-Jarvis": self.server.token},
            )
            reply = con.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            con.close()

    def reserve(self):
        return self.send("/task", {"action": "begin"})[1]["id"]

    @patch("jarvis.brain.chat", side_effect=AssertionError("second planning pass"))
    def test_replay_validates_and_requires_native_review(self, _):
        plan = [{"action": "down"}, {"action": "find", "text": "Документ"}]
        data = {"steps": plan, "job": self.reserve()}
        status, result = self.send("/pilot", data)
        self.assertEqual(status, 200)
        self.assertTrue(result["private"])
        self.assertEqual(self.send("/pilot", data)[0], 400)
        self.server.review.submit.assert_called_once_with(
            "План из предпросмотра", pilot.validate(plan)
        )

    def test_invalid_or_cancelled_job_cannot_dispatch(self):
        steps = [{"action": "down"}]
        for extra in (
            {"action": "press"},
            {"action": "open"},
            {"action": "find", "text": "пароль: 12345"},
            {"action": "focus"},
        ):
            with patch("jarvis.linux.wayland", return_value=True):
                status, _ = self.send(
                    "/pilot", {"job": self.reserve(), "steps": [*steps, extra]}
                )
                self.assertEqual(status, 400)
        job = self.reserve()
        self.send("/task", {"action": "stop", "id": job})
        for identifier in (job, None):
            self.assertEqual(
                self.send("/pilot", {"job": identifier, "steps": steps})[0], 400
            )
        self.server.review.submit.assert_not_called()
        self.server.review = None
        self.assertEqual(
            self.send("/pilot", {"job": self.reserve(), "steps": steps})[0], 400
        )

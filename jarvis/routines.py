"""Named, profile-local voice commands. Only fixed tools, no model-generated actions."""

import difflib
import json
import re
import sys
from datetime import datetime

from . import appmenu, pilot, platforms, storage, tasks
from .safety import looks_secret

TRIGGER = re.compile(
    r"(?:(?:запусти|выполни) )?(?:сценарий|команда|команду)\b|(?:run )?routine\b",
    re.IGNORECASE,
)
TOOLS = {
    "time": "Текущее время",
    "system": "Состояние системы",
    "reminders": "Мои напоминания",
    "notes": "Мои заметки",
    "wait": "Пауза в секундах",
    **({"open": "Открыть программу"} if sys.platform.startswith("linux") else {}),
    **pilot.LABELS,
}


def name(value):
    if not isinstance(value, str) or looks_secret(value):
        raise ValueError("Укажите название без личных данных.")
    title = " ".join(value.casefold().replace("ё", "е").split())
    if not re.fullmatch(r"[а-яa-z0-9][а-яa-z0-9 -]{0,47}", title):
        raise ValueError(
            "Название до 48 символов, только буквы, цифры, пробелы и дефис."
        )
    return title


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("Добавьте от одного до восьми шагов.")
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"action", "value"}:
            raise ValueError("Проверьте шаг сценария.")
        action, value = step["action"], step["value"]
        if not isinstance(action, str) or action not in TOOLS:
            raise ValueError("Неизвестное действие.")
        if action == "open":
            if (
                not isinstance(value, dict)
                or set(value) != {"id", "name", "flatpak"}
                or type(value["flatpak"]) is not bool
                or any(
                    not isinstance(value[k], str)
                    or not value[k]
                    or len(value[k]) > 300
                    or not value[k].isprintable()
                    or looks_secret(value[k])
                    for k in ("name", "id")
                )
            ):
                raise ValueError("Выберите программу из меню.")
        elif action == "wait":
            if not isinstance(value, str) or not re.fullmatch(
                r"[1-9]|[12][0-9]|30", value
            ):
                raise ValueError("Пауза должна длиться от 1 до 30 секунд.")
        elif action in pilot.LABELS:
            pilot.validate([{"action": action, "text": value}])
        elif value != "":
            raise ValueError("У этого шага нет параметров.")
    return steps


def database(con):
    con.execute(
        "CREATE TABLE IF NOT EXISTS routines(name TEXT PRIMARY KEY, steps TEXT NOT NULL)"
    )


def manage(data):
    with storage.db() as con:
        database(con)
        if data:
            title = name(data.get("name"))
            action = data.get("action")
            if action == "save":
                steps = validate(data.get("steps"))
                con.execute(
                    "INSERT INTO routines VALUES(?,?) ON CONFLICT(name) DO UPDATE SET steps=excluded.steps",
                    (title, json.dumps(steps, ensure_ascii=False)),
                )
            elif action == "delete":
                con.execute("DELETE FROM routines WHERE name=?", (title,))
            else:
                raise ValueError("Неизвестное действие.")
        blocked = pilot.unavailable()
        return {
            "tools": {key: label for key, label in TOOLS.items() if key not in blocked},
            "unavailable": blocked,
            "items": [
                {"name": title, "steps": json.loads(raw)}
                for title, raw in con.execute(
                    "SELECT name,steps FROM routines ORDER BY name"
                )
            ],
        }


def execute(title, review):
    title = name(title)
    with storage.db() as con:
        database(con)
        row = con.execute(
            "SELECT steps FROM routines WHERE name=?", (title,)
        ).fetchone()
    if not row:
        raise ValueError("Такого сценария нет. Откройте «Пилот → Сценарии».")
    steps = validate(json.loads(row[0]))
    if not review and any(s["action"] in pilot.LABELS for s in steps):
        raise ValueError("Для действий с окнами запустите приложение Qt.")
    for step in steps:
        if step["action"] == "open":
            appmenu.resolve_choice(step["value"])

    def perform(step, label, more):
        action, value = step["action"], step["value"]
        tasks.checkpoint(f"{label} · {TOOLS[action]}")
        if action == "time":
            return f"Сейчас {datetime.now():%H:%M}."
        if action == "system":
            return platforms.system_info()
        if action == "reminders":
            return "\n".join(storage.reminders()) or "Нет напоминаний."
        if action == "notes":
            return "\n".join(storage.memory_facts()) or "Нет заметок."
        if action == "wait":
            tasks.pause(int(value))
            return f"Пауза {value} с завершена."
        if action == "open":
            app = appmenu.resolve_choice(value)
            result = appmenu.launch(app)
            if not result.ok:
                raise ValueError(result.text)
            if not appmenu.wait_window(app):
                raise ValueError(result.text + " Появление окна не подтверждено.")
            return f"Окно «{app['name']}» доступно."
        return review.checked(f"Сценарий «{title}» · {label}", (action, value), more)

    return pilot.run_steps(steps, perform)


def handle(said, review):
    match = TRIGGER.match(said)
    if not match:
        return None
    title = said[match.end() :].strip(" ,.!?:")
    if not title:
        return {
            "text": "Скажите «Сценарий» и его название. Настройка в разделе «Пилот → Сценарии»."
        }
    title = name(title)
    known = [row["name"] for row in manage({})["items"]]
    if title not in known:
        options = difflib.get_close_matches(title, known, n=3, cutoff=0.65)
        if options:
            return {
                "text": "Не нашёл точного совпадения. Какой сценарий запустить?",
                "routineChoices": options,
            }
    return {"text": execute(title, review)}

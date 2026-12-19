"""Named, profile-local voice commands. Only fixed tools, no model-generated actions."""

import difflib
import json
import re
import sys
import uuid
from datetime import UTC, datetime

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
    **(
        {"open": "Открыть программу"}
        if sys.platform.startswith("linux") or sys.platform == "darwin"
        else {}
    ),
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


CONFLICT = (
    "Сценарий изменён или удалён в другом окне. Обновите список и проверьте шаги."
)


def database(con):
    # Serialize the one-time migration and compare-and-save in one transaction.
    con.execute("PRAGMA secure_delete = ON")
    con.execute("BEGIN IMMEDIATE")
    con.execute(
        "CREATE TABLE IF NOT EXISTS routines(name TEXT PRIMARY KEY, steps TEXT NOT NULL, "
        "id TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL)"
    )
    if "id" not in {r[1] for r in con.execute("PRAGMA table_info(routines)")}:
        con.execute("ALTER TABLE routines ADD COLUMN id TEXT")
        con.execute(
            "ALTER TABLE routines ADD COLUMN version INTEGER NOT NULL DEFAULT 1"
        )
        con.execute("ALTER TABLE routines ADD COLUMN updated TEXT NOT NULL DEFAULT ''")
        con.execute("UPDATE routines SET id=lower(hex(randomblob(16)))")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS routines_id ON routines(id)")
    con.execute(
        "CREATE TABLE IF NOT EXISTS routine_history(id TEXT, version INTEGER, "
        "updated TEXT, steps TEXT, PRIMARY KEY(id, version))"
    )


def check_version(row, expected):
    if (
        not row
        or not isinstance(expected, dict)
        or type(expected.get("version")) is not int
        or expected != {"id": row[0], "version": row[1]}
    ):
        raise ValueError(CONFLICT)


def manage(data):
    with storage.db() as con:
        database(con)
        if data:
            title = name(data.get("name"))
            action = data.get("action")
            row = con.execute(
                "SELECT id,version FROM routines WHERE name=?", (title,)
            ).fetchone()
            if row or action != "save" or data.get("expected") is not None:
                check_version(row, data.get("expected"))
            if action == "history":
                return {
                    "history": [
                        {"version": v, "updated": updated, "steps": json.loads(steps)}
                        for v, updated, steps in con.execute(
                            "SELECT version,updated,steps FROM routine_history WHERE id=? ORDER BY version DESC",
                            (row[0],),
                        )
                    ]
                }
            if action == "save":
                steps = json.dumps(validate(data.get("steps")), ensure_ascii=False)
                now = datetime.now(UTC).isoformat(timespec="seconds")
                if row:
                    con.execute(
                        "INSERT INTO routine_history SELECT id,version,updated,steps FROM routines WHERE name=?",
                        (title,),
                    )
                    con.execute(
                        "DELETE FROM routine_history WHERE id=? AND version<=?",
                        (row[0], row[1] - 10),
                    )
                    con.execute(
                        "UPDATE routines SET steps=?,updated=?,version=version+1 WHERE name=?",
                        (steps, now, title),
                    )
                else:
                    con.execute(
                        "INSERT INTO routines(name,steps,id,version,updated) VALUES(?,?,?,1,?)",
                        (title, steps, uuid.uuid4().hex, now),
                    )
            elif action == "delete":
                con.execute("DELETE FROM routine_history WHERE id=?", (row[0],))
                con.execute("DELETE FROM routines WHERE name=?", (title,))
            else:
                raise ValueError("Неизвестное действие.")
        blocked = pilot.unavailable()
        return {
            "tools": {key: label for key, label in TOOLS.items() if key not in blocked},
            "unavailable": blocked,
            "items": [
                {
                    "name": title,
                    "steps": json.loads(raw),
                    "id": key,
                    "version": version,
                    "updated": updated,
                }
                for title, raw, key, version, updated in con.execute(
                    "SELECT name,steps,id,version,updated FROM routines ORDER BY name"
                )
            ],
        }


def execute(title, review, expected=None):
    title = name(title)
    with storage.db() as con:
        database(con)
        row = con.execute(
            "SELECT id,version,steps FROM routines WHERE name=?", (title,)
        ).fetchone()
        if expected is not None:
            check_version(row, expected)
    if not row:
        raise ValueError("Такого сценария нет. Откройте «Пилот → Сценарии».")
    steps = validate(json.loads(row[2]))
    if not review and any(s["action"] in pilot.LABELS for s in steps):
        raise ValueError("Для действий с окнами запустите приложение Qt.")
    choices = [step["value"] for step in steps if step["action"] == "open"]
    if choices:
        tasks.checkpoint("Проверяю программы сценария")
        menu = appmenu.catalog()
        for choice in choices:
            appmenu.resolve_choice(choice, menu)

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
            if not appmenu.confirm_window(app, review):
                raise ValueError(result.text + " Появление окна не подтверждено.")
            return f"Окно «{app['name']}» доступно."
        return review.checked(f"Сценарий «{title}» · {label}", (action, value), more)

    return pilot.run_steps(steps, perform)


def handle(said, review, expected=None):
    match = TRIGGER.match(said)
    if not match:
        return None
    title = said[match.end() :].strip(" ,.!?:")
    if not title:
        return {
            "text": "Скажите «Сценарий» и его название. Настройка в разделе «Пилот → Сценарии»."
        }
    title = name(title)
    if expected is not None:
        return {"text": execute(title, review, expected)}
    with storage.db() as con:
        database(con)
        known = {
            n: {"id": key, "version": v}
            for n, key, v in con.execute("SELECT name,id,version FROM routines")
        }
    if title not in known:
        options = difflib.get_close_matches(title, known, n=3, cutoff=0.65)
        if options:
            return {
                "text": "Не нашёл точного совпадения. Какой сценарий запустить?",
                "routineChoices": options,
                "routineVersions": {n: known[n] for n in options},
            }
        raise ValueError("Такого сценария нет. Откройте «Пилот → Сценарии».")
    return {"text": execute(title, review, known[title])}

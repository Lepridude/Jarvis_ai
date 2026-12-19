"""Private on-device conversations and user preferences, separate from notes."""

import json
import re
import sqlite3
import sys
import time
from contextlib import contextmanager

from . import brain, online, storage
from .safety import looks_secret

DEFAULTS = {
    "name": "",
    "tone": "neutral",
    "length": "normal",
    "instructions": "",
    "history": True,
    "audio": False,
    "language": "auto",
    "light": sys.platform == "darwin",
    "interrupt": True,
    "model": "",
}
TONES = {
    "neutral": "Спокойный и вежливый тон.",
    "friendly": "Общайся тепло и дружелюбно, на ты.",
    "formal": "Обращайся на вы, используй деловой тон.",
    "butler": "Говори сдержанно и уверенно, на вы, с лёгкой иронией, как личный помощник.",
}
LENGTHS = {
    "normal": "Ответ по существу.",
    "brief": "Ответь в одном-двух предложениях.",
    "full": "Дай развёрнутый ответ с понятными примерами.",
}
PAGE = 50


@contextmanager
def database():
    with storage.db() as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA secure_delete = ON")
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, updated REAL NOT NULL)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, chat INTEGER REFERENCES chats ON DELETE CASCADE, question TEXT, answer TEXT, source TEXT, url TEXT, context INTEGER)"
        )
        con.execute("CREATE INDEX IF NOT EXISTS turns_chat ON turns(chat,id)")
        con.execute(
            "CREATE TABLE IF NOT EXISTS preferences(id INTEGER PRIMARY KEY, data TEXT NOT NULL, active INTEGER REFERENCES chats ON DELETE SET NULL)"
        )
        con.execute("INSERT OR IGNORE INTO preferences VALUES(1,'{}',NULL)")
        yield con


def _profile(con):
    return {
        **DEFAULTS,
        **json.loads(
            con.execute("SELECT data FROM preferences WHERE id=1").fetchone()[0]
        ),
    }


def profile():
    with database() as con:
        return _profile(con)


def update(changes):
    if not isinstance(changes, dict) or changes.keys() - DEFAULTS.keys():
        raise ValueError("Неизвестный параметр профиля.")
    for key, value in changes.items():
        if type(value) is not type(DEFAULTS[key]):
            raise ValueError("Неверное значение настройки.")
        if isinstance(value, str) and (
            len(value) > {"name": 40, "instructions": 600, "model": 200}.get(key, 20)
            or looks_secret(value)
        ):
            raise ValueError("Сократите текст или уберите секретные данные.")
    with database() as con:
        data = {**_profile(con), **changes}
        if (
            data["tone"] not in TONES
            or data["length"] not in LENGTHS
            or data["language"] not in ("auto", "ru", "en")
            or (data["model"] and not brain.local_name(data["model"]))
            or any(not c.isprintable() for c in data["name"])
        ):
            raise ValueError("Проверьте параметры профиля.")
        data["name"] = data["name"].strip()
        data["instructions"] = data["instructions"].strip()
        con.execute(
            "UPDATE preferences SET data=? WHERE id=1",
            (json.dumps(data, ensure_ascii=False),),
        )
        if not data["history"]:
            con.execute("UPDATE preferences SET active=NULL WHERE id=1")
        return data


def prompt(data):
    if not data:
        return brain.SYSTEM
    parts = [TONES[data["tone"]], LENGTHS[data["length"]]]
    if data["name"]:
        parts.append(
            "Имя или обращение пользователя — "
            + data["name"]
            + ". Используй его, когда это уместно."
        )
    if data["instructions"]:
        parts.append("Предпочтения пользователя для диалога — " + data["instructions"])
    return brain.SYSTEM.replace("кратко и точно", "точно") + "\n" + "\n".join(parts)


def keep(question, result):
    # Do not duplicate private tools' output or record raw audio, keys or images.
    if result["source"] in (brain.VISION, "Пилот") and not result.get("conversation"):
        return False
    if re.match(
        r"^(?:(?:джарвис|джервис|джар вис|джарвиз|помощник|jarvis)[ ,.!?-]+)?(?:посмотри окно|что на экране|посмотри на экран|(?:режим )?пилот)\b",
        question,
        re.IGNORECASE,
    ):
        return False
    if result.get("private"):
        return False
    return not any(looks_secret(item) for item in (question, result["text"]))


def valid_id(value):
    return type(value) is int and 0 < value < 2**63


def append(chat, question, result):
    if not keep(question, result):
        return chat
    with database() as con:
        if not _profile(con)["history"]:
            return chat
        now = time.time()
        if chat is None:
            title = " ".join(question.split())[:72]
            chat = con.execute(
                "INSERT INTO chats(title,updated) VALUES(?,?)", (title, now)
            ).lastrowid
        elif (
            not valid_id(chat)
            or not con.execute(
                "UPDATE chats SET updated=? WHERE id=?", (now, chat)
            ).rowcount
        ):
            raise ValueError("Диалог уже удалён. Начните новый.")
        context = bool(result.get("conversation") and result["source"] != online.ROUTER)
        con.execute(
            "INSERT INTO turns(chat,question,answer,source,url,context) VALUES(?,?,?,?,?,?)",
            (
                chat,
                question,
                result["text"][:16000],
                result["source"],
                result.get("url"),
                context,
            ),
        )
        con.execute("UPDATE preferences SET active=? WHERE id=1", (chat,))
        return chat


def library(data):
    action = data.get("action")
    chat = data.get("chat")
    with database() as con:
        if action == "list":
            rows = con.execute(
                "SELECT id,title,updated FROM chats ORDER BY updated DESC,id DESC"
            )
            return {"chats": [dict(row) for row in rows]}
        if action == "resume":
            chat = con.execute("SELECT active FROM preferences WHERE id=1").fetchone()[
                0
            ]
        elif action == "new":
            chat = None
        elif action == "clear":
            con.execute("DELETE FROM chats")
            chat = None
        elif not valid_id(chat):
            raise ValueError("Выберите диалог.")
        elif action == "delete":
            con.execute("DELETE FROM chats WHERE id=?", (chat,))
            return {"deleted": chat}
        elif action not in ("open", "older"):
            raise ValueError("Неизвестная команда истории.")
        if (
            chat is not None
            and not con.execute("SELECT 1 FROM chats WHERE id=?", (chat,)).fetchone()
        ):
            raise ValueError("Этот диалог уже удалён.")
        if action != "older":
            con.execute(
                "UPDATE preferences SET active=? WHERE id=1",
                (chat if _profile(con)["history"] else None,),
            )
        before = data.get("before") if action == "older" else 2**63 - 1
        if not valid_id(before):
            raise ValueError("Неверная граница истории.")
        rows = con.execute(
            "SELECT * FROM turns WHERE chat=? AND id<? ORDER BY id DESC LIMIT ?",
            (chat, before, PAGE + 1),
        ).fetchall()
        context = []
        if action != "older":
            turns = con.execute(
                "SELECT question,answer FROM turns WHERE chat=? AND context=1 ORDER BY id DESC LIMIT 3",
                (chat,),
            ).fetchall()
            for row in reversed(turns):
                context.extend(
                    [
                        {"role": "user", "content": row[0][:600]},
                        {"role": "assistant", "content": row[1][:600]},
                    ]
                )
        return {
            "chat": chat,
            "turns": [dict(r) for r in reversed(rows[:PAGE])],
            "more": len(rows) > PAGE,
            "context": context,
        }

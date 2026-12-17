"""OpenUltron assistant_tools adapted for local SQLite and Russian reminders."""

import sqlite3
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta

from .platforms import data_root


def data_dir():
    return data_root() / "jarvis-ai"


account = ContextVar("account", default="main")


def account_dir():
    key = account.get()
    return data_dir() if key == "main" else data_dir() / "accounts" / key


@contextmanager
def db():
    folder = account_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(folder / "jarvis.sqlite", timeout=5)) as con, con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS memory (id INTEGER PRIMARY KEY, fact TEXT UNIQUE)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, due REAL, text TEXT)"
        )
        yield con


def memory_facts(limit=40):
    with db() as con:
        return [
            r[0]
            for r in con.execute(
                "SELECT fact FROM memory ORDER BY id DESC LIMIT ?", (limit,)
            )
        ]


def reminders():
    with db() as con:
        return [
            f"{datetime.fromtimestamp(ts):%d.%m %H:%M:%S} · {text}"
            for ts, text in con.execute("SELECT due,text FROM reminders ORDER BY due")
        ]


def pop_due():
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        due = con.execute(
            "SELECT id,text FROM reminders WHERE due<=? ORDER BY due", (time.time(),)
        ).fetchall()
        con.executemany("DELETE FROM reminders WHERE id=?", [(r[0],) for r in due])
        return [r[1] for r in due]


def _parse_when(at: str | None, in_minutes: float | None) -> datetime | None:
    if in_minutes not in (None, ""):
        try:
            return datetime.now() + timedelta(minutes=float(in_minutes))
        except (TypeError, ValueError):
            return None
    raw = str(at or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%H:%M"):
        try:
            when = datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            when = datetime.combine(date.today(), when.time())
            if when < datetime.now():
                when += timedelta(days=1)
        return when
    return None

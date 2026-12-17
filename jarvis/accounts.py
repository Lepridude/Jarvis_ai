"""On-device accounts. Keep the original database as the primary profile."""

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager

from . import storage
from .weather import Weather


@contextmanager
def registry():
    folder = storage.data_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "accounts.sqlite", timeout=5)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY, name TEXT UNIQUE, salt BLOB, secret BLOB)"
        )
        db.execute("INSERT OR IGNORE INTO accounts VALUES('main','Основной',NULL,NULL)")
        yield db


def digest(password, salt):
    if (
        not isinstance(password, str)
        or not 8 <= len(password) <= 128
        or not password.strip()
    ):
        raise ValueError("Длина пароля должна быть от 8 до 128 символов.")
    return hashlib.scrypt(
        password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024
    )


class Accounts:
    def __init__(self):
        self.lock = threading.RLock()
        self.sessions = {}
        self.failures = []
        self.primary_weather = Weather()

    def resolve(self, token):
        with self.lock:
            if token:
                return self.sessions.get(token)
            if not (storage.data_dir() / "accounts.sqlite").exists():
                return ("main", self.primary_weather)
            with registry() as db:
                if (
                    db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
                    and db.execute(
                        "SELECT secret FROM accounts WHERE id='main'"
                    ).fetchone()[0]
                    is None
                ):
                    return ("main", self.primary_weather)
        return None

    def handle(self, data, token):
        with self.lock, registry() as db:
            action = data.get("action", "list")
            current = self.sessions.get(token)
            if (
                not token
                and db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
                and db.execute(
                    "SELECT secret FROM accounts WHERE id='main'"
                ).fetchone()[0]
                is None
            ):
                current = ("main", self.primary_weather)
            if action == "list":
                rows = db.execute(
                    "SELECT id,name,secret IS NOT NULL FROM accounts ORDER BY rowid"
                ).fetchall()
                return {
                    "current": current[0] if current else None,
                    "items": [
                        {"id": i, "name": name, "locked": bool(locked)}
                        for i, name, locked in rows
                    ],
                }
            if action == "logout":
                self.sessions.pop(token, None)
                if current and current[0] == "main":
                    self.primary_weather = Weather()
                return {}
            password = data.get("password", "")
            now = time.monotonic()
            self.failures = [t for t in self.failures if now - t < 30]
            if len(self.failures) >= 5:
                raise ValueError("Много попыток. Подождите 30 секунд.")
            if action == "login":
                identity = data.get("id")
                if not isinstance(identity, str):
                    raise ValueError("Выберите аккаунт.")
                row = db.execute(
                    "SELECT salt,secret FROM accounts WHERE id=?", (identity,)
                ).fetchone()
                if not row or (
                    row[1] is not None
                    and not hmac.compare_digest(row[1], digest(password, row[0]))
                ):
                    self.failures.append(now)
                    raise ValueError("Неверный пароль.")
            elif action == "create":
                name = data.get("name")
                if (
                    not isinstance(name, str)
                    or not 1 <= len(name.strip()) <= 40
                    or not name.isprintable()
                ):
                    raise ValueError("Введите имя аккаунта, до 40 символов.")
                if any(
                    n.casefold() == name.strip().casefold()
                    for (n,) in db.execute("SELECT name FROM accounts")
                ):
                    raise ValueError("Это имя уже занято.")
                identity = secrets.token_hex(16)
                salt = secrets.token_bytes(16)
                db.execute(
                    "INSERT INTO accounts VALUES(?,?,?,?)",
                    (identity, name.strip(), salt, digest(password, salt)),
                )
            elif action == "password" and current:
                identity = current[0]
                salt, old = db.execute(
                    "SELECT salt,secret FROM accounts WHERE id=?", (identity,)
                ).fetchone()
                if old is not None and not hmac.compare_digest(
                    old, digest(data.get("old", ""), salt)
                ):
                    self.failures.append(now)
                    raise ValueError("Неверный текущий пароль.")
                salt = secrets.token_bytes(16)
                db.execute(
                    "UPDATE accounts SET salt=?,secret=? WHERE id=?",
                    (salt, digest(password, salt), identity),
                )
                self.sessions = {
                    k: v for k, v in self.sessions.items() if v[0] != identity
                }
            else:
                raise ValueError("Выберите действие.")
            self.sessions.pop(token, None)
            new = secrets.token_urlsafe(32)
            self.sessions[new] = (identity, Weather())
            return {"token": new}

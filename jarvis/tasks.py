"""One-shot jobs shared between the HTTP worker and the Qt review thread."""

import secrets
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

current = ContextVar("current_task", default=None)


class Cancelled(ValueError):
    pass


class Job:
    def __init__(self):
        self.created = time.monotonic()
        self.started = False
        self.stop = threading.Event()
        self.stage = "Обрабатываю запрос"
        self.completed = ()

    def summary(self):
        return "\n".join(
            (
                *self.completed,
                "Задача остановлена. Уже переданные действия не отменены.",
            )
        )


@contextmanager
def bind(job):
    token = current.set(job)
    try:
        checkpoint()
        yield
    finally:
        current.reset(token)


def checkpoint(stage=None):
    job = current.get()
    if job:
        if job.stop.is_set():
            raise Cancelled(job.summary())
        if stage:
            job.stage = stage


def completed(detail):
    job = current.get()
    if job:
        job.completed += (detail,)
    checkpoint()


def pause(seconds):
    job = current.get()
    if job:
        job.stop.wait(seconds)
        checkpoint()
    else:
        time.sleep(seconds)


class Registry:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}

    def control(self, owner, data):
        with self.lock:
            now = time.monotonic()
            for key, job in list(self.jobs.items()):
                if not job.started and now - job.created > 30:
                    del self.jobs[key]
            if data == {"action": "begin"}:
                if len(self.jobs) >= 64:
                    raise ValueError("Слишком много запросов. Повторите позже.")
                identifier = secrets.token_hex(16)
                self.jobs[owner, identifier] = Job()
                return {"id": identifier}
            key = owner, data.get("id")
            job = self.jobs.get(key)
            if job is None:
                return {"done": True}
            if data.get("action") == "stop":
                job.stop.set()
                if not job.started:
                    del self.jobs[key]
            return {
                "stage": job.stage,
                "stopped": job.stop.is_set(),
                "steps": job.completed,
            }

    @contextmanager
    def run(self, owner, identifier):
        # Older clients don't reserve jobs.
        if identifier is None:
            yield
            return
        key = owner, identifier
        with self.lock:
            job = self.jobs.get(key)
            if job is None or job.started or time.monotonic() - job.created > 30:
                raise ValueError("Задача недоступна.")
            job.started = True
        try:
            with bind(job):
                yield
                checkpoint()
        finally:
            with self.lock:
                del self.jobs[key]

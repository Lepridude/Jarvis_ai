"""One-shot jobs shared between the HTTP worker and the Qt review thread."""

import secrets
import select
import socket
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
        self.voice_lock = threading.Lock()
        self.detector = None
        self.connection = None
        self.last_seen = None
        self.finished = threading.Event()
        self.stop = threading.Event()
        self.stage = "Обрабатываю запрос"
        self.completed = ()

    def cancelled(self):
        # HTTP/1.0: after reading the entire request, EOF means the UI left.
        if self.last_seen is not None and time.monotonic() - self.last_seen >= 3:
            self.stop.set()
        if self.connection is not None and not self.stop.is_set():
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                if readable and not self.connection.recv(1, socket.MSG_PEEK):
                    self.stop.set()
            except (ValueError, OSError):
                self.stop.set()
        return self.stop.is_set()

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
        if job.cancelled():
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
        end = time.monotonic() + seconds
        while True:
            checkpoint()
            left = end - time.monotonic()
            if left <= 0:
                return
            job.stop.wait(min(0.1, left))
    else:
        time.sleep(seconds)


class Registry:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}

    def listening(self, owner, identifier):
        with self.lock:
            job = self.jobs.get((owner, identifier))
            if job is None or not job.started or job.stop.is_set():
                raise ValueError("Нет активной задачи.")
            return job

    def check_connections(self):
        with self.lock:
            active = [job for job in self.jobs.values() if job.started]
        for job in active:
            job.cancelled()

    def stop_all(self):
        with self.lock:
            for job in self.jobs.values():
                job.stop.set()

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
            if not isinstance(data.get("id"), str) or data.get("action") not in (
                "stop",
                "status",
            ):
                raise ValueError("Неизвестный запрос задачи.")
            key = owner, data.get("id")
            job = self.jobs.get(key)
            if job is None:
                return {"done": True}
            if data.get("action") == "stop":
                job.stop.set()
                if not job.started:
                    del self.jobs[key]
                    job.finished.set()
            elif job.last_seen is not None and not job.cancelled():
                job.last_seen = now
        # Never hold the registry lock while the worker exits.
        if data["action"] == "stop":
            job.finished.wait(0.05)
        elif data.get("background") is True:
            # Hidden tabs throttle setTimeout. Pace their status requests here.
            job.finished.wait(0.5)
        return {
            "stage": job.stage,
            "stopped": job.stop.is_set(),
            "pending": not job.finished.is_set(),
            "steps": job.completed,
        }

    @contextmanager
    def run(self, owner, identifier, connection=None):
        # Older clients don't reserve jobs.
        if identifier is None:
            job = Job()
            job.connection = connection
            with bind(job):
                yield
                checkpoint()
            return
        if not isinstance(identifier, str):
            raise TypeError("Задача недоступна.")
        key = owner, identifier
        with self.lock:
            job = self.jobs.get(key)
            if job is None or job.started or time.monotonic() - job.created > 30:
                raise ValueError("Задача недоступна.")
            job.started = True
            job.connection = connection
            if connection is not None:
                job.last_seen = time.monotonic()
        try:
            with bind(job):
                yield
                checkpoint()
        finally:
            job.finished.set()
            with self.lock:
                del self.jobs[key]

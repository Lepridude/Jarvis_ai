"""Jarvis AI: Russian adaptation of the OpenUltron instant-command dispatcher."""

import re
import shutil
from datetime import datetime

from . import brain, storage
from .calculator import calculate
from .files import find_files
from .linux import desktop, sequence
from .safety import looks_secret
from .weather import Weather

HELP = """Попробуйте сказать или написать
• Который час? / Какая сегодня дата? / Состояние системы
• Посчитай (42 + 8) * 2
• Открой калькулятор / редактор / файлы / браузер
• Пилот, открой редактор и выключи звук
• Найди файл отчёт
• Громче / тише / выключи звук / включи звук
• Включи музыку / пауза / следующий трек / предыдущий трек
• Запомни купить чай / что ты помнишь / забудь купить чай
• Напомни через пять минут проверить чай / напомни в 18:30 о встрече
• Мои напоминания / отмени напоминание 1
• Какая сейчас погода? / Мои координаты (выберите место в разделе «Погода»)
• Погода Москва (запрос к Open-Meteo)"""
WAKE = re.compile(
    r"^(?:джарвис|джервис|джар вис|джарвиз|помощник|jarvis)\b[\s,!.?—-]*", re.IGNORECASE
)
NUMBERS = dict(
    zip(
        [
            "ноль",
            "один",
            "два",
            "три",
            "четыре",
            "пять",
            "шесть",
            "семь",
            "восемь",
            "девять",
            "десять",
            "одиннадцать",
            "двенадцать",
            "тринадцать",
            "четырнадцать",
            "пятнадцать",
            "шестнадцать",
            "семнадцать",
            "восемнадцать",
            "девятнадцать",
            "двадцать",
        ],
        range(21),
    )
)
NUMBERS.update(
    одну=1, одна=1, две=2, тридцать=30, сорок=40, пятьдесят=50, шестьдесят=60
)
OPERATORS = {
    "умножить на": "*",
    "разделить на": "/",
    "плюс": "+",
    "минус": "-",
    "в степени": "^",
}


def numbered(rows):
    return "\n".join(f"{i}. {item}" for i, item in enumerate(rows, 1))


def instant(said, weather=None):
    text = WAKE.sub("", said.strip()).strip(" .,!?:")
    cmd = " ".join(text.lower().replace("ё", "е").split())
    now = datetime.now()
    if cmd in ("", "привет", "здравствуй", "ты здесь"):
        return "Я на связи. Чем помочь?"
    if cmd in ("помощь", "команды", "что ты умеешь", "список команд"):
        return HELP
    if cmd in (
        "время",
        "сколько времени",
        "который час",
        "сколько сейчас времени",
        "сколько время",
    ):
        return f"Сейчас {now:%H:%M}."
    if cmd in (
        "дата",
        "какая сегодня дата",
        "какое сегодня число",
        "какой сегодня день",
    ):
        day = [
            "понедельник",
            "вторник",
            "среда",
            "четверг",
            "пятница",
            "суббота",
            "воскресенье",
        ][now.weekday()]
        return f"Сегодня {day}, {now:%d.%m.%Y}."
    if cmd in ("состояние системы", "место на диске", "сколько места на диске"):
        disk = shutil.disk_usage("/")
        with open("/proc/meminfo") as f:
            mem = dict(line.split(":") for line in f)
        ram = int(mem["MemAvailable"].split()[0]) / 1024**2
        return f"Доступно {ram:.1f} ГиБ оперативной памяти. Свободно {disk.free / 1024**3:.1f} из {disk.total / 1024**3:.1f} ГиБ на системном разделе."
    if cmd.startswith(("посчитай ", "сколько будет ")) or re.fullmatch(
        r"[\d ()+*/.,^%-]+", cmd
    ):
        expr = (
            cmd.removeprefix("посчитай ")
            .removeprefix("сколько будет ")
            .replace(",", ".")
        )
        for word, op in OPERATORS.items():
            expr = expr.replace(word, op)
        expr = re.sub(r"[а-я]+", lambda m: str(NUMBERS.get(m[0], m[0])), expr)
        try:
            return "Получается " + calculate(expr) + "."
        except (ValueError, TypeError, SyntaxError, ArithmeticError, RecursionError):
            return "Не могу вычислить выражение. Пример — посчитай (12 + 30) * 2."
    if m := re.fullmatch(r"(?:режим )?пилот[ ,:]+(.+)", cmd):
        return sequence(m[1])
    if m := re.fullmatch(r"найди файл(?:ы)? (.+)", text, re.IGNORECASE):
        return (
            numbered(find_files(m[1]))
            or "Подходящих файлов в стандартных папках не нашёл."
        )
    if cmd in ("память", "что ты помнишь", "мои заметки"):
        return numbered(storage.memory_facts()) or "У меня пока нет заметок."
    if m := re.fullmatch(r"(запомни|забудь)[ ,:]+(.+)", text, re.IGNORECASE):
        fact = m[2].strip()
        if looks_secret(fact):
            return "Похоже на секретные данные. Не буду их сохранять."
        with storage.db() as con:
            if m[1].lower() == "запомни":
                con.execute("INSERT OR IGNORE INTO memory(fact) VALUES (?)", (fact,))
                return "Запомнил."
            count = con.execute("DELETE FROM memory WHERE fact=?", (fact,)).rowcount
            return (
                "Заметка удалена."
                if count
                else "Не нашёл такую заметку. Укажите точный текст."
            )
    if cmd in ("напоминания", "мои напоминания", "покажи напоминания"):
        return numbered(storage.reminders()) or "Напоминаний пока нет."
    if m := re.fullmatch(r"отмени напоминание (\d{1,5}|[а-я]+)", cmd):
        number = int(m[1]) if m[1].isdigit() else NUMBERS.get(m[1], 0)
        with storage.db() as con:
            if (
                number > 0
                and con.execute(
                    "DELETE FROM reminders WHERE id=(SELECT id FROM reminders ORDER BY due LIMIT 1 OFFSET ?)",
                    (number - 1,),
                ).rowcount
            ):
                return "Напоминание отменено."
        return "Нет такого напоминания."
    if cmd.startswith("напомни"):
        when = None
        if m := re.fullmatch(
            r"напомни(?: мне)? через (?:(\d{1,5}|[а-я]+) )?(секунд[уы]?|минут[уы]?|час(?:а|ов)?)[ ,]+(.+)",
            text,
            re.IGNORECASE,
        ):
            raw = (m[1] or "1").lower()
            n = int(raw) if raw.isdigit() else NUMBERS.get(raw, 0)
            minutes = n * {"с": 1 / 60, "м": 1, "ч": 60}[m[2][0].lower()]
            if 0 < minutes <= 43200:
                when = storage._parse_when(None, minutes)
            task = m[3]
        elif m := re.fullmatch(
            r"напомни(?: мне)? в (\d{1,2}:\d{2})[ ,]+(.+)", text, re.IGNORECASE
        ):
            when = storage._parse_when(m[1], None)
            task = m[2]
        if not when:
            return "Например, напомни через 5 минут проверить чай или напомни в 18:30 о встрече."
        if looks_secret(task):
            return "Не буду сохранять секретные данные."
        with storage.db() as con:
            con.execute(
                "INSERT INTO reminders(due,text) VALUES (?,?)", (when.timestamp(), task)
            )
        return f"Напомню {when:%d.%m в %H:%M:%S} — {task}."
    if answer := (weather or Weather()).answer(cmd):
        return answer
    if m := re.fullmatch(r"погода (?:в )?([а-яa-z -]{2,80})", cmd):
        return brain.weather(m[1])
    return desktop(cmd)


def reply(text, history, model, weather=None):
    result = instant(text, weather)
    if result is not None:
        return {"text": result, "source": "Команда"}
    return {"text": brain.chat(WAKE.sub("", text), history, model), "source": model}

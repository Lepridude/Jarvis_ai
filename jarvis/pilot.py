"""Plan a small set of reviewable actions. Never run model output as code."""

import json
import re
import unicodedata

from . import brain
from .safety import looks_secret

LABELS = {
    "paste": "Вставить текст",
    "find": "Найти в окне",
    "next": "Следующая вкладка",
    "previous": "Предыдущая вкладка",
    "zoom_in": "Увеличить масштаб",
    "zoom_out": "Уменьшить масштаб",
    "down": "На страницу вниз",
    "up": "На страницу вверх",
    "start": "В начало документа",
    "end": "В конец документа",
    "focus": "Показать окно",
}
ALIASES = {
    "следующая вкладка": "next",
    "предыдущая вкладка": "previous",
    "увеличь масштаб": "zoom_in",
    "уменьши масштаб": "zoom_out",
    "прокрути вниз": "down",
    "прокрути вверх": "up",
    "в начало": "start",
    "в конец": "end",
    "покажи окно": "focus",
}
INSTRUCTIONS = """Ты составляешь план для активного приложения. Верни только JSON вида
{"steps":[{"action":"find","text":"отчёт"},{"action":"zoom_in"}]}.
Разрешено 1-4 действия. Для paste (составить и вставить текст в уже выбранное поле)
и find (поиск в окне) укажи text одной строкой до 600 символов.
Остальные действия без текста: next и previous (вкладки), zoom_in, zoom_out, down, up,
start, end (прокрутка), focus (показать окно). Никаких команд терминала, платежей,
отправки сообщений, паролей, установки или удаления. Если задача невыполнима, верни {"steps":[]}.
Не добавляй действий от себя. /no_think"""
ERROR = "Не удалось составить допустимый план. Пример — «Пилот, найди договор»."


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 4:
        raise ValueError(ERROR)
    output = []
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"action", "text"}:
            raise ValueError(ERROR)
        action = step.get("action")
        text = step.get("text", "")
        if (
            not isinstance(action, str)
            or action not in LABELS
            or not isinstance(text, str)
        ):
            raise ValueError(ERROR)
        if (action in ("paste", "find")) != bool(text.strip()) or len(text) > 600:
            raise ValueError(ERROR)
        if any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in text
        ) or looks_secret(text):
            raise ValueError("Секретные данные или управляющие символы не допускаются.")
        output.append((action, text.strip()))
    return tuple(output)


def plan(task, model, key=None):
    if not task.strip() or len(task) > 1200 or looks_secret(task):
        raise ValueError(ERROR)
    if action := ALIASES.get(task.lower().strip(" .!?")):
        return validate([{"action": action}])
    match = re.fullmatch(r"(вставь|найди)(?: в окне)?[ :]+(.+)", task, re.IGNORECASE)
    if match:
        return validate(
            [
                {
                    "action": "paste" if match[1].lower() == "вставь" else "find",
                    "text": match[2],
                }
            ]
        )
    if re.match(r"^(составь|подготовь|напиши)\b", task, re.IGNORECASE):
        draft = brain.chat(
            task,
            [],
            model,
            key,
            system="Напиши только запрошенный текст на русском одной строкой до 450 символов, без пояснений, команд и форматирования. /no_think",
            strict=True,
        )
        return validate([{"action": "paste", "text": " ".join(draft.splitlines())}])
    raw = brain.chat(
        task, [], model, key, system=INSTRUCTIONS, structured=True, strict=True
    )
    try:
        steps = json.loads(raw)["steps"]
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise ValueError(ERROR) from exc
    return validate(steps)


def execute(adapter, target, steps, clipboard, wait):
    """Run only after native approval. Check window identity at every shortcut."""
    adapter.activate(target)
    for _ in range(20):
        wait(50)
        if adapter.active() == target:
            break

    def check():
        if adapter.active() != target:
            raise ValueError("Фокус изменился. Выполнение остановлено.")

    check()
    for action, text in steps:
        check()
        if action == "focus":
            continue
        if action == "find":
            adapter.shortcut("find")
            wait(350)
            check()
        if text:
            clipboard.setText(text)
            wait(90)
            check()
            adapter.shortcut("paste")
        else:
            adapter.shortcut(action)
        wait(260)
    return "Действия переданы окну. Проверьте результат."

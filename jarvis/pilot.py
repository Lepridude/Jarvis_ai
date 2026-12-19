"""Plan a small set of reviewable actions. Never run model output as code."""

import json
import re
import unicodedata

from . import brain, linux, tasks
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
# These additional actions require a direct request, never a generated plan.
DIRECT = {
    "press": "Нажать кнопку",
    "select_all": "Выделить весь текст",
    "minimize": "Свернуть окно",
    "maximize": "Переключить развёрнутое окно",
    "new_tab": "Создать вкладку редактора",
}
DIRECT_COMMANDS = {
    "покажи кнопки": "press",
    "список кнопок": "press",
    "show buttons": "press",
    "list buttons": "press",
    "выдели всё": "select_all",
    "выдели все": "select_all",
    "select all": "select_all",
    "сверни окно": "minimize",
    "minimize window": "minimize",
    "переключи размер окна": "maximize",
    "toggle maximize": "maximize",
    "новая вкладка": "new_tab",
    "new tab": "new_tab",
    "создай вкладку": "new_tab",
}
DIGITS = (
    "ноль zero",
    "один one",
    "два two",
    "три three",
    "четыре four",
    "пять five",
    "шесть six",
    "семь seven",
    "восемь eight",
    "девять nine",
)


def direct(phrase):
    if action := DIRECT_COMMANDS.get(phrase.casefold()):
        return ((action, ""),)
    if match := re.fullmatch(
        r"(?:нажми(?: на)?(?: кнопку)?|click(?: the)?(?: button)?|press button) (.+)",
        phrase,
        re.IGNORECASE,
    ):
        label = match[1].strip(' «»"')
        if (
            not label
            or len(label) > 100
            or not label.isprintable()
            or looks_secret(label)
        ):
            raise ValueError("Укажите короткое название кнопки без личных данных.")
        for n, names in enumerate(DIGITS):
            if label.casefold() in names.split():
                label = str(n)
        return (("press", label),)
    return None


ALIASES = {
    "next tab": "next",
    "previous tab": "previous",
    "zoom in": "zoom_in",
    "zoom out": "zoom_out",
    "scroll down": "down",
    "scroll up": "up",
    "go to top": "start",
    "go to bottom": "end",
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
start, end (прокрутка)%(focus)s. Никаких команд терминала, платежей,
отправки сообщений, паролей, установки или удаления. Если задача невыполнима, верни {"steps":[]}.
Не добавляй действий от себя. /no_think"""
ERROR = "Не удалось составить допустимый план. Пример — «Пилот, найди договор»."


def unavailable():
    if linux.wayland():
        return {"focus": "Действие «Показать окно» недоступно в Wayland."}
    return {}


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 4:
        raise ValueError(ERROR)
    output = []
    blocked = unavailable()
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
        if action in blocked:
            raise ValueError(blocked[action])
        if (action in ("paste", "find")) != bool(text.strip()) or len(text) > 600:
            raise ValueError(ERROR)
        if any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in text
        ) or looks_secret(text):
            raise ValueError("Секретные данные или управляющие символы не допускаются.")
        output.append((action, text.strip()))
    return tuple(output)


PREVIEW = re.compile(
    r"^(?:(?:режим )?пилот[ ,:]+(?:покажи )?план|pilot[ ,:]+preview)\b",
    re.IGNORECASE,
)
SEPARATOR = re.compile(
    r"(?:[,;]\s*(?:(?:и затем|затем|потом|и|and then|then|and)\s+)?"
    r"|\s+(?:и затем|затем|потом|и|and then|then|and)\s+)",
    re.IGNORECASE,
)
LITERAL = re.compile(
    r"(вставь(?: в окн[ое])?|напечатай|paste|type|найди(?: в окне)?|find(?: in (?:the )?window)?)[ :]+(.+)",
    re.IGNORECASE,
)
COUNTS = {
    word: n
    for n, words in enumerate(DIGITS[1:5], 1)
    for word in (*words.split(), str(n))
}
COUNTS.update(одну=1, две=2, twice=2)
LOCAL_HELP = (
    "Для локального плана выберите до четырёх действий с окном. "
    "Например, «Пилот, план следующая вкладка, затем прокрути вниз два раза»."
)


def navigation(phrase):
    phrase = " ".join(phrase.casefold().strip(" .!?").split())
    if action := ALIASES.get(phrase):
        return [action]
    # Expand only bounded navigation. Never repeat typing or a button press.
    match = re.fullmatch(
        r"(прокрути вниз|прокрути вверх|увеличь масштаб|уменьши масштаб|scroll down|scroll up|zoom in|zoom out)"
        r" (?:на )?(\w+)(?: раз[а]?| страниц[уы]?| times?| pages?)?",
        phrase,
    )
    if not match:
        return None
    if match[2] not in COUNTS:
        raise ValueError(LOCAL_HELP)
    return [ALIASES[match[1]]] * COUNTS[match[2]]


def instant_steps(task):
    """Match the whole request. A literal consumes everything up to the end."""
    if not task.strip() or len(task) > 1200 or looks_secret(task):
        raise ValueError(ERROR)
    steps = []
    rest = task.strip()
    while True:
        if literal := LITERAL.fullmatch(rest):
            action = (
                "find"
                if literal[1].casefold().startswith(("найди", "find"))
                else "paste"
            )
            steps.append({"action": action, "text": literal[2]})
            break
        split = SEPARATOR.search(rest)
        part = rest[: split.start()] if split else rest
        actions = navigation(part)
        if not actions:
            if steps:
                raise ValueError(LOCAL_HELP)
            return None
        steps.extend({"action": action} for action in actions)
        if not split:
            break
        if len(steps) >= 4:
            raise ValueError(LOCAL_HELP)
        rest = rest[split.end() :]
    if len(steps) > 4:
        raise ValueError(LOCAL_HELP)
    return validate(steps)


def preview(said, model, key):
    """A reserved route: even unsupported requests must never reach live tools."""
    prefix = PREVIEW.match(said)
    if not prefix:
        return None
    task = said[prefix.end() :].lstrip(" ,:")
    ai = re.match(r"(?:с ии|with ai)\b", task, re.IGNORECASE)
    if ai:
        task = task[ai.end() :].lstrip(" ,:")
    if not task:
        raise ValueError(LOCAL_HELP)
    tasks.checkpoint("Готовлю план без выполнения")
    steps = plan(task, model, key) if ai else instant_steps(task)
    if not steps:
        raise ValueError(LOCAL_HELP)
    tasks.checkpoint()
    lines = ["Предпросмотр. Ничего не выполнено."]
    for number, (action, text) in enumerate(steps, 1):
        detail = f" — «{text}»" if text else ""
        lines.append(f"{number}. {LABELS[action]}{detail}")
    if any(text for _, text in steps):
        lines.append(
            "Проверьте текст и поле ввода. Выполнение может заменить буфер обмена."
        )
    return {
        "source": "Пилот · план с ИИ" if ai else "Пилот · локальный план",
        "private": True,
        "text": "\n".join(lines),
        "plan": [{"action": action, "text": text} for action, text in steps],
    }


def plan(task, model, key=None):
    if steps := instant_steps(task):
        return steps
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
    instructions = INSTRUCTIONS % {
        "focus": "" if "focus" in unavailable() else ", focus (показать окно)"
    }
    raw = brain.chat(
        task, [], model, key, system=instructions, structured=True, strict=True
    )
    try:
        steps = json.loads(raw)["steps"]
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise ValueError(ERROR) from exc
    return validate(steps)


def execute(adapter, target, steps, clipboard, wait):
    """Run only after native approval. Check window identity at every shortcut."""
    tasks.checkpoint("Переключаю окно")
    adapter.activate(target)
    for _ in range(20):
        tasks.checkpoint()
        wait(50)
        if adapter.active() == target:
            break

    def check():
        tasks.checkpoint()
        if adapter.active() != target:
            raise ValueError("Фокус изменился. Выполнение остановлено.")

    check()
    for action, text in steps:
        tasks.checkpoint(LABELS[action])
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
        check()
    if all(action == "focus" for action, _ in steps):
        return "Окно активно."
    return "Сочетание клавиш передано. Проверьте результат в окне."


def run_steps(steps, perform):
    """Stop at the first unverified result. A completed step is never replayed."""
    lines = []
    for index, step in enumerate(steps, 1):
        label = f"Шаг {index} из {len(steps)}"
        tasks.checkpoint(label)
        try:
            result = perform(step, label, index < len(steps))
            tasks.checkpoint()
            line = f"{index}. {result}"
            lines.append(line)
            tasks.completed(line)
        except tasks.Cancelled:
            raise
        except ValueError as exc:
            lines.append(f"{label} · остановлено. {exc}")
            break
    return "\n".join(lines)

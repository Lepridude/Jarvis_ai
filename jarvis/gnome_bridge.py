"""Small system-Python adapter for Fedora's GIO and AT-SPI bindings.

The Qt runtime is a separate virtualenv. Arguments arrive via stdin. Never
interpret .desktop Exec strings or accept arbitrary paths, keystrokes or actions.
"""

import json
import os
import re
import sys
import time

import gi
from gi.repository import Gio, GLib


def menu():
    for app in Gio.AppInfo.get_all():
        key = app.get_id()
        if (
            key
            and key != "jarvis-ai.desktop"
            and key.endswith(".desktop")
            and app.should_show()
            and app.get_name()
        ):
            yield app


def applications(request):
    if request["op"] == "menu":
        return [
            {
                "id": app.get_id(),
                "name": app.get_name(),
                "base": app.get_string("Name") or "",
                "flatpak": bool(app.get_string("X-Flatpak")),
                "flatpak_id": app.get_string("X-Flatpak") or "",
                "binary": os.path.basename(app.get_executable() or ""),
            }
            for app in menu()
        ]
    for app in menu():
        if app.get_id() == request["id"]:
            # Do not let a child inherit the JSON response pipe.
            stream = os.dup(1)
            try:
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), 1)
                ok = app.launch([], None)
                if os.getenv("DBUS_SESSION_BUS_ADDRESS"):
                    Gio.bus_get_sync(Gio.BusType.SESSION, None).flush_sync(None)
                return ok
            finally:
                os.dup2(stream, 1)
                os.close(stream)
    return False


# AT-SPI is loaded only for a user-requested window action. Never forward the
# accessibility tree, application content or titles to the model.
FRAME_ACTIONS = {
    "zoom_in": "page.zoom-in",
    "zoom_out": "page.zoom-out",
    "minimize": "window.minimize",
    "maximize": "window.toggle-maximized",
    "new_tab": "session.new-draft",
}


def action_id(node, names):
    if "Action" in node.get_interfaces():
        actions = [node.get_action_name(i) for i in range(node.get_n_actions())]
        return next((actions.index(name) for name in names if name in actions), None)
    return None


def top_level(node):
    # Some Fedora GTK 4 builds expose a top-level window as FILLER.
    role = node.get_role()
    return role in (A.Role.FRAME, A.Role.WINDOW, A.Role.DIALOG) or (
        role == A.Role.FILLER and action_id(node, ("window.close",)) is not None
    )


def button(node):
    if (
        node.get_role() in (A.Role.PUSH_BUTTON, A.Role.TOGGLE_BUTTON)
        and node.get_name()
        and node.get_state_set().contains(A.StateType.SENSITIVE)
    ):
        return action_id(node, ("click", "press"))
    return None


def walk(root):
    stack = [root]
    budget = 400
    while stack and budget:
        node = stack.pop()
        budget -= 1
        if not node:
            continue
        try:
            if node.get_role() in (A.Role.PASSWORD_TEXT, A.Role.TERMINAL):
                continue
            yield node
            if node.get_role() not in (A.Role.TEXT, A.Role.ENTRY, A.Role.DOCUMENT_WEB):
                for i in reversed(range(min(60, node.get_child_count()))):
                    stack.append(node.get_child_at_index(i))
        except GLib.Error:
            continue


def eligible(node, action):
    role = node.get_role()
    state = node.get_state_set().contains
    if not state(A.StateType.VISIBLE) or state(A.StateType.DEFUNCT):
        return False
    if action == "press":
        return button(node) is not None
    if action in FRAME_ACTIONS:
        return top_level(node) and action_id(node, (FRAME_ACTIONS[action],)) is not None
    if action in ("next", "previous"):
        return (
            role == A.Role.PAGE_TAB_LIST
            and "Selection" in node.get_interfaces()
            and node.get_child_count() > 1
        )
    if action in ("down", "up", "start", "end"):
        return (
            role == A.Role.SCROLL_BAR
            and state(A.StateType.VERTICAL)
            and "Value" in node.get_interfaces()
        )
    if action not in ("paste", "find", "select_all") or role not in (
        A.Role.TEXT,
        A.Role.ENTRY,
        A.Role.DOCUMENT_TEXT,
    ):
        return False
    features = node.get_interfaces()
    return "Text" in features and (
        action in ("find", "select_all")
        or (
            "EditableText" in features
            and state(A.StateType.EDITABLE)
            and state(A.StateType.SENSITIVE)
            and not state(A.StateType.READ_ONLY)
        )
    )


def targets(request):
    desktop = A.get_desktop(0)
    action = request["action"]
    for i in range(min(80, desktop.get_child_count())):
        try:
            app = desktop.get_child_at_index(i)
            name = app.get_name() or ""
            pid = app.get_process_id()
            if (
                pid <= 0
                or pid == request["skip"]
                or any(
                    s in name.casefold()
                    for s in ("terminal", "konsole", "ptyxis", "kgx", "jarvis")
                )
            ):
                continue
            for j in range(min(24, app.get_child_count())):
                frame = app.get_child_at_index(j)
                if not frame or not top_level(frame):
                    continue
                title = frame.get_name() or name
                for index, node in enumerate(walk(frame)):
                    try:
                        if eligible(node, action):
                            label = node.get_name() or (
                                "Документ"
                                if node.get_state_set().contains(A.StateType.MULTI_LINE)
                                else node.get_role_name()
                            )
                            identity = [
                                pid,
                                app.app.bus_name,
                                frame.path,
                                title,
                                node.path,
                                label,
                                int(node.get_role()),
                                action,
                            ]
                            yield (
                                node,
                                {
                                    "key": identity,
                                    "name": label,
                                    "app": name,
                                    "label": f"{label[:60]}  ·  {name[:48]}  ·  {title[:95]}  ·  №{index + 1}",
                                },
                            )
                    except GLib.Error:
                        continue
        except GLib.Error:
            continue


def verify(check, message):
    # Read-only retries. Never send the action a second time.
    for delay in (0, 0.05, 0.1, 0.2):
        if delay:
            time.sleep(delay)
        if check():
            return {"verified": True, "text": message}
    return "Изменение не подтверждено. Проверьте результат перед повтором."


def selected(node, start, end):
    if node.get_n_selections() != 1:
        return False
    selection = node.get_selection(0)
    return bool(
        selection and selection.start_offset == start and selection.end_offset == end
    )


def perform(node, action, text):
    if not eligible(node, action):
        return "Поле стало недоступно. Повторите команду."
    if action == "press":
        idx = button(node)
        if idx is not None and node.do_action(idx):
            return {
                "verified": False,
                "text": "Запрос на нажатие передан. Проверьте результат в приложении.",
            }
        return "Приложение отклонило нажатие."
    if action == "select_all":
        size = node.get_character_count()
        if not size:
            return "В выбранном поле нет текста."
        ok = (
            node.set_selection(0, 0, size)
            if node.get_n_selections()
            else node.add_selection(0, size)
        )
        if ok:
            return verify(lambda: selected(node, 0, size), "Текст выделен.")
        return "Приложение не разрешило выделение."
    if action == "paste":
        offset = node.get_caret_offset()
        if offset < 0 or offset > node.get_character_count() or node.get_n_selections():
            return "Поставьте курсор в нужное место без выделения и повторите команду."
        before = node.get_character_count()
        if node.insert_text(offset, text, len(text.encode("utf-8"))):
            return verify(
                lambda: (
                    node.get_character_count() == before + len(text)
                    and A.Text.get_text(node, offset, offset + len(text)) == text
                ),
                "Текст вставлен. Отправка и сохранение остаются за вами.",
            )
        return "Не удалось подтвердить вставку. Проверьте поле перед повтором."
    if action == "find":
        if node.get_character_count() > 200000:
            return "Документ слишком большой для локального поиска. Используйте Ctrl+F."
        match = re.search(re.escape(text), A.Text.get_text(node, 0, -1), re.IGNORECASE)
        if not match:
            return "Текст в выбранном поле не найден."
        ok = (
            node.set_selection(0, *match.span())
            if node.get_n_selections()
            else node.add_selection(*match.span())
        )
        if ok:
            return verify(
                lambda: selected(node, *match.span()),
                "Нашёл и выделил первое совпадение.",
            )
        return "Совпадение найдено, но приложение не разрешило выделение."
    if action in FRAME_ACTIONS:
        idx = action_id(node, (FRAME_ACTIONS[action],))
        if idx is not None and node.do_action(idx):
            return {
                "verified": False,
                "text": "Запрос передан окну. Проверьте результат.",
            }
        return "Приложение отклонило действие."
    if action in ("next", "previous"):
        count = node.get_child_count()
        for i in range(count):
            if node.is_child_selected(i):
                index = (i + (1 if action == "next" else -1)) % count
                if node.select_child(index):
                    return verify(
                        lambda index=index: node.is_child_selected(index),
                        "Вкладка переключена.",
                    )
                break
    if action in ("up", "down", "start", "end"):
        low, high, current = (
            node.get_minimum_value(),
            node.get_maximum_value(),
            node.get_current_value(),
        )
        delta = (high - low) / 10
        new = {
            "start": low,
            "end": high,
            "up": max(low, current - delta),
            "down": min(high, current + delta),
        }[action]
        if new == current:
            return {"verified": True, "text": "Уже на границе прокрутки."}
        if node.set_current_value(new):
            return verify(
                lambda: (
                    abs(node.get_current_value() - new)
                    <= max(0.001, abs(new - current) * 0.02)
                ),
                "Прокрутка подтверждена.",
            )
    return "Приложение не поддерживает это действие."


def frames(skip):
    desktop = A.get_desktop(0)
    for i in range(min(100, desktop.get_child_count())):
        try:
            app = desktop.get_child_at_index(i)
            pid = app.get_process_id()
            name = app.get_name()
            if not name or pid <= 0 or pid == skip or "jarvis" in name.casefold():
                continue
            for j in range(min(app.get_child_count(), 48)):
                frame = app.get_child_at_index(j)
                if (
                    not frame
                    or not top_level(frame)
                    or not frame.get_state_set().contains(A.StateType.VISIBLE)
                ):
                    continue
                title = frame.get_name() or name
                action = action_id(frame, ("window.close", "win.close"))
                yield (
                    frame,
                    action,
                    {
                        "key": [pid, app.app.bus_name, frame.path, title],
                        "app": name,
                        "title": title,
                        "canClose": action is not None,
                    },
                )
        except GLib.Error:
            continue


def access(request):
    global A
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi as A

    A.set_timeout(350, 800)
    if request["op"] == "frames":
        return [info for _, _, info in frames(request["skip"])]
    if request["op"] == "close":
        for frame, action, info in frames(request["skip"]):
            if info["key"] == request["key"] and action is not None:
                return frame.do_action(action)
        return False
    if request["op"] == "check":
        return A.get_desktop(0).get_child_count()
    if request["op"] == "targets":
        return [target for _, target in targets(request)]
    for node, target in targets(request):
        if request["key"] == target["key"]:
            return perform(node, request["action"], request["text"])
    return "Выбранное окно или поле изменилось. Повторите запрос."


if __name__ == "__main__":
    req = json.load(sys.stdin)
    print(
        json.dumps(
            applications(req) if req["op"] in ("menu", "launch") else access(req)
        )
    )

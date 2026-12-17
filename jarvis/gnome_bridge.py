"""Small system-Python adapter for Fedora's GIO and AT-SPI bindings.

The Qt runtime is a separate virtualenv. Arguments arrive via stdin. Never
interpret .desktop Exec strings or accept arbitrary paths, keystrokes or actions.
"""

import json
import os
import re
import sys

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
ZOOM = {"zoom_in": "page.zoom-in", "zoom_out": "page.zoom-out"}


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
    if action in ZOOM:
        return (
            role == A.Role.FRAME
            and "Action" in node.get_interfaces()
            and any(
                node.get_action_name(i) == ZOOM[action]
                for i in range(node.get_n_actions())
            )
        )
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
    if action not in ("paste", "find") or role not in (
        A.Role.TEXT,
        A.Role.ENTRY,
        A.Role.DOCUMENT_TEXT,
    ):
        return False
    features = node.get_interfaces()
    return "Text" in features and (
        action == "find"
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
                if not frame or frame.get_role() not in (
                    A.Role.FRAME,
                    A.Role.WINDOW,
                    A.Role.DIALOG,
                ):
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
                            ]
                            yield (
                                node,
                                {
                                    "key": identity,
                                    "label": f"{title[:95]}  ·  {label[:45]}  ·  №{index + 1}",
                                },
                            )
                    except GLib.Error:
                        continue
        except GLib.Error:
            continue


def perform(node, action, text):
    if not eligible(node, action):
        return "Поле стало недоступно. Повторите команду."
    if action == "paste":
        offset = node.get_caret_offset()
        if offset < 0 or offset > node.get_character_count() or node.get_n_selections():
            return "Поставьте курсор в нужное место без выделения и повторите команду."
        before = node.get_character_count()
        if node.insert_text(
            offset, text, len(text.encode("utf-8"))
        ) and node.get_character_count() == before + len(text):
            return "Текст вставлен. Отправка и сохранение остаются за вами."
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
            return "Нашёл и выделил первое совпадение."
        return "Совпадение найдено, но приложение не разрешило выделение."
    if action in ZOOM:
        for i in range(node.get_n_actions()):
            if node.get_action_name(i) == ZOOM[action]:
                return (
                    "Запрос на изменение масштаба передан."
                    if node.do_action(i)
                    else "Приложение отклонило изменение масштаба."
                )
    if action in ("next", "previous"):
        count = node.get_child_count()
        for i in range(count):
            if node.is_child_selected(i):
                index = (i + (1 if action == "next" else -1)) % count
                if node.select_child(index):
                    return "Запрос на переключение вкладки передан."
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
        if node.set_current_value(new):
            return "Запрос на прокрутку передан."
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
                    or frame.get_role() != A.Role.FRAME
                    or not frame.get_state_set().contains(A.StateType.VISIBLE)
                ):
                    continue
                title = frame.get_name() or name
                action = None
                if "Action" in frame.get_interfaces():
                    action = next(
                        (
                            k
                            for k in range(frame.get_n_actions())
                            if frame.get_action_name(k) == "window.close"
                        ),
                        None,
                    )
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

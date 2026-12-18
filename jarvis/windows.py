"""Window identity, activation and fixed shortcuts for the interactive desktop."""

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    handle: int
    pid: int
    title: str


class X11:
    def __init__(self):
        from Xlib import display

        self.d = display.Display()
        self.root = self.d.screen().root
        if not self.d.has_extension("XTEST"):
            raise ValueError("Для ввода требуется X11 с XTEST.")

    def prop(self, obj, name):
        item = obj.get_full_property(self.d.intern_atom(name), 0)
        return item.value if item is not None else []

    def window(self, handle):
        w = self.d.create_resource_object("window", int(handle))
        pid = self.prop(w, "_NET_WM_PID")
        name = self.prop(w, "_NET_WM_NAME")
        title = bytes(name).decode(errors="replace") if len(name) else w.get_wm_name()
        if len(pid) and title:
            return Window(int(handle), int(pid[0]), str(title))

    def windows(self):
        return [
            w for h in self.prop(self.root, "_NET_CLIENT_LIST") if (w := self.window(h))
        ]

    def active(self):
        handle = self.prop(self.root, "_NET_ACTIVE_WINDOW")
        if len(handle) and handle[0]:
            return self.window(handle[0])

    def activate(self, target):
        from Xlib import X, protocol

        event = protocol.event.ClientMessage(
            window=target.handle,
            client_type=self.d.intern_atom("_NET_ACTIVE_WINDOW"),
            data=(32, [2, 0, 0, 0, 0]),
        )
        self.root.send_event(
            event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
        )
        self.d.flush()

    def shortcut(self, action):
        from Xlib import XK, X
        from Xlib.ext import xtest

        keys = {
            "find": "Control_L f",
            "paste": "Control_L v",
            "next": "Control_L Tab",
            "previous": "Control_L Shift_L Tab",
            "zoom_in": "Control_L equal",
            "zoom_out": "Control_L minus",
            "down": "Next",
            "up": "Prior",
            "start": "Control_L Home",
            "end": "Control_L End",
        }
        codes = [
            self.d.keysym_to_keycode(XK.string_to_keysym(k))
            for k in keys[action].split()
        ]
        if not all(codes):
            raise ValueError("В раскладке нет нужной клавиши.")
        for code in codes:
            xtest.fake_input(self.d, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(self.d, X.KeyRelease, code)
        self.d.sync()


class Win32:
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as wt

        self.c = c
        self.api = c.windll.user32
        self.callback = c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        self.api.GetForegroundWindow.restype = wt.HWND
        self.api.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, c.c_int]
        self.api.GetWindowThreadProcessId.argtypes = [wt.HWND, c.POINTER(wt.DWORD)]
        self.api.IsWindowVisible.argtypes = [wt.HWND]
        self.api.SetForegroundWindow.argtypes = [wt.HWND]
        self.api.ShowWindow.argtypes = [wt.HWND, c.c_int]
        self.api.IsIconic.argtypes = [wt.HWND]

    def window(self, h):
        title = self.c.create_unicode_buffer(512)
        pid = self.c.c_ulong()
        if h and self.api.IsWindowVisible(h) and self.api.GetWindowTextW(h, title, 512):
            self.api.GetWindowThreadProcessId(h, self.c.byref(pid))
            return Window(h, pid.value, title.value)

    def windows(self):
        items = []

        def add(h, _):
            if w := self.window(h):
                items.append(w)
            return True

        self.api.EnumWindows(self.callback(add), 0)
        return items

    def active(self):
        return self.window(self.api.GetForegroundWindow())

    def activate(self, target):
        if self.api.IsIconic(target.handle):
            self.api.ShowWindow(target.handle, 9)
        self.api.SetForegroundWindow(target.handle)

    def shortcut(self, action):
        codes = {
            "find": [17, 70],
            "paste": [17, 86],
            "next": [17, 9],
            "previous": [17, 16, 9],
            "zoom_in": [17, 187],
            "zoom_out": [17, 189],
            "down": [34],
            "up": [33],
            "start": [17, 36],
            "end": [17, 35],
        }[action]
        for code in codes:
            self.api.keybd_event(code, 0, 0, 0)
        for code in reversed(codes):
            self.api.keybd_event(code, 0, 2, 0)


class Mac:
    def __init__(self):
        import Quartz
        from AppKit import NSRunningApplication, NSWorkspace

        self.q = Quartz
        self.apps = NSRunningApplication
        self.workspace = NSWorkspace.sharedWorkspace()

    def windows(self):
        # Only the foremost visible window per app can be activated by NSRunningApplication.
        q = self.q
        rows = q.CGWindowListCopyWindowInfo(
            q.kCGWindowListOptionOnScreenOnly | q.kCGWindowListExcludeDesktopElements, 0
        )
        result = {}
        for row in rows:
            pid = int(row["kCGWindowOwnerPID"])
            if int(row["kCGWindowLayer"]) == 0 and pid not in result:
                result[pid] = Window(
                    int(row["kCGWindowNumber"]),
                    pid,
                    str(row.get("kCGWindowName") or row["kCGWindowOwnerName"]),
                )
        return list(result.values())

    def active(self):
        pid = self.workspace.frontmostApplication().processIdentifier()
        return next((w for w in self.windows() if w.pid == pid), None)

    def activate(self, target):
        from HIServices import AXIsProcessTrusted

        if not AXIsProcessTrusted():
            raise ValueError(
                "Разрешите управление в настройках macOS → Конфиденциальность → Универсальный доступ."
            )
        self.apps.runningApplicationWithProcessIdentifier_(
            target.pid
        ).activateWithOptions_(2)

    def shortcut(self, action):
        q = self.q
        cmd, ctrl, shift = (
            q.kCGEventFlagMaskCommand,
            q.kCGEventFlagMaskControl,
            q.kCGEventFlagMaskShift,
        )
        key, flags = {
            "paste": (9, cmd),
            "find": (3, cmd),
            "next": (48, ctrl),
            "previous": (48, ctrl | shift),
            "zoom_in": (24, cmd),
            "zoom_out": (27, cmd),
            "down": (121, 0),
            "up": (116, 0),
            "start": (115, 0),
            "end": (119, 0),
        }[action]
        for pressed in (True, False):
            event = q.CGEventCreateKeyboardEvent(None, key, pressed)
            q.CGEventSetFlags(event, flags)
            q.CGEventPost(q.kCGHIDEventTap, event)


def adapter():
    if sys.platform == "win32":
        return Win32()
    if sys.platform == "darwin":
        return Mac()
    from .linux import wayland

    if wayland():
        raise ValueError(
            "Wayland ограничивает управление окнами. Используйте сеанс X11."
        )
    return X11()


def xclients(close_key=None):
    """Enumerate X11/XWayland clients or request a single normal window close."""
    import os

    from Xlib import X, display, error, protocol

    d = display.Display()
    try:
        root = d.screen().root

        def prop(w, name):
            item = w.get_full_property(d.intern_atom(name), X.AnyPropertyType)
            return item.value if item is not None else []

        delete = d.intern_atom("WM_DELETE_WINDOW")
        clients = root.get_full_property(
            d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType
        )
        if clients is None:
            raise ValueError("Нет списка окон X11.")
        items = []
        for handle in clients.value:
            try:
                w = d.create_resource_object("window", int(handle))
                pid = prop(w, "_NET_WM_PID")
                classes = w.get_wm_class()
                if not len(pid) or pid[0] in (0, os.getpid()) or not classes:
                    continue
                app = classes[-1] or classes[0]
                if not app or "jarvis" in app.casefold():
                    continue
                name = prop(w, "_NET_WM_NAME")
                title = (
                    bytes(name).decode(errors="replace")
                    if len(name)
                    else w.get_wm_name()
                )
                if not title:
                    continue
                key = [int(pid[0]), "x11", int(handle), str(title), app]
                can_close = delete in prop(w, "WM_PROTOCOLS")
                if close_key == key and can_close:
                    event = protocol.event.ClientMessage(
                        window=w.id,
                        client_type=d.intern_atom("WM_PROTOCOLS"),
                        data=(32, [delete, X.CurrentTime, 0, 0, 0]),
                    )
                    w.send_event(event)
                    d.sync()
                    return True
                desktop_id = (
                    bytes(prop(w, "_GTK_APPLICATION_ID"))
                    .decode(errors="replace")
                    .rstrip("\x00")
                )
                items.append(
                    {
                        "app": app,
                        "title": str(title),
                        "key": key,
                        "canClose": can_close,
                        "desktop_id": desktop_id,
                    }
                )
            except error.BadWindow:
                continue
        return False if close_key is not None else items
    finally:
        d.close()

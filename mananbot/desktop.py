"""Local Windows desktop tools. Only the trusted host may arm this capability."""

from __future__ import annotations

import ctypes as ct
import json
import os
from contextlib import contextmanager
from ctypes import wintypes as wt
from threading import Event, Lock, Thread
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image

SCHEMA = """Desktop (authorized Windows session only). Actions and arguments:
monitors {}, windows {}, focus {hwnd}, controls {} (foreground UI labels and rectangles),
screenshot {} or {x,y,width,height}, move {x,y}, click {x,y,button?:left|middle|right,count?:1|2},
drag {x,y,to_x,to_y}, scroll {steps} (+up, -down at pointer),
type {text} (plain single-line text), hotkey {keys:["ctrl","s"]} or {keys:["enter"]},
clipboard_read {}, clipboard_write {text}. Coordinates are physical screen pixels, possibly
negative. Full screenshot origin is the minimum monitor left and top. Check focus first."""

LEASE_SECONDS = 300


def _watch(stop, ready, failures):
    """Own a thread-local hotkey and a nonactivating indicator, even during slow inference."""
    try:
        import win32con as c
        import win32gui as g

        user = ct.WinDLL("user32", use_last_error=True)
        if not user.RegisterHotKey(None, 1, c.MOD_CONTROL | c.MOD_ALT, c.VK_F8):
            raise ct.WinError(ct.get_last_error())
        try:
            flag = g.CreateWindowEx(
                c.WS_EX_TOPMOST
                | c.WS_EX_TOOLWINDOW
                | c.WS_EX_NOACTIVATE
                | c.WS_EX_TRANSPARENT
                | c.WS_EX_LAYERED,
                "STATIC",
                "MANANBOT   |   Desktop enabled   |   Ctrl+Alt+F8 to stop",
                c.WS_POPUP | c.WS_BORDER | c.SS_CENTER | c.SS_CENTERIMAGE,
                8,
                8,
                450,
                36,
                0,
                0,
                0,
                None,
            )
            try:
                g.SetLayeredWindowAttributes(flag, 0, 245, c.LWA_ALPHA)
                g.ShowWindow(flag, c.SW_SHOWNOACTIVATE)
                g.UpdateWindow(flag)
                if not g.IsWindowVisible(flag):
                    raise RuntimeError("Desktop indicator unavailable")
                msg = wt.MSG()
                expires = monotonic() + LEASE_SECONDS
                ready.set()
                while not stop.wait(0.025) and monotonic() < expires:
                    while user.PeekMessageW(ct.byref(msg), None, 0, 0, 1):
                        if msg.message in (c.WM_HOTKEY, c.WM_QUIT):
                            return
                        user.TranslateMessage(ct.byref(msg))
                        user.DispatchMessageW(ct.byref(msg))
                    if not g.IsWindowVisible(flag):
                        break
            finally:
                stop.set()
                g.DestroyWindow(flag)
        finally:
            user.UnregisterHotKey(None, 1)
    except Exception as exc:  # noqa: BLE001 - forward thread startup errors to arm()
        failures.append(exc)
    finally:
        stop.set()
        ready.set()


# Use SendInput's native union size on both x64 and x86.
class _Keyboard(ct.Structure):
    _fields_ = [
        ("vk", wt.WORD),
        ("scan", wt.WORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", ct.c_size_t),
    ]


class _Mouse(ct.Structure):
    _fields_ = [
        ("x", wt.LONG),
        ("y", wt.LONG),
        ("data", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", ct.c_size_t),
    ]


class _Payload(ct.Union):
    _fields_ = [("keyboard", _Keyboard), ("mouse", _Mouse)]


class _Input(ct.Structure):
    _fields_ = [("kind", wt.DWORD), ("payload", _Payload)]


def _send(event):
    if ct.windll.user32.SendInput(1, ct.byref(event), ct.sizeof(event)) != 1:
        raise OSError("Windows blocked input")


def _mouse(flags, data=0):
    _send(_Input(0, _Payload(mouse=_Mouse(0, 0, data, flags))))


def _key(vk, up=False, scan=0):
    extended = 0x21 <= vk <= 0x2E or vk == 0x5B
    flags = (4 if scan else int(extended)) | (2 if up else 0)
    _send(_Input(1, _Payload(keyboard=_Keyboard(vk, scan, flags))))


_MODIFIERS = {"ctrl": 17, "alt": 18, "shift": 16, "win": 91}
_KEYS = {
    "enter": 13,
    "tab": 9,
    "backspace": 8,
    "esc": 27,
    "space": 32,
    "delete": 46,
    "home": 36,
    "end": 35,
    "pageup": 33,
    "pagedown": 34,
    "left": 37,
    "up": 38,
    "right": 39,
    "down": 40,
    "insert": 45,
}
_KEYS.update({f"f{i}": 111 + i for i in range(1, 13)})
_KEYS.update({c.lower(): ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})


def _chord(keys):
    if not isinstance(keys, list) or not 1 <= len(keys) <= 5:
        raise ValueError("Expected one key and optional modifiers")
    mods, last = keys[:-1], keys[-1]
    if (
        len(set(mods)) != len(mods)
        or any(k not in _MODIFIERS for k in mods)
        or last not in _KEYS
        or (last == "f8" and {"ctrl", "alt"} <= set(mods))
    ):
        raise ValueError("Unsupported or reserved key combination")
    return [_MODIFIERS[k] for k in mods] + [_KEYS[last]]


@contextmanager
def _physical_pixels():
    from ctypes import windll

    set_dpi = windll.user32.SetThreadDpiAwarenessContext
    set_dpi.restype = ct.c_void_p
    previous = set_dpi(ct.c_void_p(-4))  # per-monitor aware v2
    if not previous:
        raise OSError("Could not obtain physical screen coordinates")
    try:
        yield
    finally:
        set_dpi(ct.c_void_p(previous))


def _monitors():
    import win32api

    return [tuple(r) for _, _, r in win32api.EnumDisplayMonitors()]


def _foreign(hwnd):
    import win32process

    return bool(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] != os.getpid()


def _target(hwnd):
    import win32gui as g

    if not _foreign(hwnd) or not g.IsWindowVisible(hwnd):
        raise PermissionError("No accessible target or targeting mananbot itself")
    return hwnd


def _point(x, y, monitors):
    if (
        type(x) is not int
        or type(y) is not int
        or not any(l <= x < r and t <= y < b for l, t, r, b in monitors)
    ):
        raise ValueError("Point outside physical monitors")
    return x, y


def _capture(a, monitors):
    from PIL import ImageGrab

    bbox = None
    if a:
        x, y = _point(a["x"], a["y"], monitors)
        w, h = a["width"], a["height"]
        if type(w) is not int or type(h) is not int or min(w, h) < 1:
            raise ValueError("Invalid capture size")
        _point(x + w - 1, y + h - 1, monitors)
        bbox = (x, y, x + w, y + h)
    return ImageGrab.grab(bbox=bbox, all_screens=True)


def _controls(hwnd, check):
    import pythoncom

    pythoncom.CoInitialize()
    try:
        from pywinauto import Desktop as UI

        queue = [(UI(backend="uia").window(handle=hwnd).wrapper_object(), 0)]
        result = []
        while queue and len(result) < 100:
            check()
            obj, depth = queue.pop(0)
            info = obj.element_info
            if not info.visible or info.element.CurrentIsPassword:
                continue
            r = info.rectangle
            result.append(
                {
                    "label": info.name[:160],
                    "kind": info.control_type,
                    "rect": [r.left, r.top, r.right, r.bottom],
                }
            )
            if depth < 8 and len(queue) < 100:
                queue.extend((child, depth + 1) for child in obj.children()[: 100 - len(queue)])
        return json.dumps(result)
    finally:
        pythoncom.CoUninitialize()


class Desktop:
    def __init__(self):
        self._stop = Event()
        self._stop.set()
        self._watcher = None
        self._expires = 0
        self._lock = Lock()

    @property
    def armed(self):
        if monotonic() >= self._expires:
            self._stop.set()
        return not self._stop.is_set()

    def arm(self):
        with self._lock:
            self.disarm()
            ready, failures = Event(), []
            stop = self._stop = Event()
            self._expires = monotonic() + LEASE_SECONDS
            self._watcher = Thread(target=_watch, args=(stop, ready, failures), daemon=True)
            self._watcher.start()
            if not ready.wait(3) or stop.is_set():
                self.disarm()
                raise RuntimeError("Cannot enable desktop control safely") from (
                    failures[0] if failures else None
                )

    def disarm(self):
        self._stop.set()
        if self._watcher:
            self._watcher.join(1)

    def _check(self):
        if not self.armed:
            raise PermissionError("Desktop control is disabled or expired")

    def run(self, action: str, args: dict) -> str | Image:
        with self._lock:
            self._check()
            with _physical_pixels():
                result = self._run(action, args)
            self._check()
            return result

    def _run(self, action, a):
        import win32api
        import win32gui as g

        if action == "monitors":
            return json.dumps(_monitors())
        if action == "screenshot":
            return _capture(a, _monitors())
        if action == "windows":
            windows = []

            def collect(hwnd, _):
                title = g.GetWindowText(hwnd)
                if g.IsWindowVisible(hwnd) and title and _foreign(hwnd):
                    windows.append(
                        {
                            "hwnd": hwnd,
                            "title": title[:200],
                            "rect": g.GetWindowRect(hwnd),
                            "focused": hwnd == g.GetForegroundWindow(),
                        }
                    )
                return True

            g.EnumWindows(collect, None)
            return json.dumps(windows[:100])
        if action == "focus":
            hwnd = _target(a["hwnd"])
            if g.IsIconic(hwnd):
                g.ShowWindow(hwnd, 9)
            g.SetForegroundWindow(hwnd)
            if g.GetForegroundWindow() != hwnd:
                raise OSError("Focus was refused")
        elif action == "controls":
            return _controls(_target(g.GetForegroundWindow()), self._check)
        elif action in ("clipboard_write", "clipboard_read"):
            import win32clipboard as cb

            if action == "clipboard_read":
                cb.OpenClipboard()
                try:
                    return cb.GetClipboardData(13)[:8192]
                finally:
                    cb.CloseClipboard()
            text = a["text"]
            if not isinstance(text, str) or "\0" in text or len(text) > 8192:
                raise ValueError("Invalid clipboard text")
            # EmptyClipboard needs a valid owner HWND for the following SetClipboardData.
            owner = g.CreateWindowEx(0, "STATIC", "", 0, 0, 0, 0, 0, 0, 0, 0, None)
            try:
                cb.OpenClipboard(owner)
                try:
                    self._check()
                    cb.EmptyClipboard()
                    cb.SetClipboardText(text, 13)
                finally:
                    cb.CloseClipboard()
            finally:
                g.DestroyWindow(owner)
        elif action in ("type", "hotkey"):
            hwnd = _target(g.GetForegroundWindow())

            def focused():
                self._check()
                if g.GetForegroundWindow() != hwnd:
                    raise PermissionError("Focus changed")

            if action == "hotkey":
                pressed = []
                try:
                    for vk in _chord(a["keys"]):
                        focused()
                        _key(vk)
                        pressed.append(vk)
                finally:
                    for vk in reversed(pressed):
                        _key(vk, up=True)
            else:
                text = a["text"]
                if len(text) > 4096 or not text.isprintable():
                    raise ValueError("Use up to 4096 printable characters")
                raw = text.encode("utf-16-le")
                for i in range(0, len(raw), 2):
                    focused()
                    scan = int.from_bytes(raw[i : i + 2], "little")
                    _key(0, scan=scan)
                    _key(0, up=True, scan=scan)
        elif action == "scroll":
            _target(g.WindowFromPoint(win32api.GetCursorPos()))
            steps = a["steps"]
            if type(steps) is not int or not 1 <= abs(steps) <= 20:
                raise ValueError("Invalid scroll steps")
            _mouse(0x0800, steps * 120)
        elif action in ("move", "click", "drag"):
            monitors = _monitors()
            x, y = _point(a["x"], a["y"], monitors)

            def move(px, py):
                self._check()
                _target(g.WindowFromPoint(_point(px, py, monitors)))
                win32api.SetCursorPos((px, py))

            if action == "click":
                down = {"left": 2, "right": 8, "middle": 32}[a.get("button", "left")]
                count = a.get("count", 1)
                if type(count) is not int or count not in (1, 2):
                    raise ValueError("Invalid click count")
            elif action == "drag":
                tx, ty = _point(a["to_x"], a["to_y"], monitors)
            move(x, y)
            if action == "drag":
                self._check()
                if win32api.GetCursorPos() != (x, y):
                    raise PermissionError("Pointer moved")
                _mouse(2)
                try:
                    for n in range(1, 21):
                        move(x + (tx - x) * n // 20, y + (ty - y) * n // 20)
                        self._stop.wait(0.015)
                finally:
                    _mouse(4)
            if action == "click":
                for _ in range(count):
                    self._check()
                    if win32api.GetCursorPos() != (x, y):
                        raise PermissionError("Pointer moved")
                    _target(g.WindowFromPoint((x, y)))
                    _mouse(down)
                    _mouse(down * 2)
        else:
            raise ValueError("Unknown desktop action")
        return "ok"

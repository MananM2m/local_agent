"""All windows, input and capture calls here are fakes."""

import ctypes as ct
from contextlib import nullcontext
from threading import Event
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageGrab

from mananbot import desktop as d


@pytest.fixture
def enabled(monkeypatch):
    def guard(stop, ready, errors):
        ready.set()
        stop.wait(10)

    monkeypatch.setattr(d, "_watch", guard)
    monkeypatch.setattr(d, "_physical_pixels", nullcontext)
    host = d.Desktop()
    host.arm()
    try:
        yield host
    finally:
        host.disarm()


def test_locked_by_default(monkeypatch):
    host = d.Desktop()
    assert not host.armed
    with pytest.raises(PermissionError):
        host.run("screenshot", {})

    def unavailable(stop, ready, errors):
        errors.append(OSError("already in use"))
        stop.set()
        ready.set()

    monkeypatch.setattr(d, "_watch", unavailable)
    with pytest.raises(RuntimeError):
        host.arm()
    assert not host.armed


def test_expiry(monkeypatch, enabled):
    monkeypatch.setattr(d, "monotonic", lambda: enabled._expires)
    assert not enabled.armed
    with pytest.raises(PermissionError):
        enabled.run("type", {"text": "blocked"})


def test_mid_action_cancel(monkeypatch, enabled):
    def capture(action, args):
        enabled._stop.set()
        return "private"

    monkeypatch.setattr(enabled, "_run", capture)
    with pytest.raises(PermissionError):
        enabled.run("clipboard_read", {})


def test_capture(monkeypatch):
    grab = MagicMock(return_value=Image.new("RGB", (3, 2)))
    monkeypatch.setattr(ImageGrab, "grab", grab)
    areas = [(-100, 0, 0, 100), (0, 0, 100, 100)]
    crop = {"x": -3, "y": 2, "width": 3, "height": 2}
    assert d._capture(crop, areas).size == (3, 2)
    grab.assert_called_once_with(all_screens=True, bbox=(-3, 2, 0, 4))
    with pytest.raises(ValueError):
        d._capture({**crop, "width": 104}, areas)


@pytest.mark.parametrize(
    "keys", [[], ["ctrl", "ctrl", "o"], ["ctrl", "alt", "f8"], ["win"], "abc"]
)
def test_reject_chords(keys):
    with pytest.raises(ValueError):
        d._chord(keys)


@pytest.fixture
def fake_os(monkeypatch):
    api = pytest.importorskip("win32api")
    g = pytest.importorskip("win32gui")
    monkeypatch.setattr(g, "GetForegroundWindow", lambda: 123)
    monkeypatch.setattr(g, "WindowFromPoint", lambda _: 123)
    monkeypatch.setattr(g, "IsWindowVisible", lambda _: True)
    monkeypatch.setattr(api, "SetCursorPos", MagicMock())
    monkeypatch.setattr(api, "GetCursorPos", lambda: (0, 0))
    monkeypatch.setattr(d, "_monitors", lambda: [(0, 0, 100, 100)])
    monkeypatch.setattr(d, "_foreign", lambda hwnd: True)
    events = []
    monkeypatch.setattr(d, "_send", events.append)
    return events


def test_windows_input(fake_os, enabled):
    assert ct.sizeof(d._Input) == (40 if ct.sizeof(ct.c_void_p) == 8 else 28)
    enabled.run("hotkey", {"keys": ["ctrl", "s"]})
    assert [(e.payload.keyboard.vk, e.payload.keyboard.flags) for e in fake_os] == [
        (17, 0),
        (83, 0),
        (83, 2),
        (17, 2),
    ]
    fake_os.clear()
    enabled.run("type", {"text": "\U0001f4bf"})
    assert [e.payload.keyboard.scan for e in fake_os] == [0xD83D, 0xD83D, 0xDCBF, 0xDCBF]
    with pytest.raises(ValueError):
        enabled.run("type", {"text": "go\n"})


def test_self_target_rejected(monkeypatch, fake_os, enabled):
    monkeypatch.setattr(d, "_foreign", lambda hwnd: False)
    with pytest.raises(PermissionError):
        enabled.run("click", {"x": 0, "y": 0})
    with pytest.raises(PermissionError):
        enabled.run("type", {"text": "hello"})
    assert not fake_os


def test_drag_releases_on_cancel(monkeypatch, fake_os, enabled):
    def cancel(event):
        fake_os.append(event)
        enabled._stop.set()

    monkeypatch.setattr(d, "_send", cancel)
    with pytest.raises(PermissionError):
        enabled.run("drag", {"x": 0, "y": 0, "to_x": 25, "to_y": 10})
    assert [e.payload.mouse.flags for e in fake_os] == [2, 4]


def test_watch_emergency(monkeypatch):
    g = pytest.importorskip("win32gui")
    import win32con as c

    user = MagicMock()
    monkeypatch.setattr(ct, "WinDLL", lambda *a, **kw: user)
    for name in (
        "CreateWindowEx",
        "SetLayeredWindowAttributes",
        "ShowWindow",
        "UpdateWindow",
        "DestroyWindow",
        "IsWindowVisible",
    ):
        monkeypatch.setattr(g, name, MagicMock(return_value=123))

    def send_hotkey(message, *_):
        message._obj.message = c.WM_HOTKEY
        return True

    user.PeekMessageW.side_effect = send_hotkey
    stop, ready, errors = Event(), Event(), []
    d._watch(stop, ready, errors)
    assert not errors
    assert ready.is_set() and stop.is_set()
    g.DestroyWindow.assert_called_once_with(123)
    user.UnregisterHotKey.assert_called_once_with(None, 1)


def test_clipboard(monkeypatch, enabled):
    cb = pytest.importorskip("win32clipboard")
    g = pytest.importorskip("win32gui")
    monkeypatch.setattr(g, "CreateWindowEx", MagicMock(return_value=123))
    monkeypatch.setattr(g, "DestroyWindow", MagicMock())
    for name in (
        "OpenClipboard",
        "CloseClipboard",
        "GetClipboardData",
        "EmptyClipboard",
        "SetClipboardText",
    ):
        monkeypatch.setattr(cb, name, MagicMock(return_value="test"))
    enabled.run("clipboard_write", {"text": "test"})
    cb.OpenClipboard.assert_called_once_with(123)
    cb.SetClipboardText.assert_called_once_with("test", 13)
    g.DestroyWindow.assert_called_once_with(123)
    assert enabled.run("clipboard_read", {}) == "test"
    assert cb.CloseClipboard.call_count == 2


def test_interrupt_chord(monkeypatch, fake_os, enabled):
    def cancel(event):
        fake_os.append(event)
        enabled._stop.set()

    monkeypatch.setattr(d, "_send", cancel)
    with pytest.raises(PermissionError):
        enabled.run("hotkey", {"keys": ["ctrl", "a"]})
    assert [(e.payload.keyboard.vk, e.payload.keyboard.flags) for e in fake_os] == [
        (17, 0),
        (17, 2),
    ]


def test_focus_change(monkeypatch, fake_os, enabled):
    import win32gui as g

    monkeypatch.setattr(g, "GetForegroundWindow", MagicMock(side_effect=[123, 123, 111]))
    with pytest.raises(PermissionError):
        enabled.run("type", {"text": "hello"})
    assert [e.payload.keyboard.scan for e in fake_os] == [ord("h"), ord("h")]

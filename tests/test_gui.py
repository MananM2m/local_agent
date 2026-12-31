"""Hidden native windows. No desktop control is armed."""

from pathlib import Path
import tkinter as tk
from unittest.mock import patch
import pytest
from mananbot import gui
from mananbot.agent import Task


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.workspace, "HOME", tmp_path / "private")
    win = tk.Tk()
    win.withdraw()
    view = gui.Panel(win, tmp_path)
    try:
        yield view
    finally:
        view.close()


def test_settings(panel, tmp_path):
    panel.auto.set(True)
    panel.memory.set(True)
    panel.remember()
    another = tmp_path / "other"
    another.mkdir()
    panel.switch(another)
    assert not panel.auto.get() and not panel.memory.get()
    assert panel.manager.roots == {another}
    panel.switch(tmp_path)
    assert panel.memory.get()
    panel.profile.set("quiet")
    panel.set_profile()
    assert panel.manager.engine.profile == "quiet"


def test_library(panel):
    with patch.object(gui.messagebox, "showerror", side_effect=AssertionError):
        panel.models()
        w = panel.model_window
        w.win.withdraw()
        panel.win.update()
        assert "architect" in w.tree.get_children()
        w.hide()


def test_events(panel, tmp_path):
    t = Task(tmp_path, "demo")
    panel.manager.tasks[t.id] = t
    t.log("└ 1/2 coder • a")
    t.log("coder • inference")
    panel.refresh_tasks()
    assert "subtask 1/2" in panel.activity["text"]
    panel.pause()
    assert t.pause.is_set()
    panel.stop()
    assert t.cancel.is_set()
    t.status = "cancelled"
    panel.refresh_tasks()
    assert panel.stop_button["state"] == "disabled"

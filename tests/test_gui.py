"""Hidden native windows. No desktop control is armed."""

import threading
import tkinter as tk
from unittest.mock import patch, Mock
import pytest
from mananbot import gui
from mananbot.agent import Task


@pytest.fixture(scope="module")
def application():
    # Tk uses one interpreter for all windows in the running app.
    window = tk.Tk()
    window.withdraw()
    yield window
    window.destroy()


@pytest.fixture
def panel(tmp_path, monkeypatch, application):
    monkeypatch.setattr(gui.workspace, "HOME", tmp_path / "private")
    win = tk.Toplevel(application)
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
    t.status = "running"
    t.attempt = 2
    t.phase = "Reviewing"
    t.supervisor = "architect"
    t.jobs = [
        dict(role="coder", goal="a", status="done"),
        dict(role="worker", goal="b", status="running"),
    ]
    t.log("Reviewing draft")
    t.result = "Not ready yet"

    panel.refresh_tasks()
    assert "Reviewing" in panel.activity["text"] and "pass 2" in panel.activity["text"]
    assert "1/2 jobs complete" in panel.activity["text"]
    assert panel.stages[2]["bg"] == gui.MINT
    assert "Not ready" not in panel.log.get("1.0", "end")
    panel.details.set(True)
    panel.refresh_tasks()
    assert "Reviewing draft" in panel.log.get("1.0", "end")
    assert "Advanced supervisor" in panel.log.get("1.0", "end")
    panel.pause()
    assert t.pause.is_set()
    panel.stop()
    assert t.cancel.is_set()
    t.status = "cancelled"
    panel.refresh_tasks()
    assert panel.stop_button["state"] == "disabled"


def test_clarification_is_prompted_and_returned(panel, tmp_path):
    task = Task(tmp_path, "create a calculator", status="waiting_input")
    task.question = "Which language should it use?"
    with (
        patch.object(gui.simpledialog, "askstring", return_value="Python") as ask,
        patch.object(panel.actions, "put", side_effect=lambda action: action()),
    ):
        assert panel.ask_user(task, task.question) == "Python"
    ask.assert_called_once()
    assert "Which language should it use?" in ask.call_args.args[1]


def test_attachment_selection(panel, tmp_path):
    (tmp_path / "code").mkdir()
    first = tmp_path / "code" / "hello world.py"
    second = tmp_path / "drawing.png"
    first.write_text("ok")
    second.write_bytes(b"image")
    with patch.object(
        gui.filedialog,
        "askopenfilenames",
        return_value=(str(first), str(second), str(first)),
    ):
        panel.attach()
    assert panel.attachments == ["code/hello world.py", "drawing.png"]
    assert panel.files.current() == 1
    panel.files.current(0)
    panel.remove_file()
    assert panel.attachments == ["drawing.png"]
    assert not hasattr(panel, "mode")
    panel.auto.set(True)
    panel.restricted.set(True)
    panel.prompt.insert("1.0", "Describe this image")
    with patch.object(
        panel.manager, "submit", return_value=Task(tmp_path, "demo")
    ) as send:
        panel.run()
        send.assert_called_once_with(
            tmp_path,
            "Describe this image",
            save_chat=True,
            thinking=0,
            token_budget=80000,
            restricted=True,
            auto=True,
            attachments=["drawing.png"],
        )
    assert panel.attachments == []
    assert panel.prompt.get("1.0", "end-1c") == ""


def test_attachment_errors_and_reset(panel, tmp_path):
    (tmp_path / "a").write_text("ok")
    (tmp_path / ".env").write_text("secret")
    outside = tmp_path.parent / "not-in-project.txt"
    outside.write_text("external")
    for paths in ((str(tmp_path / "a"), str(outside)), (str(tmp_path / ".env"),)):
        with (
            patch.object(gui.filedialog, "askopenfilenames", return_value=paths),
            patch.object(gui.messagebox, "showerror") as error,
        ):
            panel.attach()
            error.assert_called_once()
            assert not panel.attachments
    with patch.object(
        gui.filedialog, "askopenfilenames", return_value=(str(tmp_path / "a"),)
    ):
        panel.attach()
    another = tmp_path / "other"
    another.mkdir()
    with patch.object(gui.messagebox, "askyesno", return_value=True):
        panel.switch(another)
    assert not panel.attachments


def test_draft_kept_if_submit_fails(panel):
    panel.prompt.insert("1.0", "Describe")
    panel.attachments = ["demo.py"]
    with (
        patch.object(panel.manager, "submit", side_effect=ValueError("missing")),
        patch.object(gui.messagebox, "showerror") as error,
    ):
        panel.run()
        error.assert_called_once()
    assert panel.attachments == ["demo.py"]
    assert panel.prompt.get("1.0", "end-1c") == "Describe"


def test_reviewed_image(panel, tmp_path):
    t = Task(tmp_path, "demo")
    t.attachments = ("reference.png",)
    t.artifacts = ["output.png"]
    t.log("internal")
    t.result = "Review complete"
    t.status = "done"
    panel.manager.tasks[t.id] = t
    panel.refresh_tasks()
    assert panel.preview_button.winfo_manager() == "pack"
    text = panel.log.get("1.0", "end")
    assert "reference.png" in text and "output.png" in text
    assert "Review complete" in text and "internal" not in text
    assert panel.log.get("speaker.first", "speaker.last") == "MANANBOT"
    t.artifacts = ["../untrusted.png"]
    with patch.object(gui.messagebox, "showerror") as error:
        panel.preview()
        error.assert_called_once()


def change_tab(panel, index):
    panel.tabs.select(index)
    panel.win.update()


def test_maintenance_is_separate_and_restores_drafts(panel, tmp_path):
    panel.auto.set(True)
    panel.memory.set(True)
    panel.remember()
    panel.prompt.insert("1.0", "work in progress\n")
    panel.attachments = ["src/example.py"]
    panel.serving.set(True)
    api = panel.api = Mock()
    change_tab(panel, 1)
    assert panel.maintenance and panel.project == gui.ROOT
    assert panel.manager.roots == {tmp_path}
    assert not panel.attachments and not panel.prompt.get("1.0", "end-1c")
    assert "Review required" in panel.title["text"]
    assert not panel.auto.get() and not panel.memory.get()
    assert panel.restricted.get()
    assert all(w["state"] == "disabled" for w in panel.project_controls)
    api.shutdown.assert_called_once()
    api.server_close.assert_called_once()
    assert not panel.serving.get() and panel.api is None
    panel.serving.set(True)
    with patch("mananbot.api.start") as start:
        panel.server()
        start.assert_not_called()
    panel.switch(tmp_path)
    assert panel.project == gui.ROOT
    panel.prompt.insert("1.0", "debug the app")
    panel.attachments = ["mananbot/gui.py"]
    change_tab(panel, 0)
    assert not panel.maintenance and panel.project == tmp_path
    assert panel.prompt.get("1.0", "end-1c") == "work in progress\n"
    assert panel.attachments == ["src/example.py"]
    assert panel.auto.get() and panel.memory.get() and not panel.restricted.get()
    assert not panel.serving.get()
    change_tab(panel, 1)
    t = Task(gui.ROOT, "debug the app")
    t.maintenance = True
    with patch.object(panel.manager, "submit", return_value=t) as submit:
        panel.run()
        submit.assert_called_once_with(
            gui.ROOT,
            "debug the app",
            maintenance=True,
            save_chat=True,
            thinking=0,
            token_budget=80000,
            attachments=["mananbot/gui.py"],
        )


def test_maintenance_at_project_root(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "ROOT", tmp_path)
    normal = Task(tmp_path, "normal project")
    repair = Task(tmp_path, "maintain app")
    repair.maintenance = True
    for t in (normal, repair):
        t.status = "done"
        panel.manager.tasks[t.id] = t
    panel.refresh_tasks()
    assert panel.taskkeys == [normal] and panel.latest is normal
    change_tab(panel, 1)
    assert panel.taskkeys == [repair] and panel.latest is repair
    assert "normal project" not in panel.log.get("1.0", "end")
    change_tab(panel, 0)
    assert panel.taskkeys == [normal] and panel.latest is normal
    assert "maintain app" not in panel.log.get("1.0", "end")


def test_tab_change_denied_when_busy(panel, tmp_path):
    t = Task(tmp_path, "running")
    panel.manager.tasks[t.id] = t
    with patch.object(gui.messagebox, "showinfo") as info:
        change_tab(panel, 1)
        assert not panel.maintenance and panel.tabs.index("current") == 0
        info.assert_called_once()
        t.status = "done"
        panel.pending_approvals.add("pending")
        change_tab(panel, 1)
        assert not panel.maintenance and panel.tabs.index("current") == 0
        panel.pending_approvals.clear()
        change_tab(panel, 1)
        assert panel.maintenance


def test_maintenance_approval_at_project_root(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "ROOT", tmp_path)
    task = Task(tmp_path, "test", maintenance=True)

    def check_request(allowed):
        decisions = []
        worker = threading.Thread(
            target=lambda: decisions.append(
                panel.approve(task, "Review", "Proposed edit")
            ),
            daemon=True,
        )
        worker.start()
        # Dispatch a synthetic review request on Tk's own thread.
        panel.actions.get(timeout=2)()
        try:
            if allowed:
                (window,) = panel.pending_approvals
                assert "Maintain mananbot" in window.title()
                for frame in window.winfo_children():
                    for child in frame.winfo_children():
                        if (
                            isinstance(child, tk.Button)
                            and child["text"] == "Allow once"
                        ):
                            child.invoke()
            assert not panel.pending_approvals
            worker.join(timeout=2)
            assert decisions == [allowed]
        finally:
            task.cancel.set()
            worker.join(timeout=1)
            task.cancel.clear()

    check_request(False)
    change_tab(panel, 1)
    check_request(True)
    task.maintenance = False
    check_request(False)


def test_tab_switch_rechecks_tasks_after_api_shutdown(panel, tmp_path):
    t = Task(tmp_path, "last API request")
    panel.api = Mock()
    panel.api.shutdown.side_effect = lambda: panel.manager.tasks.update({t.id: t})
    with patch.object(gui.messagebox, "showinfo") as busy:
        change_tab(panel, 1)
        busy.assert_called_once()
    assert panel.api is None and panel.tabs.index("current") == 0
    assert panel.project == tmp_path and not panel.maintenance


def test_clear_maintenance_keeps_project_and_draft(panel, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "ROOT", tmp_path)
    normal = Task(tmp_path, "project prompt")
    m1 = Task(tmp_path, "first question", maintenance=True)
    m2 = Task(tmp_path, "second question", maintenance=True)
    for task in (normal, m1, m2):
        task.status = "done"
        task.result = "reply to " + task.prompt
        panel.manager.tasks[task.id] = task
    panel.manager.maintenance_history.append(("first", "reply"))
    panel.prompt.insert("1.0", "unsent project draft")
    change_tab(panel, 1)
    content = panel.log.get("1.0", "end")
    assert "project prompt" not in content
    assert content.index("reply to first question") < content.index("second question")
    with patch.object(gui.messagebox, "askyesno", return_value=True):
        panel.context_button.invoke()
    assert not panel.manager.maintenance_history and not panel.taskkeys
    assert "first question" not in panel.log.get("1.0", "end")
    assert list(panel.manager.tasks) == [normal.id]
    change_tab(panel, 0)
    assert panel.prompt.get("1.0", "end-1c") == "unsent project draft"


def test_memory_gui_after_transfer(panel, tmp_path, monkeypatch):
    vault = gui.vault
    original = tmp_path / "original"
    gui.workspace.memory(original, {"goal": "test question", "result": "retained"})
    vault.opt_in(original, True)
    key = vault.transfer_key()
    with patch.object(gui.simpledialog, "askstring", return_value=key):
        assert panel.unlock_memory()
    assert original in panel.manager.remember
    panel.history()
    dialog = next(w for w in panel.win.winfo_children() if isinstance(w, tk.Toplevel))
    link = next(
        btn
        for frame in dialog.winfo_children()
        for btn in frame.winfo_children()
        if isinstance(btn, tk.Button) and btn["text"] == "Relink moved project"
    )
    with patch.object(gui.messagebox, "askyesno", return_value=True):
        link.invoke()
    assert panel.memory.get() and tmp_path in panel.manager.remember
    assert gui.workspace.memory(tmp_path)[0]["result"] == "retained"
    assert not gui.workspace.memory(original)


def test_set_private_passphrase_from_history(panel, tmp_path):
    panel.history()
    dialog = next(w for w in panel.win.winfo_children() if isinstance(w, tk.Toplevel))
    change = next(
        btn
        for frame in dialog.winfo_children()
        for btn in frame.winfo_children()
        if isinstance(btn, tk.Button) and btn["text"] == "Set passphrase"
    )
    with (
        patch.object(
            gui.simpledialog, "askstring", return_value="local private password"
        ) as prompts,
        patch.object(gui.messagebox, "showinfo") as info,
    ):
        change.invoke()
    assert prompts.call_count == 2 and all(
        c.kwargs["show"] == "*" for c in prompts.call_args_list
    )
    assert info.called and gui.vault.has_passphrase()
    assert not dialog.winfo_exists()


def test_sidebar_restart_and_deleted_memory(application, tmp_path, monkeypatch):
    import time
    from mananbot.agent import Supervisor

    monkeypatch.setattr(gui.workspace, "HOME", tmp_path / "private")
    monkeypatch.setattr(Supervisor, "run", lambda self: "Saved reply " + self.t.prompt)

    def launch():
        win = tk.Toplevel(application)
        win.withdraw()
        return gui.Panel(win, tmp_path)

    def send(view, prompt):
        view.prompt.insert("1.0", prompt)
        view.run()
        deadline = time.monotonic() + 20
        while (
            view.latest.status in ("queued", "running", "waiting_input")
            and time.monotonic() < deadline
        ):
            application.update()
            time.sleep(0.01)
        assert view.latest.status == "done", (
            view.latest.status,
            view.latest.result,
            view.latest.events,
            view.manager.thread.is_alive(),
            view.manager.queue.qsize(),
        )

    file = gui.vault.location()
    view = launch()
    try:
        assert file.is_file() and not view.memory.get()
        send(view, "project message")
        change_tab(view, 1)
        send(view, "maintenance message")
    finally:
        view.close()
    view = launch()
    try:
        assert (
            len(view.taskkeys) == 1
            and view.latest.result == "Saved reply project message"
        )
        assert not gui.workspace.rank(tmp_path, "message")
        change_tab(view, 1)
        assert (
            len(view.taskkeys) == 1
            and view.latest.result == "Saved reply maintenance message"
        )
    finally:
        view.close()
    file.unlink()
    view = launch()
    try:
        assert (
            file.is_file()
            and not view.taskkeys
            and not view.manager.maintenance_history
        )
        send(view, "fresh")
    finally:
        view.close()
    view = launch()
    try:
        assert [t.prompt for t in view.taskkeys] == ["fresh"]
    finally:
        view.close()

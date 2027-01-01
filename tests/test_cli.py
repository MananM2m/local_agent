"""Ensure no task entry point can pick its own model."""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from mananbot import __main__ as cli


@pytest.fixture
def command(tmp_path, monkeypatch):
    manager = MagicMock()
    manager.submit.return_value = SimpleNamespace(
        events=[], status="done", result="Delivered."
    )
    monkeypatch.setattr(
        cli, "Manager", lambda roots, approve, **kwargs: manager
    )

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["mananbot", "--root", str(tmp_path), *args])
        return cli.main()

    return run, manager


def test_attach_and_restrict(command, tmp_path, capsys):
    run, m = command
    assert (
        run(
            "run",
            "Explain the changes",
            "--attach",
            "old file.py",
            "--attach",
            "new.py",
            "--restricted",
        )
        == 0
    )
    args, kw = m.submit.call_args
    assert args == (tmp_path, "Explain the changes", False)
    assert kw["attachments"] == ["old file.py", "new.py"]
    assert kw["restricted"] and not kw["auto"] and "mode" not in kw
    assert capsys.readouterr().out.strip() == "Delivered."
    m.close.assert_called_once()


def test_ask_uses_same_manager_without_tools(command, tmp_path):
    run, m = command
    assert run("ask", "Explain a pointer") == 0
    args, kw = m.submit.call_args
    assert args == (tmp_path, "Explain a pointer", True)
    assert not kw["attachments"] and "mode" not in kw


@pytest.mark.parametrize(
    "args",
    [
        ("run", "hello", "--mode", "worker"),
        ("desktop", "open file"),
        ("image", "robot", "a.png"),
        ("inspect", "x.png"),
        ("video", "orbit", "a.mp4"),
        ("speak", "words", "a.wav"),
        ("sound", "tap", "a.wav"),
        ("ask", "hello", "--attach", "x.txt"),
    ],
)
def test_reject_task_bypasses(command, args):
    run, m = command
    with pytest.raises(SystemExit) as exc:
        run(*args)
    assert exc.value.code == 2
    m.submit.assert_not_called()

"""All Git commands here use throwaway repositories and temporary working directories."""

import os
import subprocess
from pathlib import Path

import pytest

from mananbot import repository as repo


def git(folder: Path, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(
        [
            "git.exe",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            *args,
        ],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "sample repository"
    root.mkdir()
    monkeypatch.setattr(repo, "HOME", tmp_path / "app")
    git(root, "init", "-b", "main")
    (root / "example.py").write_text("hello\n")
    (root / ".gitignore").write_text("*.ignored\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "init")
    return root


def test_branch_uses_head_and_keeps_user_changes(project):
    source = project / "example.py"
    source.write_text("pending\n")
    git(project, "add", "example.py")
    tree = repo.isolate(project)
    assert tree.parent == repo.HOME / "worktrees"
    assert (tree / "example.py").read_text() == "hello\n"
    (tree / "unrelated.txt").write_text("other")
    git(tree, "add", "unrelated.txt")
    (tree / "example.py").write_text("new text\n")
    (tree / "-file with spaces.txt").write_text("new")
    msg = repo.checkpoint(tree, ["example.py", "-file with spaces.txt"])
    assert "mananbot/" in msg
    assert git(tree, "diff", "--name-only", "HEAD~", "HEAD").splitlines() == [
        "-file with spaces.txt",
        "example.py",
    ]
    assert git(tree, "diff", "--cached", "--name-only") == "unrelated.txt"
    assert git(project, "branch", "--show-current") == "main"
    assert source.read_text() == "pending\n"
    assert git(project, "diff", "--cached", "--name-only") == "example.py"


def test_only_new_task_tree(project, monkeypatch):
    monkeypatch.setattr(repo, "HOME", project / ".mananbot")
    with pytest.raises(PermissionError):
        repo.checkpoint(project, ["example.py"])
    task = repo.isolate(project)
    assert not task.is_relative_to(project)
    assert repo.checkpoint(task, ["example.py"]) == "No file edits to checkpoint"
    git(task, "switch", "-c", "other")
    with pytest.raises(PermissionError):
        repo.checkpoint(task, ["example.py"])


def test_rejects_private_ignored_and_separately_staged(project):
    task = repo.isolate(project)
    for name in [".env", "key.pem", "file.ignored"]:
        (task / name).write_text("skip")
        with pytest.raises(PermissionError):
            repo.checkpoint(task, ["example.py", name])
    assert not git(task, "diff", "--cached", "--name-only")
    (task / "example.py").write_text("staged")
    git(task, "add", "example.py")
    (task / "example.py").write_text("unstaged")
    with pytest.raises(PermissionError):
        repo.checkpoint(task, ["example.py"])
    assert git(task, "show", ":example.py") == "staged"


def test_checkout_ignores_hooks_and_rejects_filters(project):
    hooks = project / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for hook in ("post-checkout", "pre-commit", "post-commit"):
        (hooks / hook).write_text("#!/bin/sh\necho triggered > hook-ran\nexit 1\n")
    task = repo.isolate(project)
    (task / "hello").write_text("data")
    repo.checkpoint(task, ["hello"])
    assert not (task / "hook-ran").exists() and not (project / "hook-ran").exists()
    git(project, "config", "filter.example.clean", "cat")
    with pytest.raises(ValueError):
        repo.isolate(project)

"""Explicit local worktrees for trusted Git projects on Windows."""

import os
import subprocess
import uuid
from pathlib import Path

from .store import HOME
from .workspace import safe

# A branch name alone never authorizes a commit in a random checkout.
_created: dict[Path, tuple[str, str, Path]] = {}


def _git(root: Path, *args: str, allowed=(0,)) -> str:
    # Do not search the current checkout for an executable.
    candidates = (Path(d.strip('"')) / "git.exe" for d in os.get_exec_path())
    exe = next(
        (
            g
            for g in candidates
            if g.is_absolute() and len(g.drive) == 2 and g.is_file()
        ),
        None,
    )
    if not exe:
        raise RuntimeError("Install Git for Windows to use isolated tasks.")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
        GIT_LITERAL_PATHSPECS="0" if args[0] == "check-ignore" else "1",
    )
    cmd = [
        exe,
        "--no-pager",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.fsmonitor=false",
        "-c",
        "maintenance.auto=false",
        "-c",
        "gc.auto=0",
        "-c",
        "core.symlinks=false",
        "-c",
        "submodule.recurse=false",
        "-c",
        "commit.gpgSign=false",
        "-c",
        "user.name=mananbot",
        "-c",
        "user.email=mananbot@localhost.invalid",
        *args,
    ]
    response = subprocess.run(
        cmd,
        cwd=root,
        env=env,
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=120,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if response.returncode not in allowed:
        raise RuntimeError(
            "Git failed: " + response.stderr.decode(errors="replace")[:500]
        )
    return response.stdout.decode("utf-8").rstrip("\r\n")


def _verify(root: Path) -> Path:
    if not root.is_dir() or str(root).startswith("\\\\"):
        raise ValueError("Use a local Git project.")
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve(strict=True) != root:
        raise ValueError("Choose the repository root.")
    if _git(
        root,
        "config",
        "--name-only",
        "--get-regexp",
        r"^(filter\..*\.(clean|smudge|process)|core\.sparsecheckout|extensions\.partialclone)$",
        allowed=(0, 1),
    ):
        raise ValueError(
            "Custom filters, sparse and partial clones require manual Git handling."
        )
    return Path(_git(root, "rev-parse", "--absolute-git-dir")).resolve(strict=True)


def isolate(root: Path) -> Path:
    """Return a new local branch and checkout from HEAD without modifying source files."""
    if len(root.drive) != 2 and root.is_absolute():
        raise ValueError("Use a local Git project.")
    root = root.resolve(strict=True)
    _verify(root)
    oid = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
    base = (HOME / "worktrees").resolve()
    if base.is_relative_to(root):
        base = (root.parent / ".mananbot-worktrees").resolve()
    if base.is_relative_to(root) or str(base).startswith("\\\\"):
        raise ValueError("Select a repository with a safe sibling folder.")
    base.mkdir(parents=True, exist_ok=True)
    key = uuid.uuid4().hex[:16]
    branch = "mananbot/" + key
    dest = base / key
    _git(root, "worktree", "add", "--no-track", "-b", branch, str(dest), oid)
    _created[dest] = (branch, oid, _verify(dest))
    return dest


def checkpoint(root: Path, paths: list[str]) -> str:
    """Commit only this run's file edits in the newly created checkout."""
    if len(root.drive) != 2 and root.is_absolute():
        raise ValueError("Use a local Git project.")
    root = root.resolve(strict=True)
    if root not in _created:
        raise PermissionError("Checkpoint requires an isolated task from this session.")
    branch, oid, gitdir = _created[root]
    if (
        _verify(root) != gitdir
        or _git(root, "symbolic-ref", "HEAD") != "refs/heads/" + branch
        or _git(root, "rev-parse", "HEAD") != oid
    ):
        raise PermissionError("The task branch changed. Review it manually.")
    names = []
    for raw in dict.fromkeys(paths):
        path = safe(root, raw)
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Only ordinary files are allowed.")
        name = path.relative_to(root).as_posix()
        if _git(root, "check-ignore", "--no-index", "--", name, allowed=(0, 1)):
            raise PermissionError("Refusing a Git-ignored path.")
        match = _git(root, "ls-files", "--stage", "--", name)
        if match and not match.startswith(("100644 ", "100755 ")):
            raise PermissionError("Cannot checkpoint a link or conflicted path.")
        names.append(name)
    if not names:
        return "No file edits to checkpoint"
    changes = (
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--name-only",
        "--",
        *names,
    )
    if _git(root, *changes):
        raise PermissionError("A task file has separately staged changes.")
    _git(root, "add", "--", *names)
    if not _git(root, *changes):
        return "No file edits to checkpoint"
    _git(
        root,
        "commit",
        "--only",
        "--no-gpg-sign",
        "-m",
        "Checkpoint mananbot edits",
        "--",
        *names,
    )
    _created.pop(root)
    return f"Local checkpoint on {branch} at {_git(root, 'rev-parse', 'HEAD')}"

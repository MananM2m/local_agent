"""Agent-side policy, concurrency and edit semantics."""

import pytest, time
from mananbot import agent, workspace


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "HOME", tmp_path / "private")
    manager = agent.Manager([tmp_path])
    try:
        yield manager, agent.Task(tmp_path, "Fix a bug", auto=True)
    finally:
        manager.close()


def test_create_never_replaces(session):
    m, t = session
    target = t.root / "test.py"
    target.write_text("def keep(): pass")
    with pytest.raises(FileExistsError):
        m.tool(t, dict(tool="write", path=target.name, content="def new(): pass"))
    assert "keep" in target.read_text()
    assert not t.edits


def test_read_edit_compare_and_swap(session):
    m, t = session
    p = t.root / "test.py"
    p.write_bytes(b"first\r\nsecond\r\n")
    a = dict(tool="edit", path=p.name, old="first\nsecond", content="a\nb")
    with pytest.raises(ValueError):
        m.tool(t, a)
    m.tool(t, dict(tool="read", path=p.name))
    p.write_bytes(p.read_bytes() + b"another\r\n")
    with pytest.raises(ValueError):
        m.tool(t, a)
    m.tool(t, dict(tool="read", path=p.name))
    m.tool(t, a)
    assert p.read_bytes() == b"a\r\nb\r\nanother\r\n"
    assert t.edits == [p.name]
    m.tool(t, dict(tool="read", path=p.name))
    m.tool(t, dict(tool="append", path=p.name, content="new line\n"))
    assert p.read_bytes().endswith(b"another\r\nnew line\r\n")


def test_block_execution(session):
    m, t = session
    t.restricted = True
    for tool in ("device", "shell", "desktop"):
        with pytest.raises(PermissionError):
            m.tool(t, dict(tool=tool))
    t.read_only = True
    with pytest.raises(PermissionError):
        m.tool(t, dict(tool="read"))
    with pytest.raises(PermissionError):
        m.submit(t.root, "hi", mode="desktop", restricted=True)
    with pytest.raises(ValueError):
        m.submit(t.root, "hi", max_steps=0)


def test_deadline_and_budget(session):
    m, t = session
    t.tokens = t.token_budget
    with pytest.raises(RuntimeError, match="token budget"):
        m.ask(t, "coder", "example")
    t.deadline = time.monotonic() - 1
    with pytest.raises(RuntimeError, match="time budget"):
        t.check()

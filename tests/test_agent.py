from mananbot import agent, workspace as ws
import pytest, json, time, threading


route = dict(kind="project", depth=2, reasoning=2, output_tokens=200, criteria="match")
passed = dict(passed=True, feedback="matches")


class Fake:
    def __init__(self, *answers):
        self.calls = []
        self.answers = iter(answers)
        self.stats = dict(total_tokens=5)

    def chat(self, role, prompt, **kwargs):
        self.calls.append(role)
        out = next(self.answers)
        return json.dumps(out) if isinstance(out, dict) else out

    def close(self):
        pass

    def idle(self):
        pass


def run(p, *answers, **options):
    m = agent.Manager([p], engine=Fake(*answers))
    try:
        t = m.submit(p, options.pop("prompt", "create a script"), **options)
        for i in range(200):
            if t.status not in ("queued", "running"):
                break
            time.sleep(0.01)
        return t, m.engine.calls
    finally:
        m.close()


def test_dispatch(tmp_path):
    t, roles = run(
        tmp_path,
        dict(route, depth=4),
        {
            "criteria": "two",
            "tasks": [
                {"kind": "text", "goal": "list"},
                {"kind": "code", "goal": "implement"},
            ],
        },
        "a",
        "b",
        passed,
        {"deliver": True},
        prompt="design a new app",
    )
    assert (
        t.status == "done"
        and roles == ["router", "architect", "worker", "coder", "architect", "router"]
        and t.tokens == 30
        and t.result == "a\n\nb"
    )


def test_read_only(tmp_path):
    t, roles = run(
        tmp_path,
        route,
        {"tool": "write", "path": "out", "content": "bad"},
        passed,
        read_only=True,
        auto=True,
    )
    assert (
        t.status == "done"
        and not (tmp_path / "out").exists()
        and roles == ["router", "coder", "router"]
    )


def test_approval(tmp_path):
    t, _ = run(tmp_path, route, {"tool": "write", "path": "out", "content": "bad"})
    assert t.status == "failed" and not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        r"c:\data",
        "foo:stream",
        ".git/config",
        ".env.local",
        r"\\server\share",
        "aux.txt",
        "x/.ssh/key",
        "secret.pem",
        ".. /bad",
    ],
)
def test_bad_path(tmp_path, path):
    with pytest.raises((PermissionError, ValueError)):
        ws.safe(tmp_path, path)


def test_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HOME", tmp_path / "private")
    f = tmp_path / "test.txt"
    f.write_bytes(b"old")
    key = ws.replace(tmp_path, "test.txt", "new", lambda *_: True, "old").split()[-1]
    assert f.read_bytes() == b"new"
    f.write_bytes(b"different")
    with pytest.raises(RuntimeError):
        ws.undo(tmp_path, key)
    f.write_bytes(b"new")
    ws.undo(tmp_path, key)
    assert f.read_bytes() == b"old"


def test_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HOME", tmp_path)
    ws.memory(tmp_path, {"test": "private content"})
    assert "private content" in ws.rank(tmp_path, "content")
    assert b"private content" not in (ws.state(tmp_path) / "history.bin").read_bytes()
    assert not ws.memory(tmp_path / "different")
    assert not ws.memory(tmp_path, clear=True)


def test_command(tmp_path):
    assert "42" in ws.shell(tmp_path, "6*7", threading.Event())


def test_repeat(tmp_path):
    t, _ = run(tmp_path, route, *[dict(tool="list")] * 3)
    assert t.status == "failed" and "repeated" in t.result

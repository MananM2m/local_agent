from mananbot import agent, workspace as ws
import pytest, json, time, threading


route = dict(
    kind="project",
    programming=False,
    implementation=False,
    depth=2,
    reasoning=2,
    output_tokens=200,
    criteria="match",
)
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
            if t.status not in ("queued", "running", "waiting_input"):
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
            "question": "",
            "tasks": [
                {"kind": "text", "stage": "work", "goal": "list"},
                {"kind": "code", "stage": "work", "goal": "implement"},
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
    assert b"private content" not in (ws.HOME / "memory.mbot").read_bytes()
    assert not ws.memory(tmp_path / "different")
    assert not ws.memory(tmp_path, clear=True)


def test_command(tmp_path):
    assert "42" in ws.shell(tmp_path, "6*7", threading.Event())


def test_repeat_replays_the_previous_result(tmp_path):
    action = dict(tool="list", query="missing")
    t, _ = run(
        tmp_path,
        route,
        action,
        action,
        dict(tool="finish", answer="completed"),
        passed,
    )
    assert t.status == "done" and t.result == "completed"
    assert any("Replayed cached result" in event for event in t.events)


def test_repeated_write_does_not_run_twice(tmp_path, monkeypatch):
    calls = []
    replace = ws.replace

    def counted(*args, **kwargs):
        calls.append(args[1])
        return replace(*args, **kwargs)

    monkeypatch.setattr(ws, "replace", counted)
    action = dict(tool="write", path="calculator.py", content="print(1 + 1)\n")
    t, _ = run(
        tmp_path,
        route,
        action,
        action,
        dict(tool="finish", answer="created"),
        passed,
        auto=True,
    )
    assert t.status == "done"
    assert (tmp_path / "calculator.py").read_text() == "print(1 + 1)\n"
    assert calls == ["calculator.py"]


def test_shutdown_does_not_block_on_a_full_queue(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def blocked(self):
        entered.set()
        release.wait(5)
        return "finished"

    monkeypatch.setattr(agent.Supervisor, "run", blocked)
    manager = agent.Manager([tmp_path], engine=Fake())
    active = manager.submit(tmp_path, "active")
    assert entered.wait(2)
    queued = [manager.submit(tmp_path, f"queued {i}") for i in range(32)]
    closer = threading.Thread(target=manager.close)
    closer.start()
    closer.join(3)
    try:
        assert not closer.is_alive()
        assert all(task.status == "cancelled" for task in queued)
    finally:
        release.set()
        manager.thread.join(2)
        closer.join(2)
    assert active.status == "cancelled"
    with pytest.raises(RuntimeError, match="shutting down"):
        manager.submit(tmp_path, "late request")

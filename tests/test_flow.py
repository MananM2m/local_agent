"""Exercise real task execution with scripted supervisor and worker decisions."""

import json
import time
import pytest

from mananbot import access, agent, flow, image, routing, workspace

OK = dict(passed=True, feedback="matches")
NO = dict(passed=False, feedback="include the orange robot")
FINISH = dict(tool="finish", answer="updated")


def route(kind="text", **changes):
    return dict(
        dict(
            kind=kind,
            depth=1,
            reasoning=1,
            output_tokens=50,
            criteria="correct content",
        ),
        **changes,
    )


class Script:
    stats = {"total_tokens": 10}

    def __init__(self):
        self.answers = []
        self.calls = []

    def chat(self, role, prompt, **kw):
        self.calls.append((role, prompt, kw["system"]))
        reply = self.answers.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)

    def close(self):
        pass

    def idle(self):
        pass


@pytest.fixture
def session(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    monkeypatch.setattr(workspace, "HOME", private)
    monkeypatch.setattr(flow, "HOME", private)
    m = agent.Manager([tmp_path], engine=Script(), policy=routing.Policy())
    try:
        yield m
    finally:
        m.close()


def run(m, root, *answers, prompt="do it", **kw):
    m.engine.answers.extend(answers)
    task = m.submit(root, prompt, **kw)
    end = time.monotonic() + 5
    while task.status in ("running", "queued"):
        assert time.monotonic() < end
        time.sleep(0.01)
    return task


def test_revise_and_preserve_text(session, tmp_path):
    t = run(session, tmp_path, route(), "rejected", NO, "  orange robot\n", OK)
    assert t.status == "done" and t.result == "  orange robot\n"
    assert t.attempt == 2 and t.tokens == 50
    assert [c[0] for c in session.engine.calls] == [
        "router",
        "worker",
        "router",
        "worker",
        "router",
    ]
    assert NO["feedback"] in session.engine.calls[3][1]
    assert all(j["status"] == "approved" for j in t.jobs)


def test_stop_on_limit(session, tmp_path):
    t = run(session, tmp_path, route(), *(["bad draft", NO] * 3))
    assert t.status == "failed" and t.attempt == 3 and "bad draft" not in t.result
    assert "3 attempts" in t.result


@pytest.mark.parametrize(
    "field,limit", [("depth", 2), ("reasoning", 3), ("output_tokens", 1200)]
)
def test_escalation_boundaries(session, tmp_path, field, limit):
    assert not session.policy.escalation(route(**{field: limit}))
    plan = dict(
        criteria="correct", tasks=[dict(kind="code", goal="senior instructions")]
    )
    t = run(
        session,
        tmp_path,
        route(**{field: limit + 1}),
        plan,
        "bad",
        NO,
        "better",
        OK,
        dict(deliver=False),
        "best",
        OK,
        dict(deliver=True),
    )
    assert t.result == "best" and t.supervisor == "architect"
    assert [c[0] for c in session.engine.calls] == [
        "router",
        "architect",
        "coder",
        "architect",
        "coder",
        "architect",
        "router",
        "coder",
        "architect",
        "router",
    ]
    assert "senior instructions" in session.engine.calls[2][1]


def test_invalid_decision(session, tmp_path):
    t = run(session, tmp_path, route(depth=True), route(kind="shell"))
    assert t.status == "failed" and "Invalid router" in t.result
    assert [c[0] for c in session.engine.calls] == ["router", "router"]


def test_invalid_grade_never_approves(session, tmp_path):
    t = run(
        session,
        tmp_path,
        route(),
        "secret draft",
        dict(passed="false", feedback=""),
        "unparseable",
    )
    assert t.status == "failed" and "secret draft" not in t.result


def test_syntax_overrides_grade(session, tmp_path):
    session.policy = routing.Policy(max_attempts=1)
    t = run(
        session,
        tmp_path,
        route("project"),
        dict(tool="write", path="abc.py", content="def ("),
        FINISH,
        OK,
        auto=True,
    )
    assert (
        t.status == "failed"
        and "abc.py line 1" in t.result
        and "Partial edits" in t.result
    )


def test_no_replaying_external_actions(session, tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "shell", lambda *args: "Exit 1")
    session.approve = lambda *args: True
    t = run(
        session,
        tmp_path,
        route("project"),
        dict(tool="shell", command="demo"),
        FINISH,
        OK,
    )
    assert "No automatic replay" in t.result and t.attempt == 1 and t.exits == [1]


def test_media_checked_before_publish(session, tmp_path, monkeypatch):
    drafts = []

    def render(engine, prompt, path, *a, **kw):
        assert not (tmp_path / "test.png").exists()
        drafts.append((path, prompt))
        path.write_text("orange" if len(drafts) == 2 else "blue")

    monkeypatch.setattr(image, "generate", render)
    monkeypatch.setattr(
        flow.media, "inspect_file", lambda engine, path, *args: path.read_text()
    )
    t = run(
        session,
        tmp_path,
        route("image"),
        NO,
        OK,
        prompt="Draw an orange robot in test.png",
        auto=True,
    )
    assert t.status == "done" and t.artifacts == ["test.png"]
    assert "blue" in session.engine.calls[1][1]
    assert NO["feedback"] in drafts[1][1]
    assert (tmp_path / "test.png").read_text() == "orange"
    assert not any(path.exists() for path, _ in drafts)
    t = run(session, tmp_path, route("image"), prompt="Draw a new test.png", auto=True)
    assert "FileExistsError" in t.result and len(drafts) == 2


@pytest.fixture
def install(tmp_path, monkeypatch):
    root = tmp_path / "app"
    root.mkdir()
    for module in (agent, access, routing):
        monkeypatch.setattr(module, "ROOT", root)
    (root / "permissions.json").write_text(json.dumps(access.defaults()))
    (root / "routing.json").write_text(json.dumps(vars(routing.Policy())))
    return root


@pytest.mark.parametrize("allow", [False, True])
def test_maintenance_approval_and_recovery(session, install, tmp_path, allow):
    session.remember.add(install)
    seen = []
    session.approve = lambda t, title, detail: seen.append((title, detail)) or allow
    with pytest.raises(PermissionError):
        session.submit(tmp_path, "wrong root", maintenance=True)
    file = install / "permissions.json"
    file.write_text("broken")
    t = run(
        session,
        install,
        route("desktop"),
        dict(tool="read", path=file.name),
        dict(
            tool="edit",
            path=file.name,
            old="broken",
            content=json.dumps(dict(access.defaults(), desktop=False)),
        ),
        FINISH,
        OK,
        maintenance=True,
        auto=True,
    )
    assert t.restricted and not t.auto and not t.memory
    assert len(seen) == 1 and "mananbot" in seen[0][0] and "desktop" in seen[0][1]
    if allow:
        assert t.status == "done" and not access.load()["desktop"]
        next_task = run(session, tmp_path, route("desktop"), prompt="use pc")
        assert "desktop disabled" in next_task.result
        assert (
            "updated" in session.maintenance_context()
            and "updated" not in session.engine.calls[-1][1]
        )
    else:
        assert "declined" in t.result and file.read_text() == "broken"
        assert not session.maintenance_context()


@pytest.mark.parametrize("tool", ["shell", "device", "desktop"])
def test_maintenance_blocks_external_actions(session, install, tool):
    t = run(session, install, route("project"), dict(tool=tool), maintenance=True)
    assert t.status == "failed" and "PermissionError" in t.result


def test_invalid_config_or_python_cannot_reach_approval(session, install):
    for name, body in [
        ("permissions.json", json.dumps(dict(access.defaults(), desktop=1))),
        ("routing.json", "{}"),
        ("routing.json", json.dumps(dict(vars(routing.Policy()), max_attempts=30))),
        ("mananbot/gui.py", "def broken("),
    ]:
        path = install / name
        old = path.read_text() if path.exists() else None
        with pytest.raises((ValueError, SyntaxError)):
            workspace.replace(
                install, name, body, lambda *_: pytest.fail("invalid change"), old
            )
        assert not path.exists() or path.read_text() == old


def test_protected_source_even_from_parent_project(session, install, tmp_path):
    task = agent.Task(tmp_path, "test", auto=True)
    with pytest.raises(PermissionError, match="declined"):
        session.tool(
            task, dict(tool="write", path="app/mananbot/example.py", content="pass")
        )
    with pytest.raises(PermissionError, match="Maintain"):
        session.tool(
            task, dict(tool="write", path="app/permissions.json", content="{}")
        )


@pytest.mark.parametrize(
    "kind,capability",
    [("device", "devices"), ("desktop", "desktop"), ("image", "media")],
)
def test_capability_ceiling(session, tmp_path, monkeypatch, kind, capability):
    monkeypatch.setattr(
        access, "load", lambda: dict(access.defaults(), **{capability: False})
    )
    t = run(session, tmp_path, route(kind), auto=True)
    assert t.status == "failed" and capability + " disabled" in t.result
    assert len(session.engine.calls) == 1


@pytest.mark.parametrize(
    "filename,key,value",
    [("permissions.json", "desktop", False), ("routing.json", "max_attempts", 2)],
)
def test_setting_tool_is_scoped_reviewed_and_reversible(
    session, install, filename, key, value
):
    path = install / filename
    original = json.loads(path.read_bytes())
    before = (json.dumps(original, indent=2) + "\r\n").encode()
    path.write_bytes(before)
    diff = []
    session.approve = lambda task, title, details: diff.append(details) or True
    action = dict(tool="setting", name=key, value=value)
    with pytest.raises(PermissionError):
        session.tool(agent.Task(install, "hi", auto=True), action)
    task = run(session, install, route("project"), action, FINISH, OK, maintenance=True)
    assert task.status == "done" and task.edits == [filename]
    assert len(diff) == 1 and "Settings apply to the next task" in task.result
    assert json.loads(path.read_bytes()) == {**original, key: value}
    assert path.read_bytes().endswith(b"\r\n")
    checkpoint = next(line.split()[-1] for line in task.events if "| undo " in line)
    workspace.undo(install, checkpoint)
    assert path.read_bytes() == before


def test_max_thinking_escalates_simple_task(session, tmp_path):
    plan = dict(criteria="correct", tasks=[dict(kind="text", goal="respond")])
    result = run(
        session, tmp_path, route(), plan, "answer", OK, dict(deliver=True), thinking=2
    )
    assert result.status == "done"
    assert [c[0] for c in session.engine.calls] == [
        "router",
        "architect",
        "worker",
        "architect",
        "router",
    ]


def test_infinite_tokens_remove_retry_and_total_token_limits(session, tmp_path):
    session.engine.stats = {"total_tokens": 1000000}
    result = run(
        session,
        tmp_path,
        route(),
        *(["draft", NO] * 4),
        "answer",
        OK,
        token_budget=None,
    )
    assert result.status == "done" and result.attempt == 5
    assert result.tokens > 1000000

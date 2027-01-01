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
            programming=False,
            implementation=False,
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
    while task.status in ("running", "queued", "waiting_input"):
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


def test_architect_takes_over_project_revision(session, tmp_path):
    task = run(
        session,
        tmp_path,
        route("project", depth=3),
        {
            "criteria": "Return the corrected result",
            "question": "",
            "tasks": [
                {"kind": "project", "stage": "work", "goal": "Complete the requested code"}
            ],
        },
        dict(tool="finish", answer="first draft"),
        dict(passed=False, feedback="Correct the parser edge case"),
        dict(tool="finish", answer="corrected result"),
        OK,
        {"deliver": True},
        prompt="Complete the requested code",
    )

    assert task.status == "done" and task.result.endswith("corrected result")
    assert any(
        role == "architect" and "Required correction: Correct the parser edge case" in prompt
        for role, prompt, _ in session.engine.calls
    )


def test_text_worker_pauses_for_required_input(session, tmp_path):
    observed = []

    def answer(task, question):
        observed.append((task.status, task.snapshot()["question"], question))
        return "Python"

    session.ask_user_callback = answer
    t = run(
        session,
        tmp_path,
        route("text"),
        dict(tool="ask_user", question="Which language should the example use?"),
        dict(tool="finish", answer="Here is the Python example."),
        OK,
    )
    assert t.status == "done" and t.result == "Here is the Python example."
    assert observed == [
        (
            "waiting_input",
            "Which language should the example use?",
            "Which language should the example use?",
        )
    ]
    assert t.question == ""
    assert any("Clarification received" in event for event in t.events)


def test_worker_action_limit_checkpoints_and_continues(session, tmp_path):
    task = run(
        session,
        tmp_path,
        route("project"),
        {"tool": "list", "query": "missing"},
        FINISH,
        OK,
        max_steps=1,
    )

    assert task.status == "done" and task.result == "updated", task.result
    assert sum("Worker checkpoint saved" in event for event in task.events) == 1
    assert [role for role, _, _ in session.engine.calls] == [
        "router",
        "coder",
        "coder",
        "router",
    ]


def test_stops_repeating_cached_actions_without_progress(session, tmp_path):
    task = run(
        session,
        tmp_path,
        route("project"),
        {"tool": "list", "query": "missing"},
        {"tool": "list", "query": "other"},
        {"tool": "list", "query": "missing"},
        {"tool": "list", "query": "other"},
        {"tool": "list", "query": "missing"},
        {"continue_work": False, "instruction": ""},
        max_steps=1,
    )

    assert task.status == "failed"
    assert "Architect could not safely recover" in task.result
    assert sum("Replayed cached result" in event for event in task.events) == 2
    assert any(
        "Stalled worker • repeated cached actions" in event for event in task.events
    )


def test_architect_recovers_stalled_worker_from_checkpoint(
    session, tmp_path, monkeypatch
):
    searches = []
    search = workspace.search

    def counted_search(*args):
        searches.append(args[1])
        return search(*args)

    monkeypatch.setattr(workspace, "search", counted_search)
    repeated = {"tool": "list", "query": "missing"}
    recovery = {
        "continue_work": True,
        "instruction": "Use the cached search result and finish the assigned task.",
    }
    task = run(
        session,
        tmp_path,
        route("project"),
        repeated,
        repeated,
        repeated,
        repeated,
        recovery,
        repeated,
        FINISH,
        OK,
        {"deliver": True},
    )

    assert task.status == "done" and task.result == "updated", task.result
    assert searches == ["missing"]
    assert any("architect recovering stalled worker" in event for event in task.events)
    assert any("Architect recovery •" in event for event in task.events)


def test_architect_recovery_can_retry_failed_edit_after_read(session, tmp_path):
    edit = {"tool": "edit", "path": "demo.py", "old": "before", "content": "after"}
    task = run(
        session,
        tmp_path,
        route("project"),
        {"tool": "write", "path": "demo.py", "content": "before\n"},
        edit,
        {"tool": "edit", "path": "demo.py", "old": "before\n", "content": "after"},
        {"tool": "edit", "path": "demo.py", "old": "not present", "content": "after"},
        {
            "continue_work": True,
            "instruction": "Read demo.py to refresh its state, then retry the edit.",
        },
        {"tool": "read", "path": "demo.py"},
        edit,
        {"tool": "read", "path": "demo.py"},
        {"tool": "edit", "path": "demo.py", "old": "after", "content": "done"},
        FINISH,
        OK,
        {"deliver": True},
        prompt="Create demo.py and change its contents from before to after",
        auto=True,
    )

    assert task.status == "done" and task.result.endswith("updated"), task.result
    assert (tmp_path / "demo.py").read_text() == "done\n"
    assert any("Architect recovery •" in event for event in task.events)
    assert any(
        "Immediate architect recovery objective" in prompt
        for role, prompt, _ in session.engine.calls
        if role == "architect"
    )


def test_cancelled_clarification_cancels_the_task(session, tmp_path):
    session.ask_user_callback = lambda task, question: None
    t = run(
        session,
        tmp_path,
        route("text"),
        dict(tool="ask_user", question="Which language?"),
    )
    assert t.status == "cancelled"
    assert t.cancel.is_set()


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
        criteria="correct",
        question="",
        tasks=[dict(kind="code", stage="work", goal="senior instructions")],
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


def test_architect_pauses_for_clarification_before_delegating(session, tmp_path):
    observed = []

    def answer(task, question):
        observed.append((task.status, task.snapshot()["question"], question))
        return "Use Python and support basic trig functions."

    session.ask_user_callback = answer
    initial_plan = dict(
        criteria="Create the requested example",
        question="Which language and functions should it support?",
        tasks=[],
    )
    clarified_plan = dict(
        criteria="Create the requested example",
        question="",
        tasks=[dict(kind="text", stage="work", goal="Draft the example")],
    )
    t = run(
        session,
        tmp_path,
        route("text", depth=3),
        initial_plan,
        clarified_plan,
        dict(tool="finish", answer="Python example with basic trigonometry."),
        OK,
        dict(deliver=True),
        prompt="Create a calculator example",
    )

    assert t.status == "done"
    assert observed == [
        (
            "waiting_input",
            "Which language and functions should it support?",
            "Which language and functions should it support?",
        )
    ]
    assert "Use Python and support basic trig functions." in session.engine.calls[2][1]
    assert t.jobs[0]["goal"] == "Create a calculator example"


def test_programming_plan_delegates_test_authoring_and_execution(
    session, tmp_path, monkeypatch
):
    session.approve = lambda *args: True
    monkeypatch.setattr(
        workspace, "shell", lambda *args: "Exit 0\n3 passed"
    )
    incomplete_plan = dict(
        criteria="Calculator works and tests pass",
        question="",
        tasks=[
            dict(kind="project", stage="implementation", goal="Implement calculator"),
            dict(kind="project", stage="test_execution", goal="Run calculator tests"),
        ],
    )
    task = run(
        session,
        tmp_path,
        route("project", programming=True, implementation=True),
        incomplete_plan,
        dict(
            tool="finish",
            answer="implemented calculator\n" + "x" * 5000 + "\nimplementation-end",
        ),
        dict(
            tool="write",
            path="test_calculator.py",
            content="def test_calculator():\n    assert 1 + 1 == 2\n",
        ),
        dict(tool="finish", answer="tests added"),
        dict(tool="shell", command="pytest"),
        dict(tool="finish", answer="tests run: 3 passed"),
        OK,
        dict(deliver=True),
        prompt="Create a calculator",
        auto=True,
    )
    assert task.status == "done"
    assert task.supervisor == "architect"
    assert task.jobs[-1]["shell_exits"] == [0]
    assert [job["stage"] for job in task.jobs] == [
        "implementation",
        "test_authoring",
        "test_execution",
    ]
    assert "test_authoring" in session.engine.calls[1][2]
    architect_review = session.engine.calls[-2][1]
    assert all(
        result in architect_review
        for result in ("implemented", "tests added", "tests run")
    )
    test_authoring_prompt = session.engine.calls[3][1]
    assert "implementation-end" in test_authoring_prompt
    test_execution_prompt = session.engine.calls[5][1]
    assert (
        "implementation-end" in test_execution_prompt
        and "tests added" in test_execution_prompt
    )


def test_programming_plans_scale_and_repair_missing_stages():
    plan = dict(
        criteria="All modules are implemented and tested",
        question="",
        tasks=[
            dict(kind="project", stage="implementation", goal=f"Implement part {i}")
            for i in range(5)
        ],
    )
    routing.check(plan, routing.PLAN)
    routing.repair_plan(plan, programming=True, implementation=True)
    assert len(plan["tasks"]) == 7
    assert [job["stage"] for job in plan["tasks"]][-2:] == [
        "test_authoring",
        "test_execution",
    ]


def test_read_only_programming_plan_does_not_require_execution(session, tmp_path):
    task = run(
        session,
        tmp_path,
        route("project", programming=True),
        dict(
            criteria="Proposed tests cover the requested behavior",
            question="",
            tasks=[
                dict(
                    kind="project",
                    stage="test_authoring",
                    goal="Propose focused tests without editing files",
                )
            ],
        ),
        dict(tool="finish", answer="Suggested focused test cases"),
        OK,
        dict(deliver=True),
        read_only=True,
    )
    assert task.status == "done"
    assert [job["stage"] for job in task.jobs] == ["test_authoring"]


def test_programming_plan_cannot_pass_without_running_tests(session, tmp_path):
    session.policy = routing.Policy(max_attempts=1)
    plan = dict(
        criteria="Tests pass",
        question="",
        tasks=[
            dict(kind="project", stage="implementation", goal="Implement change"),
            dict(kind="project", stage="test_authoring", goal="Write tests"),
            dict(kind="project", stage="test_execution", goal="Run tests"),
        ],
    )
    task = run(
        session,
        tmp_path,
        route("project", programming=True, implementation=True),
        plan,
        FINISH,
        dict(
            tool="write",
            path="test_calculator.py",
            content="def test_calculator():\n    assert 1 + 1 == 2\n",
        ),
        dict(tool="finish", answer="tests added"),
        FINISH,
        FINISH,
        OK,
        prompt="Fix the implementation",
        auto=True,
    )
    assert task.status == "failed"
    assert "Required test execution did not run a shell command" in task.result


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


@pytest.mark.parametrize("tool", ["device", "desktop"])
def test_maintenance_blocks_external_actions(session, install, tool):
    t = run(session, install, route("project"), dict(tool=tool), maintenance=True)
    assert t.status == "failed" and "PermissionError" in t.result


def test_maintenance_runs_approved_project_commands(session, install, monkeypatch):
    seen = []
    session.approve = lambda task, title, detail: seen.append((title, detail)) or True
    monkeypatch.setattr(workspace, "shell", lambda *args: "Exit 0\n2 passed")
    task = run(
        session,
        install,
        route("project"),
        dict(tool="shell", command="pytest -q tests/test_agent.py"),
        FINISH,
        OK,
        maintenance=True,
    )
    assert task.status == "done"
    assert task.exits == [0]
    assert len(seen) == 1 and "PowerShell" in seen[0][0]


def test_maintenance_plans_and_verifies_code_fixes(session, install, monkeypatch):
    session.approve = lambda *args: True
    monkeypatch.setattr(workspace, "shell", lambda *args: "Exit 0\n2 passed")
    task = run(
        session,
        install,
        route("project", programming=True, implementation=True),
        dict(
            criteria="Fix is implemented and tests pass",
            question="",
            tasks=[
                dict(kind="project", stage="implementation", goal="Add the fix"),
                dict(kind="project", stage="test_authoring", goal="Write a focused test"),
                dict(kind="project", stage="test_execution", goal="Run the focused test"),
            ],
        ),
        dict(tool="write", path="fix.py", content="def fixed():\n    return True\n"),
        FINISH,
        dict(
            tool="write",
            path="test_fix.py",
            content="from fix import fixed\n\n\ndef test_fixed():\n    assert fixed()\n",
        ),
        FINISH,
        dict(tool="shell", command="pytest -q test_fix.py"),
        FINISH,
        OK,
        dict(deliver=True),
        prompt="Fix the confirmed bug and add a focused test",
        maintenance=True,
    )
    assert task.status == "done"
    assert [job["stage"] for job in task.jobs] == [
        "implementation",
        "test_authoring",
        "test_execution",
    ]
    assert task.edits == ["fix.py", "test_fix.py"]
    assert task.exits == [0]


def test_maintenance_respects_disabled_shell_permission(session, install):
    settings = access.defaults()
    settings["shell"] = False
    (install / "permissions.json").write_text(json.dumps(settings))
    session.approve = lambda *args: pytest.fail("disabled shell requested approval")
    task = run(
        session,
        install,
        route("project"),
        dict(tool="shell", command="pytest"),
        maintenance=True,
    )
    assert task.status == "failed" and "Shell disabled" in task.result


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
    plan = dict(
        criteria="correct",
        question="",
        tasks=[dict(kind="text", stage="work", goal="respond")],
    )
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

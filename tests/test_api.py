"""Real loopback requests with a disposable token and no model downloads."""

import json
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest

from mananbot import api
from mananbot.agent import Manager
from mananbot.routing import Policy


class ScriptedEngine:
    def __init__(self):
        self.stats = {}
        self.calls = []
        self.kind = "text"

    def chat(self, role, prompt, **kwargs):
        system = kwargs.get("system", "")
        self.calls.append((role, system, prompt))
        if system.startswith("ROUTE"):
            return json.dumps(
                {
                    "kind": self.kind,
                    "programming": False,
                    "implementation": False,
                    "depth": 1,
                    "reasoning": 1,
                    "output_tokens": 100,
                    "criteria": "answer precisely",
                }
            )
        if system.startswith("GRADE"):
            return json.dumps({"passed": True, "feedback": ""})
        if system.startswith("DELIVER"):
            return json.dumps({"deliver": True})
        return "Hello there!"

    def idle(self):
        pass

    def close(self):
        pass


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "HOME", tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    manager = Manager([project], engine=ScriptedEngine(), policy=Policy())
    key = tmp_path / "api.token"
    key.write_text("old")
    server = api.start(manager, port=0)
    token = key.read_text()
    assert token != "old" and len(token) >= 40
    assert server.server_address[0] == "127.0.0.1"

    def call(path="/tasks", data=None, status=200, headers=None):
        conn = HTTPConnection(*server.server_address, timeout=5)
        auth = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        try:
            conn.request(
                "GET" if data is None else "POST",
                path,
                json.dumps(data) if data is not None else None,
                auth | (headers or {}),
            )
            response = conn.getresponse()
            result = json.loads(response.read())
            assert response.status == status, result
            assert response.getheader("Cache-Control") == "no-store"
            return result
        finally:
            conn.close()

    try:
        yield (
            call,
            manager,
            {"prompt": "Hello", "root": str(project), "read_only": True},
        )
    finally:
        server.shutdown()
        server.server_close()
        manager.close()
        assert not key.exists()


def test_access(local):
    call, m, body = local
    call(data=body, headers={"Authorization": "Bearer bad"}, status=401)
    call(data=body, headers={"Host": "example.net"}, status=403)
    call(data=body, headers={"Origin": "null"}, status=403)
    call(data=body, headers={"Content-Type": "text/plain"}, status=400)
    call(data=body | {"auto": True}, status=400)
    call(data=body | {"maintenance": True}, status=400)
    call(data=body | {"read_only": "false"}, status=400)
    call(data=body | {"prompt": "x" * 18001}, status=400)
    for root in (
        "../project",
        str(api.HOME),
        r"\\invalid\share",
        "//invalid/share",
        None,
    ):
        call(data=body | {"root": root}, status=403)
    assert not m.tasks


def test_task_lifecycle(local):
    call, manager, body = local
    task = call(data=body, status=202)
    assert task["read_only"]
    path = "/tasks/" + task["id"]
    assert call(path)["id"] == task["id"]
    call(path + "/cancel", {})
    assert manager.tasks[task["id"]].cancel.is_set()
    foreign = manager.submit(next(iter(manager.roots)), "private", True)
    call("/tasks/" + foreign.id, status=404)
    call("/tasks/" + foreign.id + "/cancel", {}, status=404)
    assert not foreign.cancel.is_set()
    manager.roots.clear()
    call(path, status=404)


def test_task_budgets_are_validated_and_forwarded(local):
    call, manager, body = local
    for options in (
        {"max_steps": 0},
        {"seconds": -1},
        {"token_budget": None},
        {"thinking": 3},
    ):
        call(data=body | options, status=400)
    response = call(
        data=body
        | {
            "max_steps": 24,
            "seconds": 300,
            "token_budget": 32000,
            "thinking": 2,
        },
        status=202,
    )
    task = manager.tasks[response["id"]]
    assert task.max_steps == 24
    assert task.deadline > time.monotonic()
    assert task.token_budget == 32000
    assert task.thinking == 2


def test_task_status_exposes_and_resumes_clarification(local):
    call, manager, body = local
    requested = threading.Event()
    answer = threading.Event()

    def clarify(task, question):
        assert question == "Which language?"
        requested.set()
        assert answer.wait(3)
        return "Python"

    manager.ask_user_callback = clarify
    responses = iter(
        [
            {
                "kind": "project",
                "programming": False,
                "implementation": False,
                "depth": 1,
                "reasoning": 1,
                "output_tokens": 100,
                "criteria": "answer precisely",
            },
            {"tool": "ask_user", "question": "Which language?"},
            {"tool": "finish", "answer": "Python calculator created."},
            {"passed": True, "feedback": "matches"},
        ]
    )
    manager.engine.chat = lambda *args, **kwargs: json.dumps(next(responses))
    task = call(data=body | {"read_only": False}, status=202)
    assert requested.wait(3)
    path = "/tasks/" + task["id"]
    waiting = call(path)
    assert waiting["status"] == "waiting_input"
    assert waiting["question"] == "Which language?"
    answer.set()
    deadline = time.monotonic() + 3
    while True:
        result = call(path)
        if result["status"] not in ("queued", "running", "waiting_input"):
            break
        assert time.monotonic() < deadline, result
        time.sleep(0.01)
    assert result["status"] == "done"
    assert result["question"] == ""


def test_read_only_chat(local):
    call, manager, _ = local
    model = call("/v1/models")["data"][0]["id"]
    chat = "/v1/chat/completions"
    data = {"model": model, "messages": [{"role": "user", "content": "Hi!"}]}
    call(chat, data | {"stream": True}, status=400)
    call(chat, data | {"tools": [{}]}, status=400)
    for extra in (
        {"model": "architect"},
        {"maintenance": True},
        {"mode": "coder"},
        {"attachments": ["example.txt"]},
    ):
        call(chat, data | extra, status=400)
    call(
        chat,
        {
            "messages": [
                {"role": "user", "content": "hello", "attachments": ["one.txt"]}
            ]
        },
        status=400,
    )
    manager.remember.update(manager.roots)
    manager.engine.kind = "desktop"  # A bad routing decision cannot enable tools.
    result = call(chat, data)
    assert result["choices"][0]["message"] == {
        "role": "assistant",
        "content": "Hello there!",
    }
    assert [role for role, _, _ in manager.engine.calls] == [
        "router",
        "worker",
        "router",
    ]
    assert "user: Hi!" in manager.engine.calls[0][2]
    task = next(iter(manager.tasks.values()))
    assert task.read_only and not task.memory
    call("/tasks/" + task.id, status=404)


def test_attachment_input(local):
    call, manager, body = local
    root = Path(body["root"])
    (root / "one.txt").write_text("sample text", encoding="utf8")
    data = body | {"attachments": ["one.txt"]}
    call(data=data, status=400)
    data["read_only"] = False
    for extra in (
        {"mode": "coder"},
        {"model": "worker"},
        {"attachments": "one.txt"},
        {"attachments": [None]},
        {"attachments": None},
    ):
        call(data=data | extra, status=400)
    for name in ("../outside.txt", ".env", ".mananbot/api.token"):
        call(data=data | {"attachments": [name]}, status=403)
    call(data=data | {"attachments": ["one.txt", "one.txt"]}, status=400)
    assert not manager.tasks
    response = call(data=data, status=202)
    assert list(manager.tasks[response["id"]].attachments) == ["one.txt"]
    deadline = time.monotonic() + 3
    while True:
        state = call("/tasks/" + response["id"])
        if state["status"] not in ("queued", "running", "waiting_input"):
            break
        assert time.monotonic() < deadline, state
        time.sleep(0.01)
    assert state["status"] == "done", state
    calls = manager.engine.calls
    assert calls[0][0] == "router" and "sample text" in calls[0][2]
    assert any(
        role == "worker" and "sample text" in prompt for role, _, prompt in calls
    )
    assert calls[-1][0] == "router"


def test_shutdown_closes_submission_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "HOME", tmp_path)
    manager = Manager([tmp_path], engine=ScriptedEngine(), policy=Policy())
    server = api.start(manager, port=0)
    try:
        server.shutdown()
        with pytest.raises(RuntimeError):
            server.submit(str(tmp_path), "late request", True)
        assert not manager.tasks and not server.keyfile.exists()
    finally:
        server.server_close()
        manager.close()

"""Real loopback requests with a disposable token and no model downloads."""

import json
from http.client import HTTPConnection

import pytest

from mananbot import api
from mananbot.agent import Manager


class Echo:
    def __init__(self):
        self.stats = {}

    def chat(self, role, prompt, **kwargs):
        return prompt

    def idle(self):
        pass

    def close(self):
        pass


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "HOME", tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    manager = Manager([project], engine=Echo())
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


def test_read_only_chat(local):
    call, manager, _ = local
    model = call("/v1/models")["data"][0]["id"]
    chat = "/v1/chat/completions"
    data = {"model": model, "messages": [{"role": "user", "content": "Hi!"}]}
    call(chat, data | {"stream": True}, status=400)
    call(chat, data | {"tools": [{}]}, status=400)
    result = call(chat, data)
    assert result["choices"][0]["message"] == {
        "role": "assistant",
        "content": "user: Hi!",
    }
    task = next(iter(manager.tasks.values()))
    assert task.read_only and not task.memory
    call("/tasks/" + task.id, status=404)

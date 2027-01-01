import threading
from pathlib import Path

from mananbot import runtime


class Process:
    def __init__(self):
        self.killed = threading.Event()

    def poll(self):
        return 1 if self.killed.is_set() else None

    def kill(self):
        self.killed.set()

    def wait(self, timeout=None):
        return 1


def test_same_weights_are_reused_across_roles(monkeypatch):
    engine = runtime.Engine()
    process = Process()
    weights = Path("worker.gguf")
    engine.proc = process
    engine.ident = (weights, None, "balanced")
    monkeypatch.setattr(runtime, "current", lambda role: weights)
    try:
        engine.load("coder")
        assert engine.proc is process
        assert engine.role == "coder"
    finally:
        engine.close()


def test_cancel_interrupts_blocked_stream_and_stops_model():
    engine = runtime.Engine()
    process = Process()
    cancel = threading.Event()
    posted = threading.Event()
    outcome = []
    engine.proc = process
    engine.url = "http://127.0.0.1:12345"
    engine.load = lambda role, cancel=None: None

    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def iter_lines(self, chunk_size):
            while not process.killed.wait(0.01):
                pass
            raise runtime.requests.ConnectionError("inference process stopped")

    def post(url, **kwargs):
        posted.set()
        return Response()

    engine.http.post = post

    def chat():
        try:
            engine.chat("worker", "prompt", cancel=cancel)
        except Exception as exc:
            outcome.append(exc)

    worker = threading.Thread(target=chat)
    worker.start()
    try:
        assert posted.wait(2)
        cancel.set()
        worker.join(2)
        assert not worker.is_alive()
        assert process.killed.is_set()
        assert len(outcome) == 1 and isinstance(outcome[0], InterruptedError)
    finally:
        cancel.set()
        worker.join(2)
        engine.close()

"""Opt-in local API for the editor extension and text-only chat clients."""

import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import HOME


class _LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def shutdown(self):
        # Finish any in-flight submit before closing the queue to API requests.
        with self.lock:
            self.stopping.set()
        super().shutdown()
        try:
            if self.keyfile.read_text(encoding="ascii") == self.token:
                self.keyfile.unlink()
        except (OSError, UnicodeError):
            pass

    def submit(
        self,
        root,
        prompt,
        read_only,
        *,
        attachments=(),
        expose=True,
        max_steps=10,
        seconds=0,
        token_budget=80000,
        thinking=0,
    ):
        if not isinstance(prompt, str) or type(read_only) is not bool:
            raise ValueError
        prompt.encode("utf-8")
        if not isinstance(root, str) or root.replace("\\", "/").startswith("//"):
            raise PermissionError
        # Authorize before any filesystem operation, including path resolution.
        path = Path(root)
        if not path.is_absolute() or path not in self.manager.roots:
            raise PermissionError
        if path.resolve(strict=True) != path:
            raise PermissionError
        with self.lock:
            if self.stopping.is_set():
                raise RuntimeError
            task = self.manager.submit(
                path,
                prompt,
                read_only,
                attachments=attachments,
                max_steps=max_steps,
                seconds=seconds,
                token_budget=token_budget,
                thinking=thinking,
            )
            if expose:
                self.ids.intersection_update(self.manager.tasks.copy())
                self.ids.add(task.id)
            return task


class _Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass  # Do not persist prompts, request paths or tokens.

    def reply(self, status, data):
        if isinstance(data, str):
            data = {"error": {"message": data}}
        encoded = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(encoded)

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,6}", sizes[0]):
            raise ValueError
        n = int(sizes[0])
        if not 0 < n <= 256 * 1024:
            raise ValueError
        raw = self.rfile.read(n)
        if len(raw) != n:
            raise ValueError
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise TypeError
        return data

    def do_GET(self):
        try:
            self.dispatch()
        except (ConnectionError, TimeoutError):
            return
        except (PermissionError, FileNotFoundError):
            self.reply(
                403, "Choose an authorized local project and accessible project files."
            )
        except (TypeError, ValueError, RecursionError):
            self.reply(400, "Invalid request.")
        except RuntimeError:
            self.reply(503, "Service unavailable or queue full.")
        except OSError:
            self.reply(500, "Local request failed.")

    do_POST = do_GET

    def dispatch(self):
        s = self.server
        port = s.server_port
        hosts = self.headers.get_all("Host", [])
        if hosts not in ([f"127.0.0.1:{port}"], [f"localhost:{port}"]) or any(
            h in self.headers for h in ("Origin", "Sec-Fetch-Site", "Transfer-Encoding")
        ):
            return self.reply(403, "Local clients only.")
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1 or not secrets.compare_digest(
            auth[0].encode("latin-1"), ("Bearer " + s.token).encode("ascii")
        ):
            return self.reply(401, "Authorization required.")
        if s.stopping.is_set():
            raise RuntimeError
        post = self.command == "POST"
        body = self.body() if post else {}
        if post and self.path == "/tasks":
            if body.keys() - {
                "root",
                "prompt",
                "read_only",
                "attachments",
                "max_steps",
                "seconds",
                "token_budget",
                "thinking",
            }:
                raise ValueError
            attachments = body.get("attachments", [])
            if not isinstance(attachments, list) or any(
                not isinstance(a, str) for a in attachments
            ):
                raise ValueError
            if type(body.get("token_budget", 80000)) is not int:
                raise ValueError
            if attachments and body.get("read_only"):
                return self.reply(400, "Text-only requests cannot include attachments.")
            task = s.submit(
                body.get("root"),
                body.get("prompt"),
                body.get("read_only", False),
                attachments=tuple(attachments),
                max_steps=body.get("max_steps", 10),
                seconds=body.get("seconds", 0),
                token_budget=body.get("token_budget", 80000),
                thinking=body.get("thinking", 0),
            )
            return self.reply(202, {"id": task.id, "read_only": task.read_only})
        if post and self.path == "/v1/chat/completions":
            return self.completion(body)
        if not post and self.path == "/v1/models":
            model = {
                "id": "mananbot",
                "object": "model",
                "created": 0,
                "owned_by": "local",
            }
            return self.reply(200, {"object": "list", "data": [model]})
        match = re.fullmatch(r"/tasks/([\w-]{1,128})(/cancel)?", self.path)
        if match and bool(match[2]) == post:
            with s.lock:
                task = s.manager.tasks.get(match[1]) if match[1] in s.ids else None
            if task and task.root in s.manager.roots:
                if post:
                    task.cancel.set()
                return self.reply(200, task.snapshot())
        self.reply(404, "Unknown route or task.")

    def completion(self, body):
        if body.keys() & {"mode", "attachments", "role", "maintenance"}:
            return self.reply(400, "Use the mananbot alias with text-only messages.")
        if body.get("stream", False) is not False or body.get("tools"):
            return self.reply(400, "Use non-streaming text chat without tools.")
        messages = body.get("messages")
        if (
            body.get("model", "mananbot") != "mananbot"
            or not isinstance(messages, list)
            or not messages
        ):
            raise ValueError
        lines = []
        for msg in messages:
            if not isinstance(msg, dict) or msg.get("role") not in (
                "user",
                "assistant",
                "system",
                "developer",
            ):
                raise ValueError
            if "attachments" in msg or not isinstance(msg.get("content"), str):
                raise TypeError
            lines.append(msg["role"] + ": " + msg["content"])
        roots = sorted(self.server.manager.roots.copy())
        if not roots:
            raise PermissionError
        task = self.server.submit(str(roots[0]), "\n".join(lines), True, expose=False)
        deadline = time.monotonic() + 600
        while task.status in ("queued", "running", "waiting_input"):
            if self.server.stopping.wait(0.1) or time.monotonic() >= deadline:
                task.cancel.set()
                return self.reply(504, "Completion stopped or timed out.")
        if task.status != "done":
            return self.reply(503, "Local completion failed or was cancelled.")
        choice = {
            "index": 0,
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": task.result},
        }
        self.reply(
            200,
            {
                "id": "chatcmpl-" + task.id,
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "mananbot",
                "choices": [choice],
            },
        )


def start(manager, *, port=8765):
    """Enable the API until shutdown() and server_close() are called."""
    server = _LocalServer(("127.0.0.1", port), _Handler)
    try:
        server.manager = manager
        server.ids = set()
        server.lock = threading.Lock()
        server.slots = threading.BoundedSemaphore(16)
        server.stopping = threading.Event()
        server.token = secrets.token_urlsafe(32)
        server.keyfile = HOME / "api.token"
        with tempfile.NamedTemporaryFile(
            dir=HOME, suffix=".token", delete=False
        ) as tmp:
            tmp.write(server.token.encode("ascii"))
        try:
            os.replace(tmp.name, server.keyfile)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
        return server
    except Exception:
        server.server_close()
        raise

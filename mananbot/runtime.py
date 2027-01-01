"""One resident llama.cpp process. All inference requests stay on loopback."""

import atexit, base64, io, json, os, secrets, socket, subprocess, threading, time
import requests
from .store import TOOLS, HOME
from .models import current


def url_data(raw, kind):
    return "data:" + kind + ";base64," + base64.b64encode(raw).decode()


def picture(im):
    im = im.convert("RGB")
    im.thumbnail((1280, 1280))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return url_data(buf.getvalue(), "image/png")


class Engine:
    def __init__(self):
        self.role = None
        self.proc = None
        self.job = None
        self.lock = threading.RLock()
        self.stats = {}
        self.last = time.monotonic()
        self.http = requests.Session()
        self.http.trust_env = False
        self.profile = "balanced"
        self.token = secrets.token_hex(32)
        self.http.headers["Authorization"] = "Bearer " + self.token
        atexit.register(self.close)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(timeout=10)
            if self.job:
                self.job.Close()
                self.job = None
            self.proc = self.role = None

    def idle(self, seconds=120):
        if self.lock.acquire(False):
            try:
                if time.monotonic() - self.last > seconds:
                    self.close()
            finally:
                self.lock.release()

    def load(self, role, cancel=None):
        if cancel and cancel.is_set():
            raise InterruptedError()
        weights = current(role)
        proj = (
            current({"vision": "projector", "audio": "audio_projector"}[role])
            if role in ("vision", "audio")
            else None
        )
        ident = (weights, proj, self.profile)
        if self.proc and self.proc.poll() is None and self.ident == ident:
            self.role = role
            return
        self.close()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        self.url = "http://127.0.0.1:" + port
        exe = next((TOOLS / "llama").rglob("llama-server.exe"))
        cmd = [
            str(exe),
            "-m",
            str(weights),
            "--host",
            "127.0.0.1",
            "--port",
            port,
            "--offline",
            "--no-webui",
            "--no-warmup",
            "-np",
            "1",
            "-c",
            "8192",
            "-t",
            str({"quiet": 2, "balanced": 5, "fast": 8}[self.profile]),
            "--reasoning",
            "off",
            "--fit",
            "on",
            "--fit-target",
            "1152"
            if self.profile == "balanced"
            else ("2048" if self.profile == "quiet" else "768"),
        ]
        if proj:
            cmd += ["--mmproj", str(proj)]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("LLAMA_ARG_", "HF_"))
        }
        env.update(
            LLAMA_API_KEY=self.token, LLAMA_ARG_API_KEY=self.token, HF_HUB_OFFLINE="1"
        )
        with (HOME / "engine.log").open("wb") as log:
            self.proc = subprocess.Popen(
                cmd,
                env=env,
                cwd=exe.parent,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        # A killed GUI or CLI must not strand a GPU process.
        import win32job, win32api, win32con

        try:
            self.job = win32job.CreateJobObject(
                None, "mananbot-" + secrets.token_hex(16)
            )
            kind = win32job.JobObjectExtendedLimitInformation
            info = win32job.QueryInformationJobObject(self.job, kind)
            info["BasicLimitInformation"]["LimitFlags"] |= (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(self.job, kind, info)
            child = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                False,
                self.proc.pid,
            )
            try:
                win32job.AssignProcessToJobObject(self.job, child)
            finally:
                child.Close()
        except Exception:
            self.close()
            raise
        self.ident = ident
        for _ in range(600):
            if cancel and cancel.is_set():
                self.close()
                raise InterruptedError()
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"Engine failed to load {role}. See {HOME}/engine.log"
                )
            try:
                if (
                    self.http.get(
                        self.url + "/health", timeout=1, allow_redirects=False
                    ).status_code
                    == 200
                ):
                    self.role = role
                    return
            except requests.RequestException:
                pass
            time.sleep(0.2)
        self.close()
        raise TimeoutError("Model load timed out")

    def chat(
        self,
        role,
        prompt,
        system="You are mananbot, a concise local development assistant.",
        limit=1024,
        structured=False,
        images=(),
        audio=None,
        cancel=None,
    ):
        with self.lock:
            self.load(role, cancel)
            if cancel and cancel.is_set():
                raise InterruptedError()
            content = [dict(type="text", text=prompt)]
            for image in images:
                content.append(
                    dict(type="image_url", image_url={"url": picture(image)})
                )
            if audio:
                content.append(
                    dict(
                        type="input_audio",
                        input_audio=dict(
                            data=base64.b64encode(audio).decode(), format="wav"
                        ),
                    )
                )
            body = dict(
                messages=[
                    dict(role="system", content=system),
                    dict(role="user", content=content if images or audio else prompt),
                ],
                temperature=0.16,
                max_tokens=limit,
                stream=True,
                stream_options={"include_usage": True},
            )
            if structured:
                body["seed"] = 42
                body["response_format"] = {"type": "json_object"}
                if isinstance(structured, dict):
                    body["response_format"]["schema"] = structured
            parts = []
            finished = threading.Event()
            process = self.proc

            def interrupt_on_cancel():
                while not finished.is_set():
                    if cancel.wait(0.05):
                        if process and process.poll() is None:
                            try:
                                process.kill()
                            except ProcessLookupError:
                                pass
                        return

            watcher = None
            if cancel is not None and process is not None:
                watcher = threading.Thread(target=interrupt_on_cancel, daemon=True)
                watcher.start()
            try:
                with self.http.post(
                    self.url + "/v1/chat/completions",
                    json=body,
                    stream=True,
                    timeout=(5, 180),
                    allow_redirects=False,
                ) as r:
                    if r.status_code != 200:
                        raise RuntimeError(r.text[:500])
                    for line in r.iter_lines(chunk_size=256):
                        if cancel and cancel.is_set():
                            raise InterruptedError()
                        if not line.startswith(b"data: ") or line.endswith(b"[DONE]"):
                            continue
                        obj = json.loads(line[6:])
                        if "error" in obj:
                            raise RuntimeError(str(obj["error"])[:300])
                        if obj.get("usage"):
                            self.stats = obj["usage"]
                        if obj.get("timings"):
                            self.stats["tps"] = round(
                                obj["timings"].get("predicted_per_second", 0), 1
                            )
                        if obj.get("choices"):
                            parts.append(
                                obj["choices"][0]["delta"].get("content") or ""
                            )
            except requests.RequestException:
                if cancel and cancel.is_set():
                    raise InterruptedError() from None
                raise
            finally:
                finished.set()
                if watcher:
                    watcher.join(timeout=0.2)
            self.last = time.monotonic()
            return "".join(parts)

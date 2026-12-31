"""Project isolation, local retrieval and recoverable writes."""

import difflib, hashlib, json, os, re, subprocess, threading, time, uuid
from pathlib import Path
import win32crypt
from .store import HOME

SKIP = {
    ".git",
    ".tools",
    ".mananbot",
    ".venv",
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".env",
    "node_modules",
    "__pycache__",
    ".idea",
    ".vscode",
    "target",
    "dist",
    "build",
    ".pytest_cache",
}
GUARD = threading.RLock()


def denied(name):
    n = name.lower()
    return (
        n in SKIP
        or n.startswith((".env", "id_rsa", "id_ed25519"))
        or n.endswith((".pem", ".kdbx", ".pfx", ".key", ".token", ".p12"))
        or n in ("credentials", "credentials.json", "secrets.json", ".npmrc", ".netrc")
    )


def safe(root, name, *, allow_build=False):
    def blocked(part):
        return denied(part) and not (
            allow_build and part.casefold() in {"build", "dist"}
        )

    if (
        not isinstance(name, str)
        or not name
        or "/" == name[:1]
        or ":" in name
        or "\\" == name[:1]
        or "\0" in name
    ):
        raise ValueError("Expected a relative local path")
    parts = Path(name).parts
    p = root
    for part in parts:
        if (
            part == ".."
            or part.rstrip(" .") != part
            or blocked(part)
            or Path(part).is_reserved()
        ):
            raise PermissionError("Private or invalid path")
        p = p / part
        if p.is_symlink() or p.is_junction():
            raise PermissionError("No linked paths")
    if not p.resolve().is_relative_to(root) or any(
        blocked(part) for part in p.resolve().relative_to(root).parts
    ):
        raise PermissionError("Outside project")
    return p


def protect(raw):
    return win32crypt.CryptProtectData(raw, None, None, None, None, 1)


def decrypt(raw):
    return win32crypt.CryptUnprotectData(raw, None, None, None, 1)[1]


def profile():
    # DPAPI-protected files stay separate across Windows installations.
    import win32security, win32api

    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
    )
    sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    folder = HOME / "profiles" / win32security.ConvertSidToStringSid(sid)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def state(root):
    p = (
        profile()
        / "projects"
        / hashlib.sha256(str(root).casefold().encode()).hexdigest()
    )
    p.mkdir(exist_ok=True, parents=True)
    return p


def memory(root, add=None, clear=False):
    file = state(root) / "history.bin"
    with GUARD:
        if clear:
            file.unlink(missing_ok=True)
            file.with_name("symbols.bin").unlink(missing_ok=True)
        data = json.loads(decrypt(file.read_bytes())) if file.is_file() else []
        if add:
            data.append(add)
            tmp = file.with_suffix(".tmp")
            tmp.write_bytes(protect(json.dumps(data[-100:]).encode()))
            tmp.replace(file)
        return data


def rank(root, query):
    words = set(re.findall(r"[\w-]{3,}", query.lower()))
    pairs = memory(root)
    hits = sorted(
        enumerate(pairs),
        key=lambda p: (
            len(words & set(re.findall(r"[\w-]{3,}", str(p[1]).lower()))),
            p[0],
        ),
        reverse=True,
    )
    return "\n".join(str(p)[:700] for _, p in hits[:3])


def listing(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = [
            x
            for x in dirs
            if not denied(x)
            and not (Path(base) / x).is_junction()
            and not (Path(base) / x).is_symlink()
        ]
        for f in files:
            if (
                not denied(f)
                and not (Path(base) / f).is_symlink()
                and not (Path(base) / f).is_junction()
            ):
                yield (Path(base) / f).relative_to(root).as_posix()


def read(root, path, start=1, count=160, *, revisions=None):
    p = safe(root, path)
    if p.stat().st_size > 2_000_000:
        raise ValueError("File too large")
    raw = p.read_bytes()
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").splitlines(True)
    if revisions is not None:
        revisions[p] = hashlib.sha256(raw).digest()
    n = max(0, int(start) - 1)
    return "".join(lines[n : n + min(int(count), 300)])[:8000]


def search(root, query="", names=False):
    out = []
    for i, path in enumerate(listing(root)):
        if i >= 15000:
            break
        if names:
            if query.lower() in path.lower():
                out.append(path)
        else:
            p = root / path
            if p.stat().st_size > 500000:
                continue
            try:
                lines = p.read_text(encoding="utf8").splitlines()
            except (OSError, UnicodeError):
                continue
            for n, line in enumerate(lines):
                if query.lower() in line.lower():
                    out.append(f"{path}:{n + 1}: {line[:200]}")
                    if len(out) >= 60:
                        break
        if len(out) >= (200 if names else 60):
            break
    return "\n".join(out)[:6500]


def replace(root, path, content, approve, old=None, *, revisions=None, append=False):
    p = safe(root, path)
    if p.exists() and p.stat().st_size > 2_000_000:
        raise ValueError("File too large")
    before = p.read_bytes() if p.exists() else None
    if old is None and not append and before is not None:
        raise FileExistsError(
            f"{path} exists. Read it first. Use edit or append to change it."
        )
    if old is not None or append:
        if before is None:
            raise FileNotFoundError("File missing. Use write to create it.")
        if (
            revisions is not None
            and revisions.get(p) != hashlib.sha256(before).digest()
        ):
            raise ValueError(f"Read the latest {path} before making an edit or append.")
    original = (before or b"").decode()
    if not isinstance(content, str) or (old is not None and not isinstance(old, str)):
        raise TypeError("Provide text for content and old.")
    if "\r\n" in original and "\n" not in original.replace("\r\n", ""):
        content = content.replace("\r\n", "\n").replace("\n", "\r\n")
        if old is not None:
            old = old.replace("\r\n", "\n").replace("\n", "\r\n")
    if append:
        if not content or content.strip() in original:
            raise ValueError("Nothing new to append.")
        eol = "\r\n" if "\r\n" in original else "\n"
        content = (
            original
            + ("" if not original or original.endswith("\n") else eol)
            + content
        )
    if old is not None:
        if not old or original.count(old) != 1:
            raise ValueError("Exact old text must occur once")
        content = original.replace(old, content)
    if original.startswith("\ufeff") and not content.startswith("\ufeff"):
        content = "\ufeff" + content
    from .access import validate_change

    validate_change(p, content)
    after = content.encode()
    if len(after) > 2_000_000:
        raise ValueError("File too large")
    if before == after:
        return "Already identical"
    diff = "".join(
        difflib.unified_diff(
            original.splitlines(True),
            content.splitlines(True),
            "old/" + path,
            "new/" + path,
        )
    )
    approve("Apply file change", path + "\n" + diff)
    with GUARD:
        if safe(root, path) != p or (p.read_bytes() if p.exists() else None) != before:
            raise RuntimeError("File changed during review")
        key = uuid.uuid4().hex
        meta = [
            path,
            original if before is not None else None,
            hashlib.sha256(after).hexdigest(),
        ]
        (state(root) / (key + ".undo")).write_bytes(protect(json.dumps(meta).encode()))
        p.parent.mkdir(exist_ok=True, parents=True)
        tmp = p.with_name("." + key)
        with tmp.open("xb") as stream:
            stream.write(after)
        if before is None:
            tmp.rename(
                p
            )  # Windows rename refuses to overwrite a file created during review.
        else:
            tmp.replace(p)
        if revisions is not None:
            revisions.pop(p, None)
        return "Saved " + path + " | undo " + key


def undo(root, key):
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid checkpoint")
    with GUARD:
        src = state(root) / (key + ".undo")
        path, original, expected = json.loads(decrypt(src.read_bytes()))
        p = safe(root, path)
        if hashlib.sha256(p.read_bytes()).hexdigest() != expected:
            raise RuntimeError("Refusing to overwrite newer edits")
        if original is None:
            p.unlink()
        else:
            p.write_bytes(original.encode())
        src.unlink()
        return path


def shell(root, command, cancel, timeout=120):
    """Only after separate, explicit consent. This is not a sandbox."""
    import tempfile

    exe = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(
            [exe, "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        end = time.monotonic() + timeout
        while p.poll() is None:
            if (
                cancel.wait(0.15)
                or time.monotonic() > end
                or os.fstat(out.fileno()).st_size > 8_000_000
            ):
                subprocess.run(
                    [
                        Path(os.environ["SystemRoot"]) / "System32/taskkill.exe",
                        "/T",
                        "/F",
                        "/PID",
                        str(p.pid),
                    ],
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if cancel.is_set():
                    raise InterruptedError()
                raise TimeoutError("Command exceeded time or output limit")
        out.seek(max(0, out.tell() - 6000))
        return (
            "Exit " + str(p.returncode) + "\n" + out.read(6000).decode(errors="replace")
        )

"""Portable, project-scoped memory. Only undo records use the old profile layout."""

from contextlib import contextmanager
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import zlib

from . import workspace as ws
from .store import ROOT

LIMIT = 64 * 1024 * 1024
MAGIC = b"mananbot-memory-v1\n"


class Locked(ValueError):
    pass


def encode(data, secret):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = secret or secrets.token_bytes(32)
    nonce = secrets.token_bytes(12)
    wrapped = ws.protect(key)
    return (
        MAGIC
        + len(wrapped).to_bytes(4)
        + wrapped
        + nonce
        + AESGCM(key).encrypt(nonce, pack(data), MAGIC)
    )


def decode(raw, code=None):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not raw.startswith(MAGIC):
        raise ValueError("Unrecognized memory file. It was left untouched.")
    pos = len(MAGIC)
    size = int.from_bytes(raw[pos : pos + 4])
    end = pos + 4 + size
    if not 1 <= size <= 16384 or end + 28 >= len(raw):
        raise ValueError("Incomplete memory file")
    try:
        key = (
            ws.decrypt(raw[pos + 4 : end])
            if code is None
            else base64.urlsafe_b64decode(code.strip().encode("ascii") + b"===")
        )
        if len(key) != 32:
            raise ValueError("Invalid key length")
    except Exception as exc:
        raise Locked(
            "Enter the memory transfer key from the original installation."
        ) from exc
    try:
        blob = AESGCM(key).decrypt(raw[end : end + 12], raw[end + 12 :], MAGIC)
    except InvalidTag:
        raise Locked(
            "Wrong memory transfer key or damaged file. File unchanged."
        ) from None
    return unpack(blob), key


def transfer_key():
    with guard():
        raw = read_bytes()
        if raw is None:
            raise ValueError("No saved memory yet.")
        key = decode(raw)[1]
        return base64.urlsafe_b64encode(key).decode().rstrip("=")


def unlock(code):
    with guard():
        raw = read_bytes()
        if raw is None:
            raise ValueError("No memory to unlock")
        data, key = decode(raw, code)
        out = encode(data, key)
        if decode(out)[0] != data:
            raise RuntimeError("Cannot unlock on this PC")
        save(out)


def location():
    return ws.HOME / "memory.mbot"


def identifier(root):
    if root == ROOT:
        return "installation"
    return hashlib.sha256(str(root).casefold().encode()).hexdigest()


def blank(root=None):
    return dict(path=str(root) if root else "", enabled=False, history=[], symbols={})


def project(data, root):
    return data.setdefault(identifier(root), blank(root))


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid memory file")
    for key, entry in data.items():
        if not re.fullmatch("installation|[a-f0-9]{64}", key) or type(entry) != dict:
            raise ValueError("Invalid project identity")
        if (
            set(entry) != set(blank())
            or type(entry["enabled"]) is not bool
            or type(entry["path"]) is not str
            or type(entry["symbols"]) is not dict
            or type(entry["history"]) is not list
            or any(type(x) != dict for x in entry["history"])
        ):
            raise ValueError("Invalid project memory")
    return data


def pack(data):
    raw = json.dumps(validate(data), separators=(",", ":")).encode()
    if len(raw) > LIMIT:
        raise ValueError("Memory exceeds 64 MiB. Clear unused project history.")
    return zlib.compress(raw, 3)


def unpack(blob):
    stream = zlib.decompressobj()
    raw = stream.decompress(blob, LIMIT + 1)
    if len(raw) > LIMIT or not stream.eof or stream.unused_data:
        raise ValueError("Invalid memory size")
    return validate(json.loads(raw))


@contextmanager
def guard():
    # One writer across the GUI and CLI with no permanent lock or journal files.
    import win32event, win32api

    with ws.GUARD:
        suffix = hashlib.sha256(str(location()).casefold().encode()).hexdigest()
        handle = win32event.CreateMutex(None, False, "Local\\mananbot-memory-" + suffix)
        try:
            if win32event.WaitForSingleObject(handle, 10000) not in (0, 128):
                raise TimeoutError("Memory is busy. Try again.")
            try:
                yield
            finally:
                win32event.ReleaseMutex(handle)
        finally:
            win32api.CloseHandle(handle)


def read_bytes():
    f = location()
    if f.is_symlink() or f.is_junction():
        raise PermissionError("Use a regular memory file")
    if not f.exists():
        return None
    if not f.is_file() or f.stat().st_size > 2 * LIMIT or f.stat().st_nlink != 1:
        raise ValueError("Unsupported memory file")
    return f.read_bytes()


def save(raw):
    dest = location()
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(
        dir=dest.parent, suffix=".mbot.tmp", delete=False
    ) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        name.replace(dest)
    finally:
        name.unlink(missing_ok=True)


@contextmanager
def store(write=False):
    with guard():
        raw = read_bytes()
        data, secret = decode(raw) if raw is not None else ({}, None)
        yield data
        if write:
            if read_bytes() != raw:
                raise RuntimeError("Memory changed during update")
            if data:
                save(encode(data, secret))
            elif raw is not None:
                location().unlink()


def enabled():
    with store() as data:
        return {
            ROOT if k == "installation" else Path(v["path"])
            for k, v in data.items()
            if v["enabled"]
            and v["path"]
            and (k == "installation" or k == identifier(Path(v["path"])))
        }


def opt_in(root, value):
    with store(write=True) as data:
        if value:
            project(data, root)["enabled"] = True
        elif identifier(root) in data:
            data[identifier(root)]["enabled"] = False


def history(root, add=None, clear=False):
    with store(write=clear or add is not None) as data:
        key = identifier(root)
        if clear:
            old = data.pop(key, None)
            if old and old["enabled"]:
                project(data, root)["enabled"] = True
        if add is not None:
            entry = project(data, root)
            entry["history"] = (entry["history"] + [add])[-100:]
        return data.get(key, blank())["history"]


def symbols(root, index=None):
    with store(write=index is not None) as data:
        if index is not None:
            project(data, root)["symbols"] = index
        return data.get(identifier(root), blank())["symbols"]


def catalog():
    with store() as data:
        return {
            k: dict(path=v["path"], enabled=v["enabled"], entries=len(v["history"]))
            for k, v in data.items()
        }


def relink(key, root):
    with store(write=True) as data:
        if key not in data:
            raise ValueError("Unknown project identity")
        target = identifier(root)
        if key == target:
            return
        if target in data:
            raise ValueError("The destination already has project memory")
        entry = data.pop(key)
        entry["path"] = str(root)
        entry["symbols"] = {}
        data[target] = entry


def migrate():
    """Explicit one-time conversion. Never scan old files after a memory reset."""
    with guard():
        if read_bytes() is not None:
            raise FileExistsError("Existing memory will not be overwritten")
        old = ws.profile()
        paths = old / "memory-projects.bin"
        files = {}
        data = {}
        linked = {}

        def get(path):
            if path.is_symlink() or path.is_junction():
                raise PermissionError("Linked legacy memory")
            files[path] = path.read_bytes()
            return json.loads(ws.decrypt(files[path]))

        if paths.exists():
            for name in get(paths):
                root = Path(name)
                linked[hashlib.sha256(str(root).casefold().encode()).hexdigest()] = (
                    identifier(root)
                )
                project(data, root)["enabled"] = True
        for path in (old / "projects").glob("*/*.bin"):
            if path.name not in ("history.bin", "symbols.bin"):
                continue
            legacy = path.parent.name
            key = linked.get(legacy, legacy)
            entry = data.setdefault(key, blank())
            entry["history" if path.name == "history.bin" else "symbols"] = get(path)
        if not files:
            return 0
        raw = encode(data, None)
        if decode(raw)[0] != data:
            raise RuntimeError("Conversion failed")
        save(raw)
        if decode(read_bytes())[0] != data:
            raise RuntimeError("Saved memory did not verify")
        if any(path.read_bytes() != before for path, before in files.items()):
            raise RuntimeError("Legacy files changed. Originals were kept.")
        for path in files:
            path.unlink()
        return len(data)

"""Per-user role bindings with immutable content-addressed versions."""

import json, re, time, shutil
from pathlib import Path
from .store import HOME, ROOT, CACHE, fetch, resolve, digest, get, reserve

PINNED = json.loads((ROOT / "models.json").read_text())
DEFAULTS = {k: v for k, v in PINNED.items() if "repo" in v}
CONFIG = HOME / "roles.json"


def registry():
    if CONFIG.exists():
        data = json.loads(CONFIG.read_text())
        for name, entry in DEFAULTS.items():
            data["models"].setdefault(name, entry)
            data["roles"].setdefault(name, [name])
        return data
    return {"models": DEFAULTS.copy(), "roles": {k: [k] for k in DEFAULTS}}


def save(data):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(CONFIG)


def path(entry):
    if not re.fullmatch(r"[a-f0-9]{64}", entry["sha"]):
        raise ValueError("Invalid model digest")
    suffix = Path(entry["file"]).suffix.lower()
    return CACHE / (entry["sha"] + suffix)


def compatible(role, entry):
    f = entry["file"].lower()
    if path(entry).suffix != path(DEFAULTS[role]).suffix:
        return False
    if ("projector" in role) != ("mmproj" in f):
        return False
    if role in ("projector", "vision", "audio", "audio_projector"):
        for k, known in DEFAULTS.items():
            if known["sha"] == entry["sha"] and k != role:
                return False
    return True


def current(role):
    d = registry()
    e = d["models"][d["roles"][role][-1]]
    f = path(e)
    if not f.is_file() or f.stat().st_size != e["size"]:
        raise FileNotFoundError(
            f"{role} unavailable. Run mananbot models install {role}"
        )
    return f


def assign(role, name):
    d = registry()
    entry = d["models"][name]
    if not compatible(role, entry):
        raise ValueError("Incompatible format")
    f = path(entry)
    if not f.is_file() or f.stat().st_size != entry["size"]:
        raise FileNotFoundError(name)
    if d["roles"][role][-1] == name:
        return
    d["roles"][role].append(name)
    save(d)


def command(action, *args):
    d = registry()
    models = d["models"]
    if action == "list":
        for key, e in models.items():
            roles = ",".join(k for k, n in d["roles"].items() if n[-1] == key)
            print(
                key,
                roles,
                round(e["size"] / 1e9, 2),
                "GB",
                e["file"],
                "ready" if path(e).is_file() else "missing",
            )
    elif action == "search":
        import urllib.parse

        for item in get(
            "https://huggingface.co/api/models?limit=100&sort=downloads&search="
            + urllib.parse.quote(" ".join(args))
        ):
            if re.search("uncensored|abliterated", item["id"], re.I):
                print(item["id"])
    elif action == "assign":
        assign(*args)
    elif action == "rollback":
        stack = d["roles"][args[0]]
        if len(stack) < 2:
            raise ValueError("No previous version")
        stack.pop()
        save(d)
    elif action in ("install", "import", "update"):
        if action == "install" and len(args) == 1:
            entry = models[args[0]]
            if "repo" not in entry:
                raise ValueError("Local import. Re-import its source file.")
            return fetch(entry)
        if action == "update":
            (role,) = args
            old = models[d["roles"][role][-1]]
            if "repo" not in old:
                raise ValueError(
                    "Install a new local file with models import and assign it."
                )
            e = resolve(old["repo"], old["file"])
            if e["sha"] == old["sha"]:
                return print("Current")
            name = role + "-" + e["sha"][:10]
            if name in models and models[name] == e:
                fetch(e)
                return assign(role, name)
        elif action == "import":
            name, local = args
            f = Path(local).resolve(strict=True)
            if f.suffix not in (".gguf", ".safetensors"):
                raise ValueError("Unsupported weights")
            e = dict(local=str(f), size=f.stat().st_size, sha=digest(f), file=f.name)
        else:
            name, repo, file = args
            e = resolve(repo, file)
        if name in models or not re.fullmatch("[a-zA-Z0-9_.-]+", name):
            raise ValueError("Pick a unique simple alias")
        if path(e).suffix not in (".gguf", ".safetensors"):
            raise ValueError("Unsupported weights")
        if "local" not in e:
            fetch(e)
        else:
            src = Path(e.pop("local"))
            dest = path(e)
            if not dest.exists():
                reserve(dest, e["size"])
                temp = dest.with_suffix(".importing")
                shutil.copyfile(src, temp)
                if digest(temp) != e["sha"]:
                    raise ValueError("Source changed during import")
                temp.replace(dest)
            elif digest(dest) != e["sha"]:
                raise ValueError("Damaged model in cache")
        models[name] = e
        save(d)
        if action == "update":
            assign(role, name)
    elif action == "remove":
        (name,) = args
        if any(name in h for h in d["roles"].values()):
            raise ValueError("In use or kept for rollback")
        e = models.pop(name)
        save(d)
        if "local" not in e and not any(path(v) == path(e) for v in models.values()):
            path(e).unlink(missing_ok=True)
    elif action == "verify":
        for k, e in models.items():
            print(
                k,
                "ok"
                if path(e).is_file() and digest(path(e)) == e["sha"]
                else "missing or damaged",
            )
    elif action == "benchmark":
        from .runtime import Engine

        with Engine() as engine:
            start = time.monotonic()
            engine.chat(
                args[0], "Write a Python function to add two integers.", limit=100
            )
            print(
                engine.stats,
                round(time.monotonic() - start, 2),
                "seconds including load",
            )
    else:
        raise ValueError(
            "list/search/install/import/assign/update/rollback/remove/verify/benchmark"
        )

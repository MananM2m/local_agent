"""Explicit downloads only. Pin weights and binaries by SHA-256."""

from pathlib import Path
import hashlib, shutil, json, time, zipfile
import requests

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / ".mananbot"
CACHE = HOME / "models"
TOOLS = ROOT / ".tools"
CACHE.mkdir(parents=True, exist_ok=True)
LIMIT = 100_000_000_000


def get(url):
    r = requests.get(url, timeout=35)
    r.raise_for_status()
    return r.json()


def resolve(repo, filename):
    if not any(tag in repo.lower() for tag in ("uncensored", "abliterated")):
        raise ValueError("Choose a repository labeled uncensored or abliterated")
    meta = get("https://huggingface.co/api/models/" + repo + "?blobs=true")
    item = next(x for x in meta["siblings"] if x["rfilename"] == filename)
    return dict(
        repo=repo,
        file=filename,
        rev=meta["sha"],
        size=item["size"],
        sha=item["lfs"]["sha256"],
    )


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def reserve(dest, size):
    tmp = dest.with_suffix(".part")
    remaining = max(0, size - (tmp.stat().st_size if tmp.exists() else 0))
    used = sum(
        f.stat().st_size
        for base in (HOME, TOOLS, ROOT / ".venv")
        for f in base.rglob("*")
        if f.is_file()
    )
    if (
        used + remaining > LIMIT
        or shutil.disk_usage(dest.parent).free < remaining + 2_000_000_000
    ):
        raise RuntimeError("Insufficient space or 100 GB cap")


def fetch(entry, dest=None):
    sha, size = entry["sha"], entry["size"]
    dest = dest or CACHE / (sha + Path(entry["file"]).suffix)
    if dest.exists() and dest.stat().st_size == size and digest(dest) == sha:
        return dest
    tmp = dest.with_suffix(".part")
    reserve(dest, size)
    url = entry.get(
        "url"
    ) or "https://huggingface.co/{repo}/resolve/{rev}/{file}".format(**entry)
    for attempt in range(6):
        try:
            start = tmp.stat().st_size if tmp.exists() else 0
            if start < size:
                with requests.get(
                    url,
                    stream=True,
                    headers={"Range": f"bytes={start}-"} if start else {},
                    timeout=90,
                ) as r:
                    r.raise_for_status()
                    with tmp.open("ab" if r.status_code == 206 else "wb") as out:
                        for chunk in r.iter_content(1024 * 1024):
                            out.write(chunk)
                            if out.tell() > size:
                                raise ValueError("Oversized download")
            if tmp.stat().st_size == size and digest(tmp) == sha:
                tmp.replace(dest)
                return dest
            tmp.unlink()
            raise ValueError("SHA256 mismatch")
        except (requests.RequestException, ValueError) as exc:
            print(type(exc).__name__, dest, flush=True)
            if attempt == 5:
                raise
            time.sleep(2**attempt)


def install():
    entries = json.loads((ROOT / "models.json").read_text())
    for name, e in entries.items():
        print(name, flush=True)
        if "url" in e:
            folder = TOOLS / e["folder"]
            folder.mkdir(exist_ok=True, parents=True)
            marker = folder / e["sha"]
            if marker.exists():
                continue
            archive = fetch(e, TOOLS / (name + ".zip"))
            with zipfile.ZipFile(archive) as z:
                z.extractall(folder)
            archive.unlink()
            marker.touch()
        else:
            fetch(e)


if __name__ == "__main__":
    install()

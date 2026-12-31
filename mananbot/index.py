"""Bounded project map for planning and symbol lookups, using no inference."""

from . import memory
import re
import time
from pathlib import Path
from . import workspace as ws

CODE = set(
    ".py .pyi .js .jsx .ts .tsx .mjs .c .h .hpp .ino .cpp .cs .java .kt .go .rs .ps1 .sh .asm .s .v .sv .sql .html .css .lua .rb .php".split()
)
NAME = re.compile(
    r"(?:^|\s)(?:def|class|interface|enum|function|fn|func|struct|module|entity|trait|type|proc|subroutine|fun|table|procedure|view)\s+([\w$]+)|(?:^|\s)(?:void|int|float|double|bool|char|string|static|public|private|async|const|let|var)\s+\**([\w$]+)\s*(?:\(|=)|^(\w+):$",
    re.I,
)
WORDS = re.compile(r"[a-z0-9_]{2,}")
STOP = set(
    "the to in and or on an add of this with for from that make project files file function class code implement create test".split()
)


def symbols(p):
    names = []
    with p.open(encoding="utf-8-sig", errors="replace") as f:
        for num, line in enumerate(f, 1):
            if num > 5000 or len(names) >= 80:
                break
            hit = NAME.search(line[:350].rstrip())
            if hit:
                names.append([next(v for v in hit.groups() if v)[:80], num])
    return names


def outline(root: Path, query="", *, persist=False, cancel=None, limit=3500):
    """Re-use a declaration list only for unchanged files in an opted-in project."""
    prev = memory.symbols(root) if persist else {}
    index = {}
    results = []
    words = set(WORDS.findall(query.lower())) - STOP
    start = time.monotonic()
    for i, rel in enumerate(ws.listing(root)):
        if cancel and cancel.is_set():
            raise InterruptedError()
        if i >= 4000 or time.monotonic() - start > 2.0:
            break
        p = root / rel
        names = []
        if p.suffix.lower() in CODE and len(index) < 1500:
            try:
                s = p.stat()
                if s.st_size <= 500000:
                    key = [s.st_mtime_ns, s.st_size]
                    cached = prev.get(rel)
                    names = (
                        cached[1]
                        if cached and cached[0] == key
                        else symbols(ws.safe(root, rel))
                    )
                    index[rel] = [key, names]
            except OSError:
                continue
        scores = [
            (sum(w in name.lower() for w in words), name, line) for name, line in names
        ]
        scores.sort(key=lambda x: -x[0])
        score = sum(w in rel.lower() for w in words) * 2 + (
            scores[0][0] * 3 if scores else 0
        )
        score += (
            0.5
            if rel.lower()
            in ("readme.md", "pyproject.toml", "package.json", "cargo.toml")
            else 0
        )
        text = ", ".join(f"{name}:{line}" for _, name, line in scores[:8])
        results.append((-score, rel.count("/"), rel + ("  " + text if text else "")))
    if persist and index != prev:
        memory.symbols(root, index)
    return "\n".join(item[2] for item in sorted(results))[:limit]

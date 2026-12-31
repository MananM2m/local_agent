"""Local capability ceilings. Enabling a capability never grants consent."""

import ast
import json
from .store import ROOT
from .routing import Policy


def defaults():
    return dict.fromkeys(
        ("auto_edits", "project_edits", "shell", "devices", "desktop", "media"), True
    )


def validate(data):
    if (
        type(data) is not dict
        or data.keys() != defaults().keys()
        or any(type(v) is not bool for v in data.values())
    ):
        raise ValueError(
            "permissions.json must contain exactly these booleans: "
            + ", ".join(defaults())
        )
    return data


def load():
    return validate(
        json.loads((ROOT / "permissions.json").read_text(encoding="utf-8-sig"))
    )


def validate_change(path, content):
    if not path.is_relative_to(ROOT):
        return
    content = content.removeprefix("\ufeff")
    if path == ROOT / "permissions.json":
        validate(json.loads(content))
    elif path == ROOT / "routing.json":
        Policy.parse(json.loads(content))
    elif path.is_relative_to(ROOT / "mananbot") and path.suffix.lower() == ".py":
        ast.parse(content, filename=str(path))

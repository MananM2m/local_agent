from mananbot import models, store, workspace
import pytest


def test_private_path(tmp_path):
    assert store.HOME == store.ROOT / ".mananbot"
    with pytest.raises(PermissionError):
        workspace.safe(tmp_path, ".mananbot/roles.json")


def test_local_import_survives_relocation(tmp_path, monkeypatch):
    src = tmp_path / "weights.gguf"
    src.write_bytes(b"local test content")
    original = tmp_path / "first"
    original.mkdir()
    monkeypatch.setattr(models, "CONFIG", original / "roles.json")
    monkeypatch.setattr(models, "CACHE", original)
    monkeypatch.setattr(models, "reserve", lambda *args: None)
    models.command("import", "test", str(src))
    models.assign("worker", "test")
    moved = original.rename(tmp_path / "USB folder")
    monkeypatch.setattr(models, "CONFIG", moved / "roles.json")
    monkeypatch.setattr(models, "CACHE", moved)
    src.unlink()
    assert models.current("worker").read_bytes() == b"local test content"
    assert str(tmp_path) not in str(models.registry())

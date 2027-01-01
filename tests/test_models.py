import pytest
from mananbot import models, store


def test_no_projector_as_text():
    assert not models.compatible("worker", models.DEFAULTS["projector"])
    assert not models.compatible("audio_projector", models.DEFAULTS["projector"])
    assert not models.compatible("vision", models.DEFAULTS["audio"])
    assert not models.compatible("image", models.DEFAULTS["worker"])
    assert models.compatible("coder", models.DEFAULTS["worker"])


def test_reject_corrupt_paths():
    with pytest.raises(ValueError):
        models.path({"sha": "../tmp", "file": "tmp.gguf"})


def test_switch_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "CONFIG", tmp_path / "roles.json")
    monkeypatch.setattr(models, "CACHE", tmp_path)
    monkeypatch.setattr(models, "reserve", lambda *a: None)
    for i in (1, 2):
        f = tmp_path / f"import{i}.gguf"
        f.write_bytes(b"test" + bytes([i]))
        models.command("import", f"custom{i}", str(f))
        models.assign("worker", f"custom{i}")
    assert models.current("worker").read_bytes() == b"test\x02"
    models.command("rollback", "worker")
    assert models.current("worker").read_bytes() == b"test\x01"
    models.command("remove", "custom2")
    assert f.exists()


def test_resume(tmp_path, monkeypatch):
    path = tmp_path / "model.gguf"
    path.write_bytes(b"complete")
    sha = store.digest(path)
    path.rename(path.with_suffix(".part"))
    path.with_suffix(".part").write_bytes(b"comp")

    class Response:
        status_code = 206

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, size):
            yield b"lete"

    def mock(url, **options):
        assert options["headers"] == {"Range": "bytes=4-"}
        return Response()

    monkeypatch.setattr(store.requests, "get", mock)
    monkeypatch.setattr(store, "reserve", lambda *a: None)
    store.fetch(dict(sha=sha, size=8, url="https://example.invalid/model"), path)
    assert path.read_bytes() == b"complete"


def test_install_disk_usage_is_cached_per_run(tmp_path, monkeypatch):
    home = tmp_path / "home"
    tools = tmp_path / "tools"
    venv = tmp_path / ".venv"
    for folder in (home, tools, venv):
        folder.mkdir()
    monkeypatch.setattr(store, "HOME", home)
    monkeypatch.setattr(store, "TOOLS", tools)
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (home / "model.gguf").write_bytes(b"model")
    budget = store.DiskUsage()
    assert budget.measure() == 5
    (tools / "engine.exe").write_bytes(b"new")
    assert budget.measure() == 5

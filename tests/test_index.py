from mananbot import index, workspace
import threading, pytest


def test_project_map(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setattr(workspace, "HOME", tmp_path / "private")
    target = root / "engine.py"
    target.write_text("def detect_usb(): pass")
    (root / "a.py").write_text("def other(): pass")
    (root / ".env").write_text("secret")
    assert index.outline(root, "detect_usb").startswith("engine.py  detect_usb:1")
    assert not workspace.HOME.exists()
    result = index.outline(root, "usb", persist=True)
    assert ".env" not in result
    file = workspace.HOME / "memory.mbot"
    assert b"detect_usb" not in file.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(index, "symbols", lambda p: pytest.fail("Unchanged file reread"))
        assert index.outline(root, "usb", persist=True) == result
    target.write_text("fn handle_disconnect() {}")
    assert "handle_disconnect:1" in index.outline(root, persist=True)
    workspace.memory(root, clear=True)
    assert file.exists()
    from mananbot import memory

    assert not memory.symbols(root)
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        index.outline(root, cancel=stop)

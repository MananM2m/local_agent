"""Single-file memory migration, transfer and reset."""

from concurrent.futures import ThreadPoolExecutor
import json
import shutil
import pytest
from mananbot import memory as vault, workspace as ws


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HOME", tmp_path / "A" / ".mananbot")
    monkeypatch.setattr(vault, "ROOT", tmp_path / "A")
    return tmp_path / "A"


def test_one_file_across_installations_and_reset(root, tmp_path, monkeypatch):
    external = tmp_path / "external"
    for p, value in [(root, "local"), (external, "private")]:
        vault.opt_in(p, True)
        ws.memory(p, dict(goal=value, result="ok"))
        vault.symbols(p, {"module.py": [[1, 2], [["add", 2]]]})
    f = vault.location()
    assert [f] == list(f.parent.iterdir())
    assert b"private" not in f.read_bytes()
    target = tmp_path / "B"
    monkeypatch.setattr(vault, "ROOT", target)
    monkeypatch.setattr(ws, "HOME", target / ".mananbot")
    vault.location().parent.mkdir(parents=True)
    shutil.move(f, vault.location())
    assert vault.enabled() == {target, external}
    assert "local" in ws.rank(target, "local") and "private" not in ws.rank(
        target, "private"
    )
    assert "module.py" in vault.symbols(target)
    moved = tmp_path / "C"
    vault.relink(vault.identifier(external), moved)
    assert not ws.memory(external) and ws.memory(moved)[0]["goal"] == "private"
    assert vault.enabled() == {target, moved}
    with pytest.raises(ValueError):
        vault.relink(vault.identifier(moved), target)
    vault.location().unlink()
    assert not vault.catalog() and not vault.enabled() and not ws.memory(moved)
    assert not vault.location().exists()


def test_other_windows_account_and_invalid_key(root, monkeypatch):
    ws.memory(root, dict(goal="old", result="kept"))
    code = vault.transfer_key()
    saved = vault.location().read_bytes()
    protect, decrypt = ws.protect, ws.decrypt

    def other_account(raw):
        if not raw.startswith(b"new account"):
            raise ValueError()
        return decrypt(raw[len(b"new account") :])

    monkeypatch.setattr(ws, "protect", lambda raw: b"new account" + protect(raw))
    monkeypatch.setattr(ws, "decrypt", other_account)
    with pytest.raises(vault.Locked):
        vault.enabled()
    with pytest.raises(vault.Locked):
        ws.memory(root, dict(goal="new"))
    with pytest.raises(vault.Locked):
        vault.unlock("A" * 43)
    assert saved == vault.location().read_bytes()
    vault.unlock(code)
    assert ws.memory(root) == [dict(goal="old", result="kept")]
    assert code == vault.transfer_key()
    vault.location().write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
    with pytest.raises(vault.Locked):
        vault.unlock(code)


def test_migrate_and_delete_no_resurrection(root):
    directory = ws.state(root)
    old = {
        ws.profile() / "memory-projects.bin": [str(root)],
        directory / "history.bin": [{"goal": "previous", "result": "kept"}],
        directory / "symbols.bin": {"read.py": []},
    }
    undo = directory / "demo.undo"
    undo.write_bytes(b"checkpoint")
    for path, data in old.items():
        path.write_bytes(ws.protect(json.dumps(data).encode()))
    assert vault.migrate() == 1
    assert not any(p.exists() for p in old) and undo.read_bytes() == b"checkpoint"
    assert vault.enabled() == {root} and "previous" in ws.rank(root, "previous")
    assert vault.symbols(root) == {"read.py": []}
    with pytest.raises(FileExistsError):
        vault.migrate()
    vault.location().unlink()
    assert not ws.memory(root) and not vault.enabled() and not vault.symbols(root)
    assert vault.migrate() == 0 and not vault.location().exists()


def test_corrupt_file_untouched(root):
    ws.HOME.mkdir(parents=True)
    vault.location().write_bytes(b"broken")
    with pytest.raises(ValueError):
        vault.opt_in(root, True)
    assert vault.location().read_bytes() == b"broken"


def test_concurrent_project_updates(root):
    paths = [root / "one", root / "two"]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda n: ws.memory(paths[n % 2], dict(id=n)), range(24)))
    for i, p in enumerate(paths):
        assert sorted(x["id"] for x in ws.memory(p)) == list(range(i, 24, 2))
    ws.memory(paths[0], clear=True)
    assert not ws.memory(paths[0]) and len(ws.memory(paths[1])) == 12
    with pytest.raises(PermissionError):
        ws.safe(root, "memory.mbot")


def test_custom_passphrase_and_rotation(root, monkeypatch):
    first = "Test phrase one 🤖 and unicode"
    second = "Another test passphrase!"
    ws.memory(root, dict(goal="test project", result="retained"))
    original_code = vault.transfer_key()
    with pytest.raises(ValueError):
        vault.set_passphrase(first, "mistyped")
    assert not vault.has_passphrase()
    vault.set_passphrase(first, first)
    assert vault.has_passphrase()
    assert first.encode() not in vault.location().read_bytes()
    assert ws.memory(root)[0]["result"] == "retained"
    ws.memory(root, dict(goal="added", result="second"))
    with pytest.raises(ValueError):
        vault.transfer_key()
    with pytest.raises(vault.Locked):
        vault.unlock(original_code)
    vault.unlock(first)
    vault.set_passphrase(second, second)
    before = vault.location().read_bytes()
    with pytest.raises(vault.Locked):
        vault.unlock(first)
    assert before == vault.location().read_bytes()
    protect, decrypt = ws.protect, ws.decrypt

    def other(raw):
        if not raw.startswith(b"other"):
            raise ValueError()
        return decrypt(raw[5:])

    monkeypatch.setattr(ws, "protect", lambda raw: b"other" + protect(raw))
    monkeypatch.setattr(ws, "decrypt", other)
    with pytest.raises(vault.Locked):
        vault.catalog()
    vault.unlock(second)
    assert len(ws.memory(root)) == 2
    ws.memory(root, clear=True)
    assert vault.has_passphrase() and not ws.memory(root)


def test_custom_passphrase_before_first_task(root):
    vault.set_passphrase("valid example phrase", "valid example phrase")
    vault.opt_in(root, True)
    assert vault.has_passphrase() and vault.enabled() == {root}
    vault.location().unlink()
    assert not vault.has_passphrase() and not vault.enabled()

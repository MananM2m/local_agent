import json
import os
from pathlib import Path

import pytest

from mananbot import devices


def test_passive_inventory():
    result = devices.inventory()
    assert json.loads(json.dumps(result)) == result
    assert all("kind" in item for item in result)


@pytest.mark.parametrize("name", [
    "../key", r"..\key", r"\\host\share\file", "/root/file", "C:secret",
    "file:stream", "foo.", "foo ", ".git/config", "NUL", "COM1.txt",
])
def test_prohibit_unsafe_paths(name, tmp_path):
    with pytest.raises(ValueError):
        devices._local(tmp_path, name, new=True)


def test_unknown_action(tmp_path):
    with pytest.raises(ValueError):
        devices.run("shell", {"command": "foo"}, tmp_path)


def test_serial_read_does_not_write(tmp_path, monkeypatch):
    import serial
    from unittest.mock import MagicMock
    fake = MagicMock()
    stream = fake.return_value.__enter__.return_value
    stream.read.return_value = b"ok"
    monkeypatch.setattr(devices, "_ports", lambda: [{"port": "COM2"}])
    monkeypatch.setattr(serial, "Serial", fake)
    args = {"port": "COM2", "text": "ping"}
    assert devices.run("serial_read", args, tmp_path) == "ok"
    stream.write.assert_not_called()
    assert devices.run("serial_write", args, tmp_path) == "ok"
    stream.write.assert_called_once_with(b"ping")
    with pytest.raises(ValueError):
        devices.run("serial_write", {"port": "COM3", "text": "data"}, tmp_path)


def test_adb_targets_and_destinations(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(devices, "_exec", lambda *a: log.append(a))
    app = tmp_path / "app.apk"
    app.write_bytes(b"test")
    args = {"path": app.name, "serial": "phone1", "name": "My App.apk"}
    devices.run("adb_install", args, tmp_path)
    assert log[-1][1] == ["-s", "phone1", "install", str(app)]
    devices.run("adb_push", args, tmp_path)
    assert log[-1][1][-1] == "/sdcard/Download/My App.apk"
    for overrides in [{"name": "../escape"}, {"serial": "-s"}, {"serial": "10.0.0.1:5555"}]:
        with pytest.raises(ValueError):
            devices.run("adb_push", args | overrides, tmp_path)
    with pytest.raises(ValueError):
        devices.run("adb_pull", args, tmp_path)
    assert len(log) == 2


def test_document_roundtrip(tmp_path, monkeypatch):
    documents = tmp_path / "documents"
    documents.mkdir()
    monkeypatch.setattr(devices, "_documents", lambda d: documents)
    original = tmp_path / "Kindle.pdf"
    original.write_bytes(b"book")
    args = {"drive": "E:", "path": original.name, "name": "Document.pdf"}
    devices.run("documents_send", args, tmp_path)
    with pytest.raises(ValueError):
        devices.run("documents_send", args, tmp_path)
    devices.run("documents_backup", args | {"path": "Copy.pdf"}, tmp_path)
    assert (tmp_path / "Copy.pdf").read_bytes() == original.read_bytes()


def test_build_separates_flash(tmp_path, monkeypatch):
    log = []

    def record(binary, args, timeout):
        log.append(args)
        assert not (Path(args[-1]) / "sketch.yaml").exists()
        assert (Path(args[-1]) / "Blink.ino").is_file()

    monkeypatch.setattr(devices, "_ports", lambda: [{"port": "COM3"}])
    monkeypatch.setattr(devices, "_exec", record)
    monkeypatch.setattr(devices, "ARDUINO", tmp_path)
    (tmp_path / "data/packages/arduino/hardware/avr").mkdir(parents=True)
    (tmp_path / "sketch.yaml").write_text("default_profile: unsafe")
    (tmp_path / "Blink.ino").write_text("void setup(){} void loop(){}")
    args = {"path": "Blink.ino", "fqbn": "arduino:avr:uno", "port": "COM3"}
    devices.run("compile", args, tmp_path)
    assert "--upload" not in log[-1]
    devices.run("flash", args, tmp_path)
    assert {"--upload", "--verify", "COM3"} <= set(log[-1])
    with pytest.raises(ValueError):
        devices.run("flash", args | {"port": None}, tmp_path)


@pytest.mark.skipif(os.name != "nt" or not (devices.ARDUINO / "data/packages/arduino/hardware/avr").is_dir(),
                    reason="AVR toolchain is optional")
def test_real_avr_build(tmp_path):
    (tmp_path / "Blink.ino").write_text("void setup(){pinMode(13, OUTPUT);} void loop(){}")
    args = {"path": "Blink.ino", "fqbn": "arduino:avr:uno"}
    assert devices.run("compile", args, tmp_path)


def test_esp_flash_address(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "_ports", lambda: [{"port": "COM4"}])
    monkeypatch.setattr(devices, "_exec", lambda binary, args, timeout: args)
    firmware = tmp_path / "update.bin"
    firmware.write_bytes(b"sample")
    args = {"path": firmware.name, "port": "COM4", "address": "0x1000"}
    assert devices.run("esp_flash", args, tmp_path) == [
        "--port", "COM4", "write-flash", "0x1000", str(firmware)
    ]
    with pytest.raises(ValueError):
        devices.run("esp_flash", args | {"address": "0x1"}, tmp_path)

"""Windows USB and serial adapters. The caller must approve device access first."""
from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile

TOOLS = Path(__file__).resolve().parents[1] / ".tools"
ARDUINO = TOOLS / "arduino"
BIN = {
    "esp": TOOLS / "esp" / "esptool-windows-amd64" / "esptool.exe",
    "adb": TOOLS / "platform-tools" / "adb.exe",
    "fastboot": TOOLS / "platform-tools" / "fastboot.exe",
    "arduino": ARDUINO / "arduino-cli.exe",
}
# ADB starts a server that can discover paired devices. Keep even listing gated.
NETWORK_ACTIONS = {"adb_list", "adb_info", "adb_install", "adb_push", "adb_pull"}
WRITE_ACTIONS = {
    "adb_push", "adb_install", "adb_pull", "serial_write", "serial_read",
    "documents_send", "documents_backup", "compile", "flash",
    "esp_info", "esp_flash", "esp_verify",
}
SCHEMA = """inventory, fastboot_list, adb_list take no arguments.
adb_info(serial), adb_install(serial,path to .apk), adb_push(serial,path,name),
adb_pull(serial,path,name) use an authorized Android device. name is one file in /sdcard/Download.
serial_read(port,baud), serial_write(port,baud,text) use COM ports. baud defaults to 115200.
documents_list(drive), documents_send(drive,path,name), documents_backup(drive,path,name)
use a removable drive such as E: and one filename in documents. Backup and pull create a new file.
esp_info(port), esp_flash(port,path,address), esp_verify(port,path,address) use .bin files and an explicit hex address.
compile(path,fqbn), flash(path,fqbn,port) build an Arduino sketch (.ino) for an installed board
such as arduino:avr:uno. Flash also uploads and verifies. All local paths are project-relative."""

# Avoid profile scripts, user-provided shell commands, ADB target overrides and
# implicit Arduino downloads through project profiles.
_CIM = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$rows = @(
    Get-CimInstance Win32_PnPEntity -Filter "PNPDeviceID LIKE 'USB\\%'" |
        Select-Object @{Name='kind';Expression={'usb'}},Name,Status,Service
    Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2' |
        Select-Object @{Name='kind';Expression={'volume'}},DeviceID,VolumeName,FreeSpace
)
ConvertTo-Json -InputObject $rows -Compress
"""


def _exec(binary: Path, args: list[str], timeout: int = 30) -> str:
    if not binary.is_file():
        raise FileNotFoundError(f"Missing {binary.name}. See scripts/install-devices.ps1.")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("ADB_", "ANDROID_", "ARDUINO_"))}
    env.update(ADB_MDNS_AUTO_CONNECT="0", ARDUINO_UPDATER_ENABLE_NOTIFICATION="false",
               ARDUINO_DIRECTORIES_DATA=str(ARDUINO / "data"),
               ARDUINO_DIRECTORIES_USER=str(ARDUINO / "user"),
               ARDUINO_DIRECTORIES_DOWNLOADS=str(ARDUINO / "staging"))
    with tempfile.TemporaryFile() as log:
        result = subprocess.run([str(binary), *args], stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, env=env, cwd=binary.parent,
                                timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if log.tell() > 65536:
            log.seek(-65536, os.SEEK_END)
        else:
            log.seek(0)
        output = log.read(65536).decode("utf-8", "replace").strip()
    if result.returncode:
        raise RuntimeError(f"{binary.name} exited {result.returncode}: {output[-4096:]}")
    return output


def _ports() -> list[dict]:
    from serial.tools import list_ports

    return [{"kind": "serial", "port": p.device, "name": p.description, "vid": p.vid, "pid": p.pid}
            for p in list_ports.comports()]


def inventory() -> list[dict]:
    """Enumerate through Windows and pyserial without opening ports or starting ADB."""
    rows = _ports()
    if os.name == "nt":
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        try:
            rows.extend(json.loads(_exec(shell, ["-NoProfile", "-NonInteractive", "-Command", _CIM], 12)))
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            rows.append({"kind": "error", "name": str(exc)[:300]})
    return rows


def _match(pattern: str, value: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {field}")
    return value


def _port(port: str) -> str:
    _match(r"COM[1-9][0-9]{0,3}", port, "port")
    if not any(p["port"] == port for p in _ports()):
        raise ValueError(f"{port} is not connected")
    return port


def _name(value: str) -> str:
    _match(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,126}", value, "filename")
    if value.endswith((".", " ")) or PureWindowsPath(value).is_reserved():
        raise ValueError("Invalid filename")
    return value


def _local(root: Path, path: str, *, new: bool = False) -> Path:
    # Check syntax before filesystem calls, especially for UNC paths.
    if not isinstance(path, str) or not path or PureWindowsPath(path).anchor:
        raise ValueError("Expected a project-relative file")
    p = root.resolve(strict=True)
    for part in re.split(r"[\\/]", path):
        p = p / _name(part)
        if p.is_symlink() or p.is_junction():
            raise ValueError("Links are not allowed")
    if new:
        if p.exists() or not p.parent.is_dir():
            raise ValueError("Choose a new file in an existing directory")
    elif not p.is_file():
        raise FileNotFoundError(p)
    return p


def _serial(port: str, baud: int = 115200, text: str | None = None) -> str:
    import serial

    if type(baud) is not int or not 300 <= baud <= 4_000_000:
        raise ValueError("Invalid baud rate")
    data = b"" if text is None else text.encode("utf-8")
    if len(data) > 4096:
        raise ValueError("Maximum 4096 bytes")
    with serial.Serial(_port(port), baudrate=baud, timeout=1.5, write_timeout=2) as stream:
        if data:
            stream.write(data)
        return stream.read(4096).decode("utf-8", "replace")


def _documents(drive: str) -> Path:
    _match(r"[D-Z]:", drive, "drive")
    if not any(d.get("kind") == "volume" and d.get("DeviceID") == drive for d in inventory()):
        raise ValueError("Choose a connected removable drive")
    path = Path(drive + "/documents")
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise ValueError("No regular documents folder")
    return path


def _copy(source: Path, destination: Path) -> str:
    with source.open("rb") as reader, destination.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
        return f"Copied {writer.tell()} bytes"


def _build(sketch: Path, fqbn: str, port: str | None = None) -> str:
    _match(r"[a-zA-Z0-9_-]+:[a-zA-Z0-9_-]+:[a-zA-Z0-9_-]+", fqbn, "fqbn")
    if sketch.suffix != ".ino" or not re.fullmatch(r"[A-Za-z_][\w-]*", sketch.stem):
        raise ValueError("Select the main .ino file")
    vendor, architecture, _ = fqbn.split(":")
    if not (ARDUINO / "data/packages" / vendor / "hardware" / architecture).is_dir():
        raise RuntimeError(f"Install board core {vendor}:{architecture} before compiling")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / sketch.stem
        folder.mkdir()
        # Ignore sketch.yaml profiles, command hooks and precompiled objects.
        for file in sketch.parent.iterdir():
            if file.suffix in {".ino", ".h", ".hpp", ".cpp", ".c", ".S"}:
                shutil.copyfile(_local(sketch.parent, file.name), folder / file.name)
        args = ["compile", "--fqbn", fqbn, "--jobs", "2"]
        if port is not None:
            args.extend(["--upload", "--verify", "--port", _port(port), "--protocol", "serial"])
        return _exec(BIN["arduino"], [*args, str(folder)], 300)


def run(action: str, args: dict, root: Path) -> str:
    """Run a fixed action with a separately approved argument mapping."""
    if action == "inventory":
        return json.dumps(inventory())
    if action == "fastboot_list":
        return _exec(BIN["fastboot"], ["devices", "-l"])
    if action == "adb_list":
        return _exec(BIN["adb"], ["devices", "-l"])
    if action in NETWORK_ACTIONS:
        serial = _match(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,126}", args["serial"], "serial")
        cmd = ["-s", serial]
        if action == "adb_info":
            return _exec(BIN["adb"], [*cmd, "shell", "getprop", "ro.product.model"])
        local = _local(root, args["path"], new=action == "adb_pull")
        if action == "adb_install":
            if local.suffix.lower() != ".apk":
                raise ValueError("Expected an APK")
            return _exec(BIN["adb"], [*cmd, "install", str(local)], 180)
        remote = "/sdcard/Download/" + _name(args["name"])
        if action == "adb_push":
            return _exec(BIN["adb"], [*cmd, "push", str(local), remote], 180)
        # Pull to a private temporary folder, requiring one regular file.
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "item"
            _exec(BIN["adb"], [*cmd, "pull", remote, str(stage)], 180)
            return _copy(_local(Path(tmp), stage.name), local)
    if action in {"serial_read", "serial_write"}:
        return _serial(args["port"], args.get("baud", 115200),
                       args["text"] if action == "serial_write" else None)
    if action in {"documents_list", "documents_send", "documents_backup"}:
        directory = _documents(args["drive"])
        if action == "documents_list":
            from itertools import islice
            return json.dumps([p.name for p in islice(directory.iterdir(), 200)])
        backup = action == "documents_backup"
        local = _local(root, args["path"], new=backup)
        remote = _local(directory, _name(args["name"]), new=not backup)
        return _copy(remote, local) if backup else _copy(local, remote)
    if action in {"esp_info", "esp_flash", "esp_verify"}:
        cmd = ["--port", _port(args["port"])]
        if action == "esp_info":
            return _exec(BIN["esp"], [*cmd, "flash-id"])
        firmware = _local(root, args["path"])
        address = _match(r"0x[0-9a-fA-F]{1,8}", args["address"], "flash address")
        if firmware.suffix != ".bin" or int(address, 16) % 4096 or not firmware.stat().st_size:
            raise ValueError("Provide a .bin file and 4 KiB aligned address")
        verb = "write-flash" if action == "esp_flash" else "verify-flash"
        return _exec(BIN["esp"], [*cmd, verb, address, str(firmware)], 300)
    if action in {"compile", "flash"}:
        port = _port(args["port"]) if action == "flash" else None
        return _build(_local(root, args["path"]), args["fqbn"], port)
    raise ValueError("Unsupported device action")

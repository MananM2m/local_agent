# USB devices on Windows

Device access is optional. Run the following from the repository in PowerShell for an online installation. Review the [Android SDK Platform Tools terms](https://developer.android.com/tools/releases/platform-tools), [Arduino CLI release](https://github.com/arduino/arduino-cli/releases/tag/v1.6.1) and [esptool release](https://github.com/espressif/esptool/releases/tag/v5.7.0) first.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts/install-devices.ps1 -WithUno
.venv\Scripts\python.exe -m pytest tests/test_devices.py
```

The installer verifies SHA-256 for the three pinned Windows archives. The optional `-WithUno` step asks Arduino CLI to install Arduino AVR 1.8.6 using its package index. Installations live in `.tools`. No system PATH change is needed. Windows may still need a driver from the board vendor.

## Inspect devices

```powershell
.venv\Scripts\python.exe -c "from mananbot.devices import inventory; print(inventory())"
```

This lists serial ports, USB Plug and Play entries and removable volumes without opening a port or launching ADB. Output can identify your hardware. Keep it local.

## Approved operations

Each row shows an action and the arguments it expects. Device actions must be individually approved by the caller. Direct Python calls to `devices.run(action, args, root)` execute immediately. Use a trusted project folder for `root`.

| Action | Example arguments | Behavior |
|---|---|---|
| `serial_read` | `{"port":"COM4","baud":115200}` | Read up to 4 KiB in 1.5 seconds. Opening a port can reset the board. |
| `serial_write` | `{"port":"COM4","text":"STATUS\n"}` | Write UTF-8, then read a response. |
| `compile` | `{"path":"Blink/Blink.ino","fqbn":"arduino:avr:uno"}` | Build the sketch without flashing. |
| `flash` | Same as compile plus `"port":"COM4"` | Recompile, upload and verify. This replaces the running program. |
| `esp_info` | `{"port":"COM4"}` | Ask esptool to identify the flash chip. This may reset the device. |
| `esp_verify`, `esp_flash` | `port`, `path` to a .bin and a hex `address` | Verify existing contents or write an image at a sector-aligned address. Use the exact flash map supplied with that build. |
| `adb_list`, `fastboot_list` | `{}` | List Android devices in the corresponding mode. |
| `adb_info` | `{"serial":"DEVICE123"}` | Read the device model. |
| `adb_install` | `{"serial":"DEVICE123","path":"build/debug.apk"}` | Install a trusted APK on an authorized device. |
| `adb_push`, `adb_pull` | `{"serial":"DEVICE123","path":"sample.txt","name":"item.txt"}` | Transfer one file to or from Android's Download folder. Push can replace an existing file. |
| `documents_list` | `{"drive":"E:"}` | Show up to 200 entries in the documents folder on removable storage. |
| `documents_send`, `documents_backup` | `{"drive":"E:","path":"sample.pdf","name":"Book.pdf"}` | Copy one file to or from a Kindle-style removable volume without replacing existing files. |

### Boundaries

- Use trusted boards, tools and sketches. A compiler can read files beyond the project through include directives. Arduino compilation uses adjacent source files and ignores project profiles and nested source folders. Boards other than AVR require their own installed core.
- Check the device, port, board revision and firmware before flashing. Take a backup using the vendor's supported tools and keep power connected. The adapter does not attempt bootloader unlocking, chip protection changes or firmware extraction.
- ADB needs an authorized debugging session. Its server can discover devices over the network and may remain active after a command. Treat all ADB operations as network-capable. The adapter disables automatic mDNS connections for servers it starts. An existing server keeps its own settings.
- Some Kindles expose only MTP. Removable-drive operations require a drive letter and an existing documents folder. USB enumeration alone does not imply programming support.
- Use simple filenames starting with a letter, digit or underscore. Local paths must be relative to the project. File transfers reject directory traversal and symlinks. Device responses are untrusted data.


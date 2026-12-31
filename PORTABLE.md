# Moving mananbot

Close the application and any downloads, then copy the **whole local_agent folder** to a writable drive. Keep the dot folders. A Git clone alone does not include installed models, the Python runtime, or private state. Use NTFS or exFAT because several model files exceed 4 GB. A 64 GB or larger drive gives the current model set room to finish. Keep the path short, for example `E:\local_agent`.

On a Windows x64 computer, double-click `mananbot.cmd` or open PowerShell in the folder.

```powershell
.\mananbot.cmd models list
.\mananbot.cmd ask "Explain a stack in one sentence"
.\mananbot.cmd gui
```

Use the bundled launcher. The development virtual environment's own executables can reference the original machine. The launcher uses a private interpreter and loads the installed packages by relative path.

Run `.\mananbot.cmd download` **only when ready to go online**. It checks installed weights and resumes the partial downloads using the pinned manifest. The app can use completed models offline. Work requiring an unfinished model will fail until that model is installed. Use `.\mananbot.cmd models verify` to check the SHA-256 digests.

| Directory | Contents |
| --- | --- |
| `.tools` | Bundled Python, CUDA inference runtime, SDXL runner, device utilities |
| `.venv\Lib\site-packages` | Python dependencies, including FFmpeg |
| `.mananbot\models` | Installed models and resumable partial downloads |
| `.mananbot\memory.mbot` | Encrypted, portable project histories, memory preferences and symbol maps |
| `.mananbot\profiles` | Local encrypted undo checkpoints |
| `.mananbot` | Local model assignments, runtime logs and caches |
| `extensions\vscode` | Optional extension source and locally packaged VSIX |

## Moving memory alone

On the original PC, open **Project history → Set passphrase**. Choose a private passphrase of at least 12 characters. Use **Change passphrase** to rotate it later. Each change replaces the key for this file. Earlier backups keep their previous credentials. Until a passphrase is set, the app supplies a generated key under **Show transfer key**. Close both copies of mananbot, including CLI jobs and editor servers. Move only `.mananbot\memory.mbot` to the same relative location in the other installation. Back up any existing destination file first. Open the destination app. The original Windows account can unlock automatically. On a new account, enter the passphrase or generated key once to enable automatic unlock there. This moves automatic unlock to that account for that copy. Without the passphrase, generated key or access to an account that unlocks the file, encrypted memories cannot be recovered. For a fresh start, close the app and remove the file. This does not erase other copies or backups.

The GUI creates a fresh file on startup if missing. It saves sidebar chats automatically and keeps maintenance chats separate within that file. The installation folder follows the file. For a relocated external project, open its new folder, then select its old entry under **Project history → Relink moved project**. Relinking rebuilds the symbol map and refuses to overwrite another project's memory. Turning off **Recall chats** stops model recall and symbol caching. Sidebar chats still save locally. **Clear history** clears one project and keeps its opt-in setting.

CLI equivalents are available in the installation folder. Enter secrets only in the private prompts. Never paste them into a chat or store them in a shell command.

```powershell
.\mananbot.cmd history --list
.\mananbot.cmd history --set-passphrase
.\mananbot.cmd history --unlock
.\mananbot.cmd --root D:\dev\widget history --relink PROJECT_ID
```

For an older checkout with separate account-bound history files, run `.\mananbot.cmd history --migrate` once on the original account while other instances are closed. Conversion verifies the new file before removing old history files and refuses to replace an existing memory file. Migration is explicit so removing the file cannot resurrect old history. Earlier projects with no recorded path can be relinked by ID.

## Other local data

Undo records use Windows DPAPI and the original project path. External projects are not copied. Keep the drive private. Model assignments, temporary files and logs are not individually encrypted. Do not run from media that others can modify.

Hardware drivers, Windows voices, VS Code and any external commands you request belong to the host. OS caches and tools can create their own files on the host. The optional extension must be installed per editor. Run **mananbot: Choose Installation Folder** after moving the folder and enable the API for your selected project. Actual performance and GPU compatibility depend on the target PC.

## Rebuilding from the source repository

On Windows x64, use a standalone Python 3.12 distribution with Tk. The prepared folder already includes it. To rebuild with uv installed, run these commands from a fresh checkout. This requires internet access.

```powershell
uv venv --managed-python --python 3.12
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\bundle.py
.\mananbot.cmd download
```

See [device setup](docs/devices.md) for the optional hardware tools. Do not commit the generated runtime or private data.

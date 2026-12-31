# mananbot

A Windows x64 development assistant with a local planner, programming workers, media tools and an optional VS Code client. Inference uses downloaded weights. Running the prepared application requires no subscription, API account or separate model server.

## Open the prepared installation

From PowerShell in this directory, run `.\mananbot.cmd gui`. You can also double-click `mananbot.cmd`. Choose **Open project** and select a trusted directory before requesting work. The default project is the directory you launched from.

| Mode | Intended use |
| --- | --- |
| Ask | A text answer with no project tools, file reads or saved memory |
| Restricted | Local project and media work with shell, desktop and device tools disabled |
| Auto | Route by complexity. Review file changes and external actions when prompted |
| Worker / Coder | Select an implementation model directly |
| Architect | Generate a design and delegate up to four ordered jobs |
| Device | Supply the model with the USB and board tool descriptions |
| Desktop | Confirm a five-minute session with real keyboard, mouse, screenshot and clipboard access |

Start with **Restricted**, leave **Auto-apply edits** off and review the proposed diff. Use **Project memory** to save completed conversations and cache a symbol map for that folder. **Project history** can clear the saved history and map. Switching folders resets edit permissions and stops the editor API. Stop or finish active tasks first.

**Press Ctrl+Alt+F8 to disarm desktop control.** Desktop mode can operate signed-in applications and terminals. Keep it supervised. [Desktop controls and limits](docs/desktop.md)

## Command line

```powershell
.\mananbot.cmd ask "Explain a UART framing error in two sentences"
.\mananbot.cmd --root C:\dev\widget map parse_packet
.\mananbot.cmd --root C:\dev\widget run --restricted "Find the parser and explain how it handles invalid lengths"
.\mananbot.cmd --root C:\dev\widget run --mode architect --isolate --checkpoint "Add boundary tests for the parser and update the README"
.\mananbot.cmd --root C:\dev\widget run --memory --max-steps 18 --seconds 1200 --token-budget 60000 "Refactor parse_packet and run its tests"
.\mananbot.cmd --root C:\dev\widget history
.\mananbot.cmd devices
```

The CLI waits for `allow` at each approval. `--auto-edit` approves ordinary file edits and new media outputs for that task. It never grants PowerShell or device approval. `--restricted` also disables external execution. Time and token limits are checked between agent calls. A call already running can exceed the budget. The tool loop defaults to 10 steps per worker and the planning and worker messages share a soft 80,000-token task budget. Media operations have separate limits.

Each ordinary file edit logs an undo ID. Use **Undo edit** or `.\mananbot.cmd --root C:\dev\widget undo ID`. Restore edits newest first. The application refuses to overwrite newer content. Undo cannot reverse shell, media, desktop or hardware actions. Stop and failure can leave partial files. Check the actual diff and run tests before merging.

For Git projects, [isolated worktrees and local checkpoints](docs/repository.md) preserve the original checkout. For Linux tools, an approved PowerShell command can call an existing WSL installation. Install compilers or toolchains for the projects you work on. The model can propose code in many languages. The application does not bundle every compiler.

## Model management

Open **Models & routing** to install missing files, change assignments, upgrade a role or roll back. The old weights remain available for rollback. Changes apply on the next request. **Release VRAM** unloads the active model. The idle timeout is two minutes. Profiles adjust CPU threads and how much GPU memory the inference engine tries to leave free.

```powershell
.\mananbot.cmd models list
.\mananbot.cmd models verify
.\mananbot.cmd models benchmark coder
.\mananbot.cmd models assign worker coder
.\mananbot.cmd models rollback worker
```

These commands contact Hugging Face only when explicitly invoked. Replace the example placeholders with the exact repository and file name.

```powershell
.\mananbot.cmd models search "coder abliterated"
.\mananbot.cmd models install mycoder "owner/labeled-repository" "weights.Q4_K_M.gguf"
.\mananbot.cmd models assign coder mycoder
.\mananbot.cmd models update coder
```

Use `models import ALIAS PATH` to copy local weights into the managed store or `models remove ALIAS` for unassigned, unpinned aliases. Imported weights are your responsibility. Use trusted sources. File format and role checks cannot guarantee that new models or vision and audio projectors are compatible. Test replacements on a disposable project. [Pinned weights and runtimes](models.json)

| Role | Default weights | Use |
| --- | --- | --- |
| Architect | [Qwen3 14B Abliterated](https://huggingface.co/RootMonsteR/Qwen3-14B-Abliterated-GGUF) | Planning with CPU and GPU memory |
| Coder | [Qwen2.5 Coder 7B Abliterated](https://huggingface.co/bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF) | Implementation, changes and debugging |
| Worker | [Qwen3 4B Instruct Abliterated](https://huggingface.co/mradermacher/Huihui-Qwen3-4B-Instruct-2507-abliterated-GGUF) | Simple questions, routine jobs and effect parameters |
| Vision | [Qwen3 VL 4B Abliterated](https://huggingface.co/noctrex/Huihui-Qwen3-VL-4B-Instruct-abliterated-GGUF) | Images and sampled video frames, with matching projector |
| Audio | [LFM3 Audio 2B Abliterated](https://huggingface.co/maternion/LFM3-Audio-2B-Heretic2-Abliterated-GGUF) | Audio input, with matching projector |
| Image | [ChatrXL Uncensored DMD2](https://huggingface.co/chatrlabs/ChatrXL-Uncensored) | Local SDXL rendering and image-to-image changes |

Model labels come from their publishers and do not guarantee behavior. Each model has its own terms. Review the model cards before redistribution. The default text runtime is llama.cpp with CUDA. Image rendering uses stable-diffusion.cpp with Vulkan. Jobs are queued and workers execute sequentially to reuse a single resident inference server per application process. Starting multiple copies can exhaust GPU memory. The text context is 8,192 tokens. Split very large inputs.

## Media and hardware

```powershell
.\mananbot.cmd image "A small orange robot on a desk, studio lighting" robot.png
.\mananbot.cmd image "An ink illustration of a robot" drawing.png --source robot.png
.\mananbot.cmd inspect robot.png "Describe the object"
.\mananbot.cmd inspect clip.mp4 "What changes during this clip?"
.\mananbot.cmd inspect recording.wav "Transcribe the speech"
.\mananbot.cmd sound "A brief mechanical latch" latch.wav
.\mananbot.cmd video "A blue particle orbit" orbit.mp4
.\mananbot.cmd speak "Build complete" voice.wav
```

Direct CLI media paths are relative to the shell's working directory. Use new output filenames. The worker specifies parameters for a local sound synthesizer and short procedural particle animations. Speech output uses Windows SAPI. Video inspection samples up to six frames. [Media limits](docs/media.md)

[USB and firmware guide](docs/devices.md) covers Android platform tools, Arduino AVR, ESP, serial ports and drive-letter transfers. Device support depends on drivers, authorization and available interfaces. Do not flash a board without confirming board type, port, firmware and power. No universal device unlock is included.

## VS Code

Open the same folder in VS Code and mananbot. Check **VS Code API** and run **mananbot: Choose Installation Folder** in the VS Code Command Palette. Choose this installation directory. Reload the editor if the commands are missing. The [extension guide](docs/vscode.md) covers inline edits, delegation and diagnostics.

Headless API mode is available via `.\mananbot.cmd --root C:\dev\widget serve`. It binds to `127.0.0.1:8765` and uses a fresh bearer token stored in `.mananbot\api.token`. Use `GET /v1/models` and `POST /v1/chat/completions` with model `mananbot` for non-streaming, text-only local chat. No tools run through the completions endpoint. Do not expose the port or token.

## Trust and privacy

- Use a standard Windows user and trusted workspaces. Local models can misunderstand instructions and report success incorrectly. An agent is not an OS sandbox.
- Inference uses loopback, no cloud model fallback and no application telemetry. Explicit setup and updates access the internet. Approved shell commands, drivers, ADB and desktop applications can communicate externally or read outside the workspace. For strict isolation, use a disconnected environment.
- The editor token and installed binaries must be protected from other local processes. Anyone with access to the token can submit work and read API-created tasks. Never share the runtime folder publicly.
- Project history, cached symbols and edit checkpoints use Windows DPAPI. The project path and Windows identity affect recovery. Logs, worktrees, generated files and model assignments can contain plaintext. A private GitHub repository still sends committed files to GitHub. Runtime data is ignored by Git.
- Review content from files, device responses and generated code before authorizing commands. The tool layer rejects private and linked paths for normal file operations. An approved shell or desktop session has much broader capabilities.

## Fresh checkout and tests

For a fresh clone, install uv on Windows x64 and run `.\setup.ps1 -WithDevices` in PowerShell. Omit `-WithDevices` to skip device tools. Use `-SkipModels` to prepare Python only. The prepared folder on the original machine already includes the dependencies. No installer is needed there. [Folder layout and portability](PORTABLE.md)

```powershell
.\.tools\python\python.exe -m pytest -q
npm.cmd --prefix extensions/vscode test
.\.tools\python\python.exe -I scripts/smoke-coding.py
.\.tools\python\python.exe -I scripts/smoke-editor.py
```

The last two checks require installed models. The editor check needs Node.js and a free port 8765. Close other inference sessions first. Tests run against disposable folders. Actual desktop actions and writes to physical devices require separate supervised validation.

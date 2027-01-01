# mananbot

A Windows x64 development assistant with a local planner, programming workers, media tools and an optional VS Code client. Inference uses downloaded weights. Running the prepared application requires no subscription, API account or separate model server.

**Use cases** include software development, hardware programming, local media work, and **authorized penetration testing**. For penetration testing, mananbot can help plan the assessment, review source code and configurations, summarize findings, and track remediation.

## Open the prepared installation

From PowerShell in this directory, run `.\mananbot.cmd gui`. You can also double-click `mananbot.cmd`. Choose **Open project** and select a trusted directory before requesting work. The default project is the directory you launched from.

## How a request moves through mananbot

Type your request in **Project**. **Attach files** accepts up to eight local files inside that project. Use **Activity** to see the routing estimate, delegation, review and any revisions. There is no model selector in chat.

```mermaid
flowchart TD
    U[Request and optional files] --> F[Lightweight front agent]
    F --> D{Programming task or over threshold?}
    D -- No --> L[Front agent directs and reviews]
    D -- Yes --> H[Senior agent plans and reviews]
    H --> W[One to four specialist jobs]
    L --> W
    W --> E[Inspect outputs, edits and tool evidence]
    E --> G{Active supervisor approves?}
    G -- Yes --> R[Front agent returns approved result]
    G -- No --> C{Safe to retry within budget?}
    C -- Yes --> W
    C -- No --> S[Report incomplete work]
```

The front agent estimates depth and reasoning from 1 to 5 and predicts the output length. The senior supervisor takes over above **2 steps**, **3 reasoning**, or **1,200 estimated text tokens**; code implementation, modification, repair, and testing tasks also go to the senior supervisor for planning even when small. These are escalation thresholds, not output caps. Adjust them in [routing.json](routing.json). If essential details are missing, the architect can pause to ask you clarifying questions before delegating. Workers execute sequentially. Programming plans separate implementation, test authoring, and test execution; the test worker runs the relevant tests after the earlier jobs, and the architect reviews every subtask result together. Test execution requires shell access and a successful command. In read-only mode the worker can prepare tests but cannot execute them. The front agent passes approved text through unchanged to preserve code and formatting.

Each worker is limited to the exact subtask assigned by the front agent or architect. If a worker needs essential information, the task pauses and asks you in the GUI or CLI; your answer is passed back to that worker. Canceling the question cancels the task. Repeated identical tool actions reuse the original result instead of running the action again. If a worker stalls or a project review requests a revision, the architect takes over the remaining project actions with a focused correction, preserving completed actions. Stalled-worker recovery is bounded by the configured attempt limit; repeated failure can still stop the task explicitly. Desktop recovery still requires fresh consent.

In the GUI, **Thinking power** ranges from **Auto** to **Max**. Max sends every task to the senior supervisor for planning and review. Specialist workers still execute the jobs. **High** escalates moderate work sooner.

**Token limit** defaults to 80,000. **Infinite** removes the total token limit and ordinary worker revision limits. Use **Stop** to cancel. Per-call limits, tool permissions, repeated-action checks, and desktop session limits still apply.

With a finite budget, the default limit is three attempts including the first draft. A rejected result gets specific feedback. After a shell command, device action or desktop session, failed review stops the task to avoid replaying side effects. Project edits are applied as you approve them and may remain after a failed review. Media stays in temporary storage until review succeeds. Review uses bounded excerpts, syntax checks on edited Python files and descriptions from the vision or audio model. It can miss mistakes.

For an unfamiliar task check **Block shell, PC & devices** and leave **Auto-apply edits** off. The sidebar saves GUI chats automatically. Enable **Recall chats** to let the model reuse successful exchanges saved while enabled and cache a symbol map for that folder. **Project history** can clear both. Switching folders resets edit permissions and stops the editor API. Stop or finish active tasks first.

**Press Ctrl+Alt+F8 to disarm desktop control.** Desktop control can operate signed-in applications and terminals. Keep it supervised. [Desktop controls and limits](docs/desktop.md)

## Move or reset shared memory

The single file `.mananbot\memory.mbot` contains every saved project conversation, project memory toggle and cached symbol map. Each project sees its own entries. It holds up to the most recent 100 finished chats per project and a separate 100 maintenance chats. Opening the GUI creates an empty encrypted file if missing, including after a reset.

- **Reset everything saved** by closing mananbot and deleting that file. You can also move it somewhere private to keep a backup.
- **Transfer** by closing both apps and moving the file into the other installation's `.mananbot` directory. Save any existing destination file separately first. Files replace one another without merging.
- **Change Windows account or PC** by choosing **Project history → Set passphrase** on the original PC before moving. The current account unlocks automatically. Enter the passphrase once on the new account. Until you choose a passphrase, use **Show transfer key** to obtain the generated key. Keep it private.
- **If a project moved**, open its new folder, open **Project history**, choose the old entry and select **Relink moved project**. The installation's own project follows the file automatically.

The sidebar restores saved prompts and replies on startup. Running tasks and detailed activity logs do not resume. Generated files, source edits, permissions, models, logs and local undo checkpoints are separate. [Transfer and recovery details](PORTABLE.md)

See [Model instructions](docs/model-instructions.md) for the prompts used by workers and supervisors and their source locations.

## Maintain mananbot

Open **Maintain mananbot** to work on this installation. The front agent can route audits and code changes through the architect, implementation, test-authoring and test-execution jobs. Try these requests.

- “Find where mananbot decides whether to escalate. Explain the current limits without changing anything.”
- “Audit the repository for reliability issues, fix the confirmed problems, and run the focused tests.”
- “Disable desktop control and keep all other permissions unchanged.”
- “Trace why the attachment picker rejects my file. Show me a minimal fix.”

Every edit requires **Allow once** on the proposed diff. Read the entire change. Approved source can affect future permissions and will run with your Windows account's privileges when loaded. Restart the app after changing Python code. **Undo edit** takes a checkpoint ID from Activity. Restore changes newest first.

This tab uses the installation folder, a separate task list and the last four completed exchanges as short, in-memory excerpts. Use **Clear maintenance chat** to forget it. Adapter source and tests can be changed when relevant; live device operations and PC control remain outside Maintain. Relevant PowerShell test/build commands require individual approval and can access files and the network as your Windows user; approve only commands you understand. Opening this tab stops the GUI's VS Code API. Turn the API back on under **Project** when needed.

[permissions.json](permissions.json) and [routing.json](routing.json) are read when each task starts. Turning a permission on allows a capability under its usual approval rules. The maintenance tab can repair settings even when ordinary project edits are disabled. Keep the one-resident-model configuration for predictable GPU use; model installation checks the 100 GB managed-storage cap and preserves 2 GB of free disk space.

| Setting | Effect when false |
| --- | --- |
| `auto_edits` | Require approval for each edit and media save |
| `project_edits` | Block ordinary project write, edit and append tools |
| `shell` | Block PowerShell tools |
| `devices` | Block agent device operations |
| `desktop` | Block PC control sessions |
| `media` | Block generation of image, video, sound and speech files |

These controls govern agent tools. They do not sandbox Windows, take away manual controls, or limit what an independently approved PowerShell command or desktop session can do.

## Command line

```powershell
.\mananbot.cmd ask "Explain a UART framing error in two sentences"
.\mananbot.cmd --root C:\dev\widget map parse_packet
.\mananbot.cmd --root C:\dev\widget run --restricted "Find the parser and explain how it handles invalid lengths"
.\mananbot.cmd --root C:\dev\widget run --isolate --checkpoint "Add boundary tests for the parser and update the README"
.\mananbot.cmd --root C:\dev\widget run --memory --max-steps 18 --seconds 1200 --token-budget 60000 "Refactor parse_packet and run its tests"
.\mananbot.cmd --root C:\dev\widget history
.\mananbot.cmd devices
```

The CLI waits for `allow` at each approval. `--auto-edit` approves ordinary file edits and new media outputs for that task. It never grants PowerShell or device approval. `--restricted` also disables external execution. Time and token limits are checked between agent calls. A call already running can exceed the budget. The tool loop automatically checkpoints and continues after the configured `--max-steps` interval (10 actions by default), retaining the worker's recent history and duplicate-action cache. The planning and worker messages share a soft 80,000-token task budget by default; reaching the token or time budget, cancellation, and desktop limits still stop work. Media operations have separate limits.

Each ordinary file edit logs an undo ID. Use **Undo edit** or `.\mananbot.cmd --root C:\dev\widget undo ID`. Restore edits newest first. The application refuses to overwrite newer content. Undo cannot reverse shell, media, desktop or hardware actions. Stop and failure can leave partial files. Check the actual diff and run tests before merging.

For Git projects, [isolated worktrees and local checkpoints](docs/repository.md) preserve the original checkout. For Linux tools, an approved PowerShell command can call an existing WSL installation. Install compilers or toolchains for the projects you work on. The model can propose code in many languages. The application does not bundle every compiler.

## Model management

Open **Model library** to install missing files, change assignments, upgrade a role or roll back. The old weights remain available for rollback. Changes apply on the next request. **Release VRAM** unloads the active model. The idle timeout is two minutes. Profiles adjust CPU threads and how much GPU memory the inference engine tries to leave free.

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
| Router | [Qwen3 1.7B Abliterated](https://huggingface.co/bartowski/mlabonne_Qwen3-1.7B-abliterated-GGUF) | Front agent, complexity estimates, routine review and delivery |
| Architect | [Qwen3 14B Abliterated](https://huggingface.co/RootMonsteR/Qwen3-14B-Abliterated-GGUF) | Complex planning, delegation and review |
| Coder | [Qwen2.5 Coder 7B Abliterated](https://huggingface.co/bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF) | Implementation, changes and debugging |
| Worker | [Qwen3 4B Instruct Abliterated](https://huggingface.co/mradermacher/Huihui-Qwen3-4B-Instruct-2507-abliterated-GGUF) | Simple questions, routine jobs and effect parameters |
| Vision | [Qwen3 VL 4B Abliterated](https://huggingface.co/noctrex/Huihui-Qwen3-VL-4B-Instruct-abliterated-GGUF) | Images and sampled video frames, with matching projector |
| Audio | [LFM3 Audio 2B Abliterated](https://huggingface.co/maternion/LFM3-Audio-2B-Heretic2-Abliterated-GGUF) | Audio input, with matching projector |
| Image | [ChatrXL Uncensored DMD2](https://huggingface.co/chatrlabs/ChatrXL-Uncensored) | Local SDXL rendering and image-to-image changes |

All default models are uncensored variants, published under the labels **uncensored** or **abliterated**. These publisher labels describe the model weights. Individual responses vary. Each model has its own terms. Review the model cards before redistribution. The default text runtime is llama.cpp with CUDA. Image rendering uses stable-diffusion.cpp with Vulkan. Jobs are queued and workers execute sequentially to reuse a single resident inference server per application process. Starting multiple copies can exhaust GPU memory. The text context is 8,192 tokens. Split very large inputs.

## Media and hardware

```powershell
.\mananbot.cmd run "Generate a studio image of a small orange robot on a desk and save as robot.png"
.\mananbot.cmd run --attach robot.png "Turn this into an ink illustration and save as drawing.png"
.\mananbot.cmd run --attach robot.png "Describe the object"
.\mananbot.cmd run --attach clip.mp4 "What changes during this clip?"
.\mananbot.cmd run --attach recording.wav "Transcribe the speech"
.\mananbot.cmd run "Generate a mechanical latch sound effect in latch.wav"
.\mananbot.cmd run "Render a short blue particle orbit animation as orbit.mp4"
.\mananbot.cmd run "Speak the words 'Build complete' into voice.wav"
```

Use project-relative filenames and choose unused output names. If no name is given, approved media goes into `output/` inside the selected project. The first attached image supplies the source for image-to-image generation. The worker specifies parameters for a local sound synthesizer and short procedural particle animations. Speech output uses Windows SAPI. Video inspection samples up to six frames. [Media limits](docs/media.md)

[USB and firmware guide](docs/devices.md) covers Android platform tools, Arduino AVR, ESP, serial ports and drive-letter transfers. Device support depends on drivers, authorization and available interfaces. Do not flash a board without confirming board type, port, firmware and power. No universal device unlock is included.

## VS Code

Open the same folder in VS Code and mananbot. Check **VS Code API** and run **mananbot: Choose Installation Folder** in the VS Code Command Palette. Choose this installation directory. Reload the editor if the commands are missing. The [extension guide](docs/vscode.md) covers inline edits, delegation and diagnostics.

Headless API mode is available via `.\mananbot.cmd --root C:\dev\widget serve`. It binds to `127.0.0.1:8765` and uses a fresh bearer token stored in `.mananbot\api.token`. Use `GET /v1/models` and `POST /v1/chat/completions` with model `mananbot` for non-streaming, text-only local chat. No tools run through the completions endpoint. Do not expose the port or token.

## Trust and privacy

- Use a standard Windows user and trusted workspaces. Local models can misunderstand instructions and report success incorrectly. An agent is not an OS sandbox.
- Inference uses loopback, no cloud model fallback and no application telemetry. Explicit setup and updates access the internet. Approved shell commands, drivers, ADB and desktop applications can communicate externally or read outside the workspace. For strict isolation, use a disconnected environment.
- The editor token and installed binaries must be protected from other local processes. Anyone with access to the token can submit work and read API-created tasks. Never share the runtime folder publicly.
- The memory file is encrypted and its automatic unlock key is protected by Windows DPAPI. Edit checkpoints use account-specific DPAPI protection. Logs, worktrees, generated files and model assignments can contain plaintext. A private GitHub repository still sends committed files to GitHub. Runtime data is ignored by Git.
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

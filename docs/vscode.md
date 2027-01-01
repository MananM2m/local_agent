# VS Code integration

Enable **VS Code API** in mananbot. In VS Code, run **mananbot: Choose Installation Folder** and select the `local_agent` folder containing `.mananbot`. The extension saves this folder in its local user state. It ignores project settings. Repeat this step after moving mananbot.

Open a trusted local Windows project in VS Code 1.92+ with mananbot running and its API enabled. Add the selected project in mananbot. Use the Command Palette and search for `mananbot`. For command descriptions, see the [extension guide](../extensions/vscode/README.md).

## Build and install

Run these commands in PowerShell from the repository root. Node.js 24 and npm are build and test dependencies. Packaging can download the official VS Code packaging tool from npm. To install offline, copy the built VSIX to the destination machine and run only the last command with its local path.

```powershell
Set-Location extensions/vscode
npm.cmd test
npm.cmd run package
code.cmd --install-extension .\mananbot.vsix
```

Reload any open VS Code windows after installing a new build. To uninstall, run `code.cmd --uninstall-extension mananm2m.mananbot`.

## Protocol and boundaries

The extension uses Node's HTTP client with a fixed IPv4 loopback address on port 8765. It reads `local_agent\.mananbot\api.token` for every request. It does not accept a server URL from workspace settings and does not follow redirects. Keep that port reserved for the trusted server. A local process impersonating it or another extension running under your user account could read the token. The extension requires local Windows folders and rejects Remote, WSL and virtual workspaces. To use WSL tools, open the project locally and invoke them through mananbot.

`POST /tasks` includes an absolute folder path in `root`, a `prompt`, and a `read_only` flag. Read-only submissions require a compatible server that enforces the flag and acknowledges it with `read_only: true`. The client polls `GET /tasks/{id}` during a task. Cancelling requests `POST /tasks/{id}/cancel`. Review or stop the task in the GUI if connectivity fails.

All tasks enter through the same lightweight front agent. The request does not select a worker or supervisor. A read-only request still follows the routing and review process, with no file access, tools or saved project memory. Selection and diagnostic commands pass their input inline. The extension does not send attachments automatically. Maintenance requests are available only in the GUI.

If a worker needs essential information, the task status becomes `waiting_input` and the manager hosting the API prompts for an answer (the GUI for GUI-hosted API tasks, or the terminal for `serve`). The extension keeps polling while the task waits. Canceling the prompt cancels the task.

For a local client using the task API, add an optional `attachments` array of project-relative filenames to a delegated request. Each name refers to a file already in the authorized project. Do not include absolute paths or upload file contents in this array. For example, a `POST /tasks` body could contain the following fields.

```json
{
  "root": "C:/dev/widget",
  "prompt": "Explain how this error relates to the parser implementation.",
  "attachments": ["src/parser.py", "screenshots/error.png"],
  "read_only": false
}
```

The same request from the terminal uses `run` with one `--attach` per file.

```powershell
.\mananbot.cmd --root C:\dev\widget run "Explain how this error relates to the parser implementation." --attach src/parser.py --attach screenshots/error.png
```

## Smoke test

1. In a disposable project, select a short function and run **Ask About Code**. Confirm the output shows a task ID and an answer.
2. Run **Edit Selection with Diff Review**. Dismiss the diff and verify the source stays unchanged. Repeat and accept, then use Undo.
3. Try **Explain File Diagnostics** on a file with a diagnostic. Only the file name, language, locations, and diagnostic messages are included.
4. Delegate a simple workspace task. Verify its project in the GUI and cancel from the notification before it finishes.
5. Clear the chat and task log. This affects the VS Code window only.

`npm.cmd test` runs the Node test suite with simulated VS Code commands and API responses. It does not start a model or use your real token.

## Local API for other editors

Alternatively start the server from the installation directory with `.\mananbot.cmd --root C:\path\to\project serve`. Review approvals in this terminal. Run only one server at a time.

The bearer token rotates each time the API starts. Keep the installation directory private. Any process with the token can submit tasks to any currently authorized project and access tasks created through this API session if it knows their IDs. The API rejects browser-origin requests. GUI-only tasks and chat completions are excluded from the task endpoints. Disabling the API does not cancel previously submitted workspace tasks.

For local clients with basic OpenAI-compatible support, use `http://127.0.0.1:8765/v1` and model `mananbot`. Use the contents of `.mananbot\api.token` as the bearer token. `GET /v1/models` lists the local routing alias. `POST /v1/chat/completions` accepts plain text messages in non-streaming mode. Attachments, mode overrides and individual worker model IDs are rejected. The server flattens the role and content pairs into one prompt, disables tools and project memory, and associates this request with the alphabetically first authorized project. Other generation parameters are ignored. The prompt limit is 18,000 characters and the completion timeout is ten minutes.

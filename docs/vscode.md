# VS Code integration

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

The extension uses Node's HTTP client with a fixed IPv4 loopback address on port 8765. It reads `%LOCALAPPDATA%\mananbot\api.token` for every request. It does not accept a server URL from workspace settings and does not follow redirects. Keep that port reserved for the trusted server. A local process impersonating it or another extension running under your user account could read the token. The extension requires local Windows folders and rejects Remote, WSL and virtual workspaces. To use WSL tools, open the project locally and invoke them through mananbot.

`POST /tasks` includes an absolute folder path in `root`, a `prompt`, and a `read_only` flag. Read-only submissions require a compatible server that enforces the flag and acknowledges it with `read_only: true`. The client polls `GET /tasks/{id}` during a task. Cancelling requests `POST /tasks/{id}/cancel`. Review or stop the task in the GUI if connectivity fails.

## Smoke test

1. In a disposable project, select a short function and run **Ask About Code**. Confirm the output shows a task ID and an answer.
2. Run **Edit Selection with Diff Review**. Dismiss the diff and verify the source stays unchanged. Repeat and accept, then use Undo.
3. Try **Explain File Diagnostics** on a file with a diagnostic. Only the file name, language, locations, and diagnostic messages are included.
4. Delegate a simple workspace task. Verify its project in the GUI and cancel from the notification before it finishes.
5. Clear the chat and task log. This affects the VS Code window only.

`npm.cmd test` runs the Node test suite with simulated VS Code commands and API responses. It does not start a model or use your real token.

# mananbot for VS Code

Enable **VS Code API** in mananbot. In VS Code, run **mananbot: Choose Installation Folder** and select the `local_agent` folder containing `.mananbot`. The extension saves this folder in its local user state. It ignores project settings. Repeat this step after moving mananbot.

Use a local mananbot task server from a trusted Windows folder. This extension runs without runtime package dependencies. Start mananbot with its API enabled, add your workspace to its allowed projects and open the Command Palette. Enter `mananbot` to find these commands.

- **Delegate Workspace Task** submits your instructions with the current workspace folder. Check the mananbot GUI for permission requests. Agents can use tools and change files under the permissions you grant.
- **Ask About Code** includes your current selection and up to four recent exchanges from this workspace folder. The answer appears in Output → mananbot. Run this command again to follow up.
- **Edit Selection with Diff Review** asks for a replacement in read-only mode. Review the diff, choose **Apply edit** or dismiss it. Applying changes the editor buffer. You can undo it before saving.
- **Explain File Diagnostics** includes up to 30 diagnostic messages and locations from the current file.
- **Show Task Log** displays events and answers for this window.
- **Clear Chat and Task Log** clears this extension's in-memory conversation and output. Server history and VS Code logs are separate.

Ask, edit and diagnostic prompts use read-only mode. Cancel an active task using its progress notification. Closing VS Code can leave an agent running. Check the GUI to confirm its status.

Delegated tasks checkpoint every 10 worker actions by default and use 80,000 total tokens. Configure `mananbot.maxSteps` to change the checkpoint interval, and `mananbot.seconds`, `mananbot.tokenBudget`, and `mananbot.thinking` to tune the remaining task settings. The token budget must remain finite; the local API rejects invalid or unlimited values.

The extension reads the bearer token from `local_agent\.mananbot\api.token` and sends requests only to `127.0.0.1:8765`. Use trusted workspaces and a trusted server. Keep secrets out of prompts and selections. Answers and task events may appear in local logs. The extension does not automatically upload an entire file or repository.

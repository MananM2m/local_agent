# Windows desktop control

**Press Ctrl+Alt+F8 to stop desktop control.** The desktop adapter starts disabled.
The trusted host calls `Desktop.arm()` after user approval for a specific task.
This opens a five-minute session and a topmost status strip. If Windows refuses
to register the stop key or show the strip, the session fails closed. After a
stop or expiration, require a fresh approval before starting another session.

This is a powerful permission. An agent with desktop access can type into a
terminal, use a signed-in browser, change files or send messages through other
applications. Network restrictions in an inference client cannot contain those
applications. Use a separate Windows account or VM without secrets for untrusted
tasks. Close sensitive windows, clear private clipboard contents and disable
clipboard sync before granting access. Keep the active desktop supervised.
Windows can refuse focus changes and restrict input to elevated programs.
Run without elevation.

## Host contract

Keep one session per interactive desktop. Never expose `arm` to model actions.
Always call `disarm()` in a `finally` block, including on cancellation.
The hotkey stops subsequent desktop input and attempts to release held keys and
drag buttons. It cannot recall dispatched input or terminate an external program.
A separate guard thread monitors the hotkey while local inference is running.
A frozen Python process can prevent the guard from responding.
If a desktop worker needs clarification, desktop control is disarmed while you answer and requires a fresh approval before it resumes.

`Desktop.run(action, args)` accepts these actions.

| Action | Arguments | Result |
| --- | --- | --- |
| `monitors` | none | List of screen rectangles |
| `windows` | none | Window handles, titles, bounds and foreground state |
| `focus` | `hwnd` | Restore and bring a window to the foreground |
| `controls` | none | Up to 100 visible UI Automation controls, omitting password controls |
| `screenshot` | none or `x`, `y`, `width`, `height` | In-memory Pillow image |
| `move`, `click` | `x`, `y` | Click also takes optional `button` and `count` |
| `drag` | `x`, `y`, `to_x`, `to_y` | Left-button drag |
| `scroll` | `steps` | Up to 20 ticks in either direction at pointer |
| `type` | `text` | Up to 4096 printable characters |
| `hotkey` | `keys` | Example `["ctrl", "s"]` or `["enter"]` |
| `clipboard_read`, `clipboard_write` | `text` for write | Unicode plain text up to 8192 characters |

Results other than screenshots are strings. Rectangles use left, top, right
and bottom in physical pixels. Monitors to the left or above the primary can have
negative coordinates. Add the minimum monitor left and top to pixel offsets on a
full-resolution virtual desktop capture. Rescale offsets first if the vision
pipeline downsizes the image. Prefer reading controls and capturing small regions.
The adapter does not save screenshots. Host prompts, logs and memory may still
contain information from them.

The adapter checks for focus changes while typing and avoids targeting windows in
its own process. These are best-effort checks. A separate approval UI running in
another process can still receive synthetic input. Revoke desktop control before
presenting sensitive prompts. Treat screen text, control labels, clipboard contents
and window titles as untrusted input.

## Verification

Run `.venv\Scripts\python.exe -m pytest tests/test_desktop.py` for isolated tests.
They use mocked Windows input, capture and hotkey calls. For a supervised check
on a disposable Windows desktop, open a blank editor and approve a task to type
a short string. Verify the stop key before granting any longer task. Repeat
with monitors at different scaling factors if applicable.

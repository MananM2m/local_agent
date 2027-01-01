"""Native Windows control panel. All Tk work stays on the main thread."""

import ctypes
import json
import queue
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from tkinter.scrolledtext import ScrolledText
import psutil
from .agent import Manager, Task
from .store import ROOT
from . import models, workspace, devices, memory as vault

BG = "#10141c"
PANEL = "#171e29"
CARD = "#222d3c"
INK = "#e3ebf7"
DIM = "#9aacc3"
MINT = "#70e4bc"
RED = "#ffa39e"
MONO = ("Consolas", 10)
FONT = ("Segoe UI", 10)


def label(parent, text, fg=INK, font=FONT):
    return tk.Label(
        parent, text=text, background=parent["bg"], foreground=fg, font=font, anchor="w"
    )


def button(parent, text, fn, accent=False):
    return tk.Button(
        parent,
        text=text,
        command=fn,
        bg=MINT if accent else CARD,
        fg=BG if accent else INK,
        activeforeground=BG,
        activebackground=MINT,
        relief="flat",
        font=("Segoe UI", 10, "bold"),
        padx=12,
        pady=6,
        cursor="hand2",
        bd=0,
        disabledforeground=DIM,
    )


def bar(parent, **kwargs):
    f = tk.Frame(parent, bg=parent["bg"])
    f.pack(fill="x", **kwargs)
    return f


def area(parent, **kwargs):
    return ScrolledText(
        parent,
        wrap="word",
        bg=PANEL,
        fg=INK,
        insertbackground=MINT,
        font=MONO,
        borderwidth=0,
        highlightthickness=0,
        padx=14,
        pady=12,
        **kwargs,
    )


def display(box, msg, *, top=False):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("end", msg)
    box.configure(state="disabled")
    box.see("1.0" if top else "end")


def toggle(parent, text, var, command=None):
    widget = tk.Checkbutton(
        parent,
        text=text,
        variable=var,
        command=command,
        bg=parent["bg"],
        fg=INK,
        activebackground=CARD,
        activeforeground=MINT,
        selectcolor=CARD,
        font=FONT,
    )
    widget.pack(side="left", padx=4)
    return widget


def select(parent, values, width=12):
    c = ttk.Combobox(parent, values=values, state="readonly", width=width, font=FONT)
    c.current(0)
    c.pack(side="left", padx=(0, 8), ipady=4)
    return c


class GPU:
    """Read NVIDIA driver counters on the first GPU without spawning nvidia-smi."""

    class Memory(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in ("total", "free", "used")]

    class Load(ctypes.Structure):
        _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

    def __init__(self):
        self.driver = None
        self.device = ctypes.c_void_p()
        try:
            # Search System32 only. Never load a DLL from a project directory.
            driver = ctypes.WinDLL("nvml.dll", winmode=0x800)
            if driver.nvmlInit_v2() == 0:
                self.driver = driver
                if driver.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.device)):
                    self.close()
        except (OSError, AttributeError):
            self.close()

    def read(self):
        if self.driver:
            mem, load = self.Memory(), self.Load()
            try:
                if self.driver.nvmlDeviceGetMemoryInfo(self.device, ctypes.byref(mem)):
                    return None
                if self.driver.nvmlDeviceGetUtilizationRates(
                    self.device, ctypes.byref(load)
                ):
                    return None
                return load.gpu, mem.used / 2**30, mem.total / 2**30
            except (OSError, AttributeError):
                self.close()
        return None

    def close(self):
        if self.driver:
            self.driver.nvmlShutdown()
            self.driver = None


FINAL = {"done", "failed", "cancelled"}


def state(task):
    if task.status in FINAL:
        return task.status
    if task.cancel.is_set():
        return "stopping"
    if task.status == "waiting_input":
        return "waiting for input"
    return "paused" if task.pause.is_set() else task.status


STAGES = ("Route", "Produce", "Review", "Deliver")
STAGE_INDEX = {
    "Routing": 0,
    "Delegating": 0,
    "Producing": 1,
    "Recovering": 1,
    "Revising": 1,
    "Waiting for your input": 1,
    "Reviewing": 2,
    "Delivering": 3,
}
IMAGE_FORMATS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def progress(task):
    phase = (
        getattr(task, "phase", "")
        if task.status in ("running", "waiting_input")
        else ""
    )
    parts = [phase or state(task).capitalize()]
    attempt = getattr(task, "attempt", 0)
    if attempt > 1:
        parts.append(f"pass {attempt}")
    jobs = list(task.jobs)
    if len(jobs) > 1:
        done = sum(job["status"] == "done" for job in jobs)
        parts.append(f"{done}/{len(jobs)} jobs complete")
    parts.append(f"{task.tokens:,} tokens")
    return "   ·   ".join(parts)


def image_output(task):
    if task and task.status == "done":
        return next(
            (
                f
                for f in getattr(task, "artifacts", ())
                if str(f).lower().endswith(IMAGE_FORMATS)
            ),
            None,
        )


def task_text(task, details=False):
    files = getattr(task, "attachments", ())
    request = task.prompt
    if files:
        request += "\n\nAttached\n" + "\n".join(map(str, files))
    if details:
        ordered = [
            f"{i}. {j['role']}   ·   {j['status']}\n{j['goal']}"
            for i, j in enumerate(list(task.jobs), 1)
        ]
        supervisor = (
            "Advanced"
            if getattr(task, "supervisor", "") == "architect"
            else "Lightweight"
        )
        return "\n\n".join(
            [f"{supervisor} supervisor", *ordered, "\n".join(task.events)]
        )
    body = "YOU\n" + request
    if task.status in FINAL:
        if task.status == "done":
            body += "\n\nMANANBOT\n" + task.result
            if getattr(task, "artifacts", ()):
                body += "\n\nOUTPUT FILES\n" + "\n".join(map(str, task.artifacts))
        else:
            body += "\n\n" + task.status.upper() + "\n" + task.result
    elif task.status == "waiting_input":
        body += "\n\nMANANBOT NEEDS INPUT\n" + task.question
    return body


def style(win):
    theme = ttk.Style(win)
    theme.theme_use("clam")
    theme.configure(".", font=FONT, background=CARD, foreground=INK, borderwidth=0)
    theme.configure("TNotebook", background=BG, borderwidth=0)
    theme.configure("TNotebook.Tab", background=CARD, foreground=DIM, padding=(14, 6))
    theme.map(
        "TNotebook.Tab",
        background=[("selected", PANEL)],
        foreground=[("selected", MINT)],
    )
    theme.configure("TCombobox", arrowcolor=INK, fieldbackground=CARD, bordercolor=CARD)
    theme.map(
        "TCombobox",
        fieldbackground=[("readonly", CARD)],
        foreground=[("readonly", INK)],
        selectbackground=[("readonly", CARD)],
        selectforeground=[("readonly", INK)],
        background=[("active", PANEL)],
    )
    theme.configure(
        "Horizontal.TProgressbar",
        background=MINT,
        troughcolor=CARD,
        bordercolor=BG,
        lightcolor=MINT,
        darkcolor=MINT,
    )
    theme.configure("Treeview", fieldbackground=PANEL, background=PANEL, rowheight=29)
    theme.map(
        "Treeview", background=[("selected", CARD)], foreground=[("selected", MINT)]
    )
    theme.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"), relief="flat")
    theme.map("Treeview.Heading", background=[("active", CARD)])
    win.option_add("*TCombobox*Listbox.background", CARD)
    win.option_add("*TCombobox*Listbox.foreground", INK)
    win.option_add("*TCombobox*Listbox.selectBackground", MINT)
    win.option_add("*TCombobox*Listbox.selectForeground", BG)


class Panel:
    def __init__(self, win, project):
        self.win = win
        win.title("mananbot    /    Local workspace")
        style(win)
        win.geometry(
            f"{min(1160, win.winfo_screenwidth())}x{min(804, win.winfo_screenheight() - 80)}"
        )
        win.minsize(920, 610)
        self.closing = False
        self.gpu = GPU()
        self.next_sample = 0
        self.model_window = None
        win.configure(bg=BG)
        self.actions = queue.Queue()
        self.manager = Manager([project], self.approve, ask_user=self.ask_user)
        self.project = project = project.resolve(strict=True)
        self.api = None
        self.maintenance = False
        self.drafts = {}
        self.pending_approvals = set()
        self.latest = None
        self.revision = None
        self.attachments = []
        self.restricted = tk.BooleanVar()
        self.details = tk.BooleanVar()
        self.memory = tk.BooleanVar()
        self.auto = tk.BooleanVar()
        self.serving = tk.BooleanVar()
        self.chat_available = False
        try:
            vault.initialize()
            self.manager.remember = vault.enabled()
            self.chat_available = True
        except vault.Locked:
            self.unlock_memory()
        except Exception as exc:
            messagebox.showerror("Project memory unavailable", str(exc), parent=win)
        if self.chat_available:
            self.restore_chats(project)
            self.restore_chats(ROOT, True)
        self.memory.set(project in self.manager.remember)
        side = tk.Frame(win, bg=PANEL, width=252)
        side.pack(fill="y", side="left")
        side.pack_propagate(False)
        label(side, "  ◈   mananbot", MINT, ("Segoe UI", 19, "bold")).pack(
            fill="x", pady=(18, 2)
        )
        label(side, "     LOCAL    /    WINDOWS", DIM, MONO).pack(
            fill="x", pady=(0, 22)
        )
        self.project_controls = []
        for name, fn in [
            ("＋   Open project", self.open),
            ("Model library", self.models),
            ("USB inventory", self.inventory),
            ("Project history", self.history),
        ]:
            widget = button(side, name, fn)
            widget.pack(fill="x", padx=16, pady=3)
            if fn == self.inventory:
                self.context_button = widget
            if fn in (self.open, self.history):
                self.project_controls.append(widget)
        self.queue_title = label(side, "TASKS", DIM, MONO)
        self.queue_title.pack(fill="x", padx=18, pady=(18, 8))
        self.tasks = tk.Listbox(
            side,
            bg=PANEL,
            fg=INK,
            selectbackground=CARD,
            selectforeground=MINT,
            highlightthickness=0,
            bd=0,
            font=FONT,
            activestyle="none",
            exportselection=False,
        )
        self.tasks.configure(height=3)
        self.tasks.pack(fill="both", expand=True, padx=12)
        self.taskkeys = []
        self.tasks.bind("<<ListboxSelect>>", self.choose)
        self.api_toggle = toggle(
            bar(side, padx=12, pady=6),
            "VS Code API  ·  8765",
            self.serving,
            self.server,
        )
        line = bar(side, padx=16, pady=(2, 6))
        label(line, "Profile", DIM).pack(side="left", padx=(0, 10))
        self.profile = select(line, ["balanced", "quiet", "fast"])
        self.profile.set(self.manager.engine.profile)
        self.profile.bind("<<ComboboxSelected>>", self.set_profile)
        self.metrics = label(side, "", DIM, MONO)
        self.metrics.pack(fill="x", padx=16, pady=(5, 18))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=14)
        # Both tabs reuse the same task viewer and composer.
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="x", pady=(0, 8))

        def tab(title, path):
            page = tk.Frame(self.tabs, bg=PANEL)
            location = label(page, str(path), DIM, MONO)
            location.pack(fill="x", padx=10, pady=4)
            self.tabs.add(page, text=title)
            return location

        self.path = tab("Project", project)
        tab("Maintain mananbot", ROOT)
        self.tabs.bind("<<NotebookTabChanged>>", self.change_tab)
        line = bar(body)
        self.title = label(line, project.name, INK, ("Segoe UI", 16, "bold"))

        button(
            line,
            "Release VRAM",
            lambda: threading.Thread(
                target=self.manager.engine.close, daemon=True
            ).start(),
        ).pack(side="right")
        self.status = label(line, "", MINT, MONO)
        self.status.pack(side="right", padx=12)
        self.title.pack(side="left", expand=True, fill="x")
        line = bar(body, pady=(8, 10))
        self.preview_button = button(line, "Preview image", self.preview)

        for name, fn in [
            ("Stop", self.stop),
            ("Pause", self.pause),
            ("Undo edit", self.undo),
        ]:
            control = button(line, name, fn)
            control.pack(side="right", padx=3)
            if name == "Pause":
                self.pause_button = control
            if name == "Stop":
                self.stop_button = control
        toggle(line, "Activity", self.details, self.refresh_tasks)
        self.activity = label(line, "Ready", DIM, MONO)
        self.activity.pack(side="left", expand=True, fill="x")
        flow = bar(body, pady=(0, 10))
        self.stages = []
        for i, name in enumerate(STAGES):
            if i:
                label(flow, "→", DIM).pack(side="left")
            step = label(flow, name, DIM, ("Segoe UI", 10, "bold"))
            step.configure(anchor="center", bg=CARD, pady=3)
            step.pack(side="left", fill="x", expand=True, padx=3)
            self.stages.append(step)
        self.workbar = ttk.Progressbar(body, mode="indeterminate", length=1)
        self.workbar.pack(fill="x")
        self.moving = False
        self.log = area(body, height=1)
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure(
            "speaker", font=("Segoe UI", 10, "bold"), foreground=MINT
        )
        self.log.tag_configure("user", font=("Segoe UI", 10, "bold"), foreground=DIM)
        self.welcome()

        compose = bar(body, pady=(12, 6))
        self.attach_button = button(compose, "＋ Attach files", self.attach)
        self.attach_button.pack(side="left")
        self.clear_button = button(compose, "Clear", self.clear_files)
        self.clear_button.pack(side="right")
        self.remove_button = button(compose, "Remove", self.remove_file)
        self.remove_button.pack(side="right", padx=(0, 6))
        self.files = ttk.Combobox(compose, state="disabled", font=MONO, width=1)
        self.files.pack(side="left", fill="x", expand=True, ipady=4, padx=8)
        self.update_files()
        self.prompt = area(body, height=4)
        self.prompt.pack(fill="x")
        self.prompt.bind("<Control-Return>", self.run)
        self.prompt.bind("<Control-o>", self.attach)
        line = bar(body, pady=(10, 0))
        button(line, "Send   Ctrl ↵", self.run, True).pack(side="right")
        memory_toggle = toggle(line, "Recall chats", self.memory, self.remember)
        self.auto_toggle = toggle(line, "Auto-apply edits", self.auto, self.edits)
        restricted_toggle = toggle(line, "Block shell, PC & devices", self.restricted)
        self.project_controls.extend(
            (memory_toggle, self.auto_toggle, restricted_toggle, self.api_toggle)
        )
        budgets = (8000, 32000, 80000, 250000, 1000000, None)
        self.thinking = tk.IntVar(value=0)
        self.token_setting = tk.IntVar(value=2)
        self.token_budgets = budgets
        controls = bar(body, pady=(4, 0))
        for title, variable, options in (
            ("Thinking power", self.thinking, ("Auto", "High", "Max")),
            (
                "Token limit",
                self.token_setting,
                ("8k", "32k", "80k", "250k", "1M", "Infinite"),
            ),
        ):
            frame = tk.Frame(controls, bg=BG)
            frame.pack(side="left", fill="x", expand=True)
            value = label(frame, title + " · " + options[variable.get()], DIM)
            value.pack(anchor="w")
            tk.Scale(
                frame,
                from_=0,
                to=len(options) - 1,
                orient="horizontal",
                variable=variable,
                resolution=1,
                showvalue=False,
                bg=BG,
                highlightthickness=0,
                troughcolor=CARD,
                command=lambda position, title=title, value=value, options=options: (
                    value.configure(text=title + " · " + options[int(float(position))])
                ),
            ).pack(fill="x")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    def restore_chats(self, root, maintenance=False):
        for task in self.manager.tasks.copy().values():
            if task.root == root and task.maintenance == maintenance:
                self.manager.tasks.pop(task.id, None)
        for record in vault.history(root, maintenance=maintenance):
            if not isinstance(record.get("goal"), str) or not isinstance(
                record.get("result"), str
            ):
                continue
            status = record.get("status", "done")
            if status not in FINAL:
                continue
            task = Task(
                root,
                record["goal"],
                maintenance=maintenance,
                status=status,
                artifacts=record.get("artifacts", []),
                result=record["result"],
                attachments=tuple(record.get("attachments", ())),
            )
            task.log("Restored from encrypted chat history")
            self.manager.tasks[task.id] = task
        if maintenance:
            self.manager.maintenance_history = [
                (t.prompt[:600], t.result[:900])
                for t in self.manager.tasks.values()
                if t.maintenance and t.status == "done"
            ][-4:]

    def in_context(self, task):
        return task.root == self.project and task.maintenance == self.maintenance

    def busy(self):
        return bool(self.pending_approvals) or any(
            t.status not in FINAL for t in self.manager.tasks.copy().values()
        )

    def change_tab(self, event=None):
        maintenance = self.tabs.index("current") == 1
        if maintenance == self.maintenance:
            return
        if maintenance and not self.busy() and self.api:
            # Close the local endpoint before the final check for concurrent submissions.
            self.serving.set(False)
            self.server()
        if self.busy():
            self.tabs.select(int(self.maintenance))
            messagebox.showinfo(
                "Active tasks",
                "Finish or stop pending tasks before changing tabs.",
                parent=self.win,
            )
            return

        self.drafts[self.maintenance] = (
            self.prompt.get("1.0", "end-1c"),
            self.attachments,
            self.latest,
            self.details.get(),
            self.auto.get(),
            self.restricted.get(),
        )
        self.maintenance = maintenance
        self.context_button.configure(
            text="Clear maintenance chat" if maintenance else "USB inventory",
            command=self.clear_maintenance if maintenance else self.inventory,
        )
        # Keep the API allowlist unchanged, even if the project is mananbot itself.
        self.project = ROOT if maintenance else next(iter(self.manager.roots))
        self.title["text"] = "Review required" if maintenance else self.project.name
        self.title.configure(fg=RED if maintenance else INK)
        for widget in self.project_controls:
            widget.configure(state="disabled" if maintenance else "normal")
        prompt, self.attachments, self.latest, details, auto, restricted = (
            self.drafts.pop(maintenance, ("", [], None, False, False, False))
        )
        self.memory.set(not maintenance and self.project in self.manager.remember)
        self.auto.set(False if maintenance else auto)
        self.restricted.set(maintenance or restricted)
        self.details.set(details)
        self.prompt.delete("1.0", "end")
        self.prompt.insert("1.0", prompt)
        self.update_files()
        self.revision = self.taskrev = None
        self.welcome()
        self.refresh_tasks()
        self.prompt.focus_set()

    def clear_maintenance(self):
        if not self.maintenance:
            return
        if self.busy():
            messagebox.showinfo(
                "Active tasks",
                "Finish or stop active tasks before clearing this chat.",
                parent=self.win,
            )
            return
        if not messagebox.askyesno(
            "Clear maintenance chat",
            "Forget this chat and its activity logs, including displayed undo IDs? Saved files and checkpoints will remain.",
            parent=self.win,
        ):
            return
        for task in self.manager.tasks.copy().values():
            if task.maintenance:
                self.manager.tasks.pop(task.id, None)
        if self.chat_available:
            vault.history(ROOT, clear=True, maintenance=True)
        self.manager.maintenance_history.clear()
        self.clear_files()
        self.prompt.delete("1.0", "end")
        self.details.set(False)
        self.latest = self.revision = self.taskrev = None
        self.welcome()
        self.refresh_tasks()

    def welcome(self):
        display(
            self.log,
            "MANANBOT   /   MAINTENANCE\n\nAsk for a source or workflow audit, a focused code fix, targeted tests, or a settings and permissions change. Adapter source and tests can be changed when relevant; live device operations remain in Project.\n\nReview every edit. PowerShell commands require individual approval and can access files and the network as your Windows user. No PC or hardware controls are available here. Avoid broad installs, downloads, deletions or resource-heavy work unless requested. Restart mananbot after changing Python source. This chat is saved separately. The VS Code API is off here."
            if self.maintenance
            else "MANANBOT\n\nDescribe your task below. You can attach files from the open project.\n\nChats save locally. Enable Recall chats to reuse past answers.\n\nI’ll choose the right tools, review the result and request revisions when needed. Open Activity to see the steps.\n\nDesktop access requires approval. Press Ctrl+Alt+F8 to disarm it.",
        )

        self.log.tag_add("speaker", "1.0", "1.end")

    def attach(self, event=None):
        paths = filedialog.askopenfilenames(
            parent=self.win,
            initialdir=str(self.project),
            title="Attach files from this project",
        )
        selected = list(self.attachments)
        try:
            for raw in paths:
                path = Path(raw)
                if not path.is_relative_to(self.project):
                    raise ValueError("Choose files within the open project.")
                rel = path.relative_to(self.project).as_posix()
                if not workspace.safe(self.project, rel).is_file():
                    raise ValueError("Select files, not folders.")
                if not any(Path(x) == Path(rel) for x in selected):
                    selected.append(rel)
            if len(selected) > 8:
                raise ValueError("Attach up to eight files per request.")
        except (ValueError, OSError) as exc:
            messagebox.showerror("Cannot attach", str(exc), parent=self.win)
            return "break"
        if paths:
            self.attachments = selected
            self.update_files()
        return "break"

    def update_files(self):
        n = len(self.attachments)
        self.files.configure(
            values=self.attachments, state="readonly" if n else "disabled"
        )
        self.attach_button["text"] = f"＋ Attach ({n})" if n else "＋ Attach files"
        self.remove_button["state"] = self.clear_button["state"] = (
            "normal" if n else "disabled"
        )
        if n:
            self.files.current(n - 1)
        else:
            self.files.set("No files attached")

    def clear_files(self):
        self.attachments = []
        self.update_files()

    def remove_file(self):
        index = self.files.current()
        if index >= 0:
            self.attachments.pop(index)
            self.update_files()

    def preview(self):
        path = image_output(self.latest)
        if not path or not self.in_context(self.latest):
            return
        from PIL import Image, ImageTk

        try:
            f = workspace.safe(self.project, str(path))
            if f.stat().st_size > 48_000_000:
                raise ValueError("Image exceeds the 48 MB preview limit.")
            with Image.open(f, formats=["PNG", "JPEG", "WEBP", "BMP", "GIF"]) as img:
                if img.width * img.height > 32_000_000:
                    raise ValueError("Image exceeds the 32 megapixel preview limit.")
                img.thumbnail(
                    (
                        min(960, int(self.win.winfo_screenwidth() * 0.8)),
                        min(800, int(self.win.winfo_screenheight() * 0.8)),
                    )
                )
                photo = ImageTk.PhotoImage(img, master=self.win)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            return messagebox.showerror("Image unavailable", str(exc), parent=self.win)
        win = tk.Toplevel(self.win, bg=BG)
        win.title(str(path))
        view = tk.Label(win, image=photo, bg=BG)
        view.image = photo
        view.pack(padx=10, pady=10)
        win.bind("<Escape>", lambda event: win.destroy())

    def set_profile(self, event=None):
        # The engine re-evaluates its load configuration on the next request.
        self.manager.engine.profile = self.profile.get()

    def open(self):
        if self.maintenance:
            return
        folder = filedialog.askdirectory(mustexist=True, parent=self.win)
        if folder:
            self.switch(folder)

    def switch(self, folder):
        if self.maintenance:
            return
        try:
            if str(folder).replace("\\", "/").startswith("//"):
                raise ValueError("Select a local project folder.")
            p = Path(folder).resolve(strict=True)
            if str(p).startswith("\\\\") or p == Path(p.anchor) or not p.is_dir():
                raise ValueError("Select a local project folder.")
        except (OSError, ValueError) as exc:
            return messagebox.showerror("Project", str(exc), parent=self.win)
        if p == self.project:
            return
        if (
            self.attachments or self.prompt.get("1.0", "end-1c").strip()
        ) and not messagebox.askyesno(
            "Switch project",
            "Discard the current draft and switch projects?",
            parent=self.win,
        ):
            return
        if self.api:
            self.serving.set(False)
            self.server()
        if self.busy():
            return messagebox.showinfo(
                "Active tasks",
                "Stop or finish pending tasks before switching projects.",
                parent=self.win,
            )
        if self.chat_available:
            self.restore_chats(p)
        self.project = p
        self.manager.roots = {p}
        self.title["text"] = p.name
        self.path["text"] = str(p)
        self.auto.set(False)
        self.memory.set(p in self.manager.remember)
        self.details.set(False)
        self.clear_files()
        self.latest = self.revision = self.taskrev = None
        self.prompt.delete("1.0", "end")
        self.welcome()
        self.refresh_tasks()

    def edits(self):
        if not self.auto.get():
            for t in self.manager.tasks.copy().values():
                if self.in_context(t) and t.status not in FINAL:
                    t.auto = False

    def remember(self):
        if self.maintenance:
            return
        try:
            vault.opt_in(self.project, self.memory.get())
            self.manager.remember = vault.enabled()
        except Exception as exc:
            self.memory.set(self.project in self.manager.remember)
            return messagebox.showerror("Project memory", str(exc), parent=self.win)
        if not self.memory.get():
            for t in self.manager.tasks.copy().values():
                if self.in_context(t) and t.status not in FINAL:
                    t.memory = False

    def server(self):
        if self.api:
            self.api.shutdown()
            self.api.server_close()
            self.api = None
        if self.maintenance:
            self.serving.set(False)
        if self.serving.get():
            try:
                from .api import start

                self.api = start(self.manager)
            except Exception as exc:
                self.serving.set(False)
                messagebox.showerror("API unavailable", str(exc))

    def run(self, event=None):
        try:
            prompt = self.prompt.get("1.0", "end").strip()
            if self.maintenance:
                self.latest = self.manager.submit(
                    ROOT,
                    prompt,
                    maintenance=True,
                    save_chat=self.chat_available,
                    thinking=self.thinking.get(),
                    token_budget=self.token_budgets[self.token_setting.get()],
                    attachments=list(self.attachments),
                )
            else:
                self.latest = self.manager.submit(
                    self.project,
                    prompt,
                    save_chat=self.chat_available,
                    thinking=self.thinking.get(),
                    token_budget=self.token_budgets[self.token_setting.get()],
                    restricted=self.restricted.get(),
                    attachments=list(self.attachments),
                    auto=self.auto.get(),
                )
            self.prompt.delete("1.0", "end")
            self.clear_files()
            self.details.set(False)
            self.refresh_tasks()
        except Exception as exc:
            messagebox.showerror("Cannot submit", str(exc))
        return "break"

    def choose(self, *args):
        if self.tasks.curselection():
            self.latest = self.taskkeys[self.tasks.curselection()[0]]
            self.refresh_tasks()

    def stop(self):
        if self.latest and self.latest.status not in FINAL:
            self.latest.cancel.set()
            if self.latest.status == "running":
                self.manager.desktop.disarm()

    def pause(self):
        if self.latest and self.latest.status not in FINAL:
            event = self.latest.pause
            (event.clear if event.is_set() else event.set)()

    def undo(self):
        key = simpledialog.askstring(
            "Restore checkpoint", "Paste the undo ID from the activity log."
        )
        if key:
            try:
                messagebox.showinfo(
                    "Restored", workspace.undo(self.project, key.strip())
                )
            except Exception as exc:
                messagebox.showerror("Undo", str(exc))

    def popup(self, title):
        w = tk.Toplevel(self.win, bg=BG)
        w.title(title)
        w.geometry("810x540")
        w.minsize(510, 360)
        label(w, title, INK, ("Segoe UI", 13, "bold")).pack(fill="x", padx=16, pady=14)
        box = area(w, height=8)
        box.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        return w, box

    def unlock_memory(self):
        code = simpledialog.askstring(
            "Unlock memory",
            "Enter the memory passphrase to unlock on this account. Cancel to continue without memory."
            if vault.has_passphrase()
            else "Enter the transfer key shown in Project history on the original PC. Cancel to continue without memory.",
            show="*",
            parent=self.win,
        )
        if not code:
            return False
        try:
            vault.unlock(code)
            self.chat_available = True
            self.manager.remember = vault.enabled()
            return True
        except Exception as exc:
            messagebox.showerror("Cannot unlock memory", str(exc), parent=self.win)
            return False

    def history(self):
        if self.maintenance:
            return
        p = self.project
        try:
            entries = vault.catalog()
        except vault.Locked:
            if self.unlock_memory():
                self.memory.set(p in self.manager.remember)
                self.restore_chats(p)
                self.restore_chats(ROOT, True)
                self.refresh_tasks()
                self.history()
            return
        except Exception as exc:
            return messagebox.showerror("Memory unavailable", str(exc), parent=self.win)
        w, box = self.popup("Project memory • " + p.name)
        display(
            box,
            "\n\n".join(x["goal"] + "\n" + x["result"] for x in workspace.memory(p))
            or "No saved history for this folder.",
        )
        label(w, str(vault.location()), DIM).pack(pady=3)

        def clear():
            if self.busy():
                return messagebox.showinfo(
                    "Active tasks", "Stop active tasks first.", parent=w
                )
            if messagebox.askyesno(
                "Clear history",
                "Delete this project’s saved conversations and symbol map?",
                parent=w,
            ):
                workspace.memory(p, clear=True)
                self.restore_chats(p)
                self.latest = self.revision = self.taskrev = None
                self.welcome()
                self.refresh_tasks()
                w.destroy()

        def show_key():
            if not messagebox.askyesno(
                "Private transfer key",
                "Anyone with this key and the file can read all saved projects. Show the key?",
                parent=w,
            ):
                return
            try:
                code = vault.transfer_key()
            except Exception as exc:
                return messagebox.showerror("Transfer key", str(exc), parent=w)
            _, text = self.popup("Transfer key • Keep private")
            display(
                text,
                "Keep this key separate from memory.mbot. Close both apps before moving the file. Enter this key when prompted on a new Windows account.\n\n"
                + code,
            )

        row = bar(w, padx=12, pady=8)
        button(row, "Clear history", clear).pack(side="left")

        def change_phrase():
            if self.busy():
                return messagebox.showinfo(
                    "Active tasks", "Stop active tasks first.", parent=w
                )
            phrase = simpledialog.askstring(
                "Memory passphrase",
                "Enter a private passphrase of at least 12 characters. You will need it on another PC. This Windows account will still unlock automatically.",
                show="*",
                parent=w,
            )
            if phrase is None:
                return
            again = simpledialog.askstring(
                "Memory passphrase", "Repeat the new passphrase.", show="*", parent=w
            )
            if again is None:
                return
            try:
                vault.set_passphrase(phrase, again)
            except Exception as exc:
                return messagebox.showerror("Passphrase unchanged", str(exc), parent=w)
            messagebox.showinfo(
                "Memory protected",
                "Passphrase verified. Previous keys no longer unlock this file. Backups still use their original keys.",
                parent=w,
            )
            w.destroy()

        protected = vault.has_passphrase()
        button(
            row, "Change passphrase" if protected else "Set passphrase", change_phrase
        ).pack(side="right")
        if not protected and vault.location().exists():
            button(row, "Show transfer key", show_key).pack(side="right", padx=8)
        choices = [key for key in entries if key != vault.identifier(p)]
        if choices:
            line = bar(w, padx=12, pady=8)
            options = select(
                line,
                [
                    f"{entries[k]['entries']} chats · {entries[k]['path'] or k[:12]}"
                    for k in choices
                ],
                44,
            )

            def link():
                if self.busy():
                    return messagebox.showinfo(
                        "Active tasks", "Stop active tasks first.", parent=w
                    )
                if not messagebox.askyesno(
                    "Moved project",
                    f"Reassign the selected history to {p}? Only do this for the same project in a new location.",
                    parent=w,
                ):
                    return
                try:
                    vault.relink(choices[options.current()], p)
                    self.restore_chats(p)
                    self.refresh_tasks()
                    self.manager.remember = vault.enabled()
                    self.memory.set(p in self.manager.remember)
                except Exception as exc:
                    return messagebox.showerror("Cannot relink", str(exc), parent=w)
                w.destroy()
                self.history()

            button(line, "Relink moved project", link).pack(side="right")

    def inventory(self):
        w, box = self.popup("USB and serial devices")
        display(box, "Scanning…")

        def scan():
            try:
                msg = json.dumps(devices.inventory(), indent=2)
            except Exception as exc:
                msg = str(exc)
            self.actions.put(lambda: display(box, msg) if w.winfo_exists() else None)

        threading.Thread(target=scan, daemon=True).start()

    def models(self):
        if self.model_window and self.model_window.win.winfo_exists():
            self.model_window.win.deiconify()
            self.model_window.win.lift()
            return
        try:
            data = models.registry()
            self.model_window = ModelWindow(self, data)
        except Exception as exc:
            messagebox.showerror("Models unavailable", str(exc), parent=self.win)

    def approve(self, t, title, detail):
        done = threading.Event()
        result = []

        def eligible():
            return not (
                self.closing
                or t.cancel.is_set()
                or not self.in_context(t)
                or t.status in FINAL
            )

        def show():
            if not eligible():
                done.set()
                return
            w, box = self.popup(
                "Maintain mananbot  /  " + title if self.maintenance else title
            )
            self.pending_approvals.add(w)
            display(
                box, "Project: " + str(t.root) + "\nTask: " + t.prompt + "\n\n" + detail
            )
            box.see("1.0")

            def finish(value):
                if not done.is_set():
                    result.append(value and eligible())
                    self.pending_approvals.discard(w)
                    done.set()
                if w.winfo_exists():
                    w.destroy()

            def check():
                if not eligible():
                    finish(False)
                elif not done.is_set():
                    w.after(100, check)

            w.after(100, check)
            w.bind("<Escape>", lambda event: finish(False))

            line = bar(w, pady=12, padx=12)
            button(line, "Deny", lambda: finish(False)).pack(side="right")
            button(line, "Allow once", lambda: finish(True), True).pack(
                side="right", padx=16
            )
            w.protocol("WM_DELETE_WINDOW", lambda: finish(False))
            w.transient(self.win)
            w.grab_set()

        self.actions.put(show)
        while not done.wait(0.2):
            if t.cancel.is_set():
                return False
        return bool(result and result[0] and not t.cancel.is_set())

    def ask_user(self, t, question):
        done = threading.Event()
        result = []

        def eligible():
            return (
                not self.closing
                and not t.cancel.is_set()
                and t.status == "waiting_input"
                and self.in_context(t)
            )

        def show():
            if not eligible():
                done.set()
                return
            while eligible():
                answer = simpledialog.askstring(
                    "Clarification needed",
                    "Task: "
                    + t.prompt
                    + "\n\n"
                    + question
                    + "\n\nCancel to stop this task.",
                    parent=self.win,
                )
                if answer is None:
                    result.append(None)
                    done.set()
                    return
                if answer.strip() and len(answer) <= 18000:
                    result.append(answer)
                    done.set()
                    return
                messagebox.showwarning(
                    "Answer required",
                    "Enter an answer of at most 18000 characters, or cancel to stop the task.",
                    parent=self.win,
                )
            done.set()

        self.actions.put(show)
        while not done.wait(0.2):
            if t.cancel.is_set():
                return None
        return result[0] if result else None

    def tick(self):
        if self.closing:
            return
        try:
            while not self.actions.empty():
                self.actions.get_nowait()()
            engine = self.manager.engine
            if self.manager.desktop.armed:
                self.status.configure(text="PC control  ·  Ctrl+Alt+F8 to stop", fg=RED)
            else:
                text = (
                    f"{engine.role}  ·  {engine.stats.get('tps', 0)} tok/s"
                    if engine.role
                    else "Local  ·  idle"
                )
                self.status.configure(text=text, fg=MINT)
            if time.monotonic() >= self.next_sample:
                self.next_sample = time.monotonic() + 1.5
                text = f"CPU {psutil.cpu_percent():3.0f}%   RAM {psutil.virtual_memory().percent:3.0f}%"
                sample = self.gpu.read()
                if sample:
                    load, used, total = sample
                    text += f"\nGPU {load:3}%   VRAM {used:.1f}/{total:.1f} GiB"
                else:
                    text += "\nGPU counters unavailable"
                self.metrics["text"] = text
            self.refresh_tasks()
        finally:
            if not self.closing:
                self.timer = self.win.after(350, self.tick)

    def refresh_tasks(self):
        tasks = [
            t
            for t in reversed(self.manager.tasks.copy().values())
            if self.in_context(t)
        ]
        rev = [(t.id, state(t)) for t in tasks]
        if rev != getattr(self, "taskrev", None):
            self.taskrev = rev
            self.taskkeys = tasks
            pending = sum(t.status not in FINAL for t in tasks)
            self.queue_title["text"] = f"TASKS    {pending} ACTIVE  /  {len(tasks)}"
            self.tasks.delete(0, "end")
            if not any(t is self.latest for t in tasks):
                self.latest = tasks[0] if tasks else None
            for i, t in enumerate(tasks):
                summary = " ".join(t.prompt.split())[:26]
                self.tasks.insert("end", f" {state(t)}   {summary}")
                if t.status == "failed":
                    self.tasks.itemconfigure(i, foreground=RED)
                if t is self.latest:
                    self.tasks.selection_set(i)
                    self.tasks.see(i)
        t = self.latest
        phase = getattr(t, "phase", "")
        new = (
            (
                t.id,
                len(t.events),
                state(t),
                t.tokens,
                phase,
                getattr(t, "attempt", 0),
                self.details.get(),
                tuple(job["status"] for job in t.jobs),
            )
            if t
            else ()
        )
        if new == self.revision:
            return
        available = t and t.status not in FINAL and not t.cancel.is_set()
        self.stop_button["state"] = "normal" if available else "disabled"
        self.pause_button["state"] = (
            "normal" if available and t.status != "waiting_input" else "disabled"
        )
        self.pause_button["text"] = (
            "Resume" if available and t.pause.is_set() else "Pause"
        )
        running = bool(t and state(t) == "running")
        if running != self.moving:
            self.moving = running
            self.workbar.start(35) if running else self.workbar.stop()
        if image_output(t):
            if not self.preview_button.winfo_manager():
                self.preview_button.pack(side="right", before=self.stop_button, padx=3)
        else:
            self.preview_button.pack_forget()
        current = STAGE_INDEX.get(phase)
        for i, widget in enumerate(self.stages):
            active = i == current and t and t.status not in FINAL
            widget.configure(
                bg=MINT if active else CARD,
                fg=BG if active else MINT if t and t.status == "done" else DIM,
            )
        if not t:
            self.activity.configure(text="Ready", fg=DIM)
            self.revision = ()
            return
        self.activity.configure(
            text=progress(t), fg=RED if t.status == "failed" else MINT
        )
        y1, y2 = self.log.yview()
        preserve = (
            self.revision
            and self.revision[0] == t.id
            and self.revision[6] == self.details.get()
            and y2 < 0.99
        )
        self.revision = new
        if self.details.get():
            display(self.log, task_text(t, True))
        else:
            turns = [t]
            if self.maintenance:
                previous = tasks[
                    next((i for i, item in enumerate(tasks) if item is t), len(tasks))
                    + 1 :
                ]
                turns = list(
                    reversed([old for old in previous if old.status in FINAL][:4])
                ) + [t]
            messages = [task_text(item) for item in turns]
            display(self.log, "\n\n".join(messages))
            start = 1
            for item, msg in zip(turns, messages):
                self.log.tag_add("user", f"{start}.0", f"{start}.end")
                if item.status == "done":
                    line = start + item.prompt.count("\n") + 3
                    if item.attachments:
                        line += len(item.attachments) + 2
                    self.log.tag_add("speaker", f"{line}.0", f"{line}.end")
                    if (
                        item is t
                        and not preserve
                        and self.log.dlineinfo(f"{line}.0") is None
                    ):
                        self.log.yview(f"{line}.0")
                start += msg.count("\n") + 2
        if preserve:
            self.log.yview_moveto(y1)

    def close(self):
        if (
            self.model_window
            and self.model_window.busy
            and not messagebox.askyesno(
                "Download in progress",
                "Close and interrupt the model download?",
                parent=self.win,
            )
        ):
            return
        self.closing = True
        self.win.after_cancel(self.timer)
        self.workbar.stop()
        self.gpu.close()
        self.serving.set(False)
        self.server()
        self.manager.close()
        self.win.destroy()


def installed(entry):
    path = models.path(entry)
    try:
        return path.is_file() and path.stat().st_size == entry["size"]
    except OSError:
        return False


class ModelWindow:
    """Manage one registry at a time. Only user-confirmed requests leave the PC."""

    def __init__(self, panel, data):
        self.panel = panel
        self.busy = False
        self.win = win = tk.Toplevel(panel.win, bg=BG)
        win.title("Model library   /   mananbot")
        win.geometry("900x610")
        win.minsize(720, 500)
        win.protocol("WM_DELETE_WINDOW", self.hide)
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=20, pady=18)
        heading = bar(body, pady=(0, 12))
        label(heading, "Model library", INK, ("Segoe UI", 16, "bold")).pack(side="left")
        self.summary = label(heading, "", DIM, MONO)
        self.summary.pack(side="right")
        pane = tk.Frame(body, bg=PANEL)
        pane.pack(fill="both", expand=True)
        cols = ["Model", "Assigned to", "Size", "Status"]
        self.tree = tree = ttk.Treeview(
            pane, columns=cols, show="headings", height=6, selectmode="browse"
        )
        scroll = ttk.Scrollbar(pane, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        for col, width in zip(cols, [225, 210, 100, 100]):
            tree.heading(col, text=col, anchor="w")
            tree.column(col, width=width, minwidth=75)
        tree.tag_configure("missing", foreground=RED)
        tree.bind("<<TreeviewSelect>>", self.select)
        self.detail = label(body, "", DIM, MONO)
        self.detail.pack(fill="x", pady=(12, 6))
        self.detail.configure(height=2, justify="left")
        line = bar(body, pady=5)
        self.install = button(
            line, "Install selected", lambda: self.download("install"), True
        )
        self.install.pack(side="left")
        label(line, "   Select a model above, then assign it to a role.", DIM).pack(
            side="left"
        )
        line = bar(body, pady=5)
        label(line, "Role   ", DIM).pack(side="left")
        self.role = select(line, list(data["roles"]), 16)
        self.role.bind("<<ComboboxSelected>>", self.pick_role)
        self.assign = button(line, "Assign selected", lambda: self.change("assign"))
        self.upgrade = button(line, "Upgrade role", lambda: self.download("update"))
        self.rollback = button(line, "Roll back", lambda: self.change("rollback"))
        for b in [self.assign, self.upgrade, self.rollback]:
            b.pack(side="left", padx=3)
        self.bar = ttk.Progressbar(body)
        self.bar.pack(fill="x", pady=(10, 3))
        self.status = label(
            body, "Choose a role to highlight its current model.", DIM, MONO
        )
        self.status.pack(fill="x")
        self.refresh(data)

    def hide(self):
        if self.busy:
            self.win.withdraw()
        else:
            self.win.destroy()

    def refresh(self, data):
        self.data = data
        self.tree.delete(*self.tree.get_children())
        missing, total = 0, 0
        for key, entry in data["models"].items():
            roles = [
                role for role, history in data["roles"].items() if key == history[-1]
            ]
            ready = installed(entry)
            if not ready:
                missing += 1
                total += entry["size"]
            self.tree.insert(
                "",
                "end",
                iid=key,
                values=(
                    key,
                    ", ".join(roles) or "—",
                    f"{entry['size'] / 1e9:.2f} GB",
                    "Ready" if ready else "Missing",
                ),
                tags=() if ready else ("missing",),
            )
        self.summary["text"] = (
            f"{missing} missing   ·   {total / 1e9:.2f} GB to install"
            if missing
            else "All models installed"
        )
        self.pick_role()

    def pick_role(self, event=None):
        key = self.data["roles"][self.role.get()][-1]
        self.tree.selection_set(key)
        self.tree.see(key)
        self.select()

    def select(self, event=None):
        if not self.tree.selection():
            return
        name = self.tree.selection()[0]
        entry = self.data["models"][name]
        self.detail["text"] = entry.get("repo", "Local import") + "\n" + entry["file"]
        history = self.data["roles"][self.role.get()]
        key = history[-1]
        remote = "repo" in self.data["models"][key]
        ready = installed(entry)
        for b, enabled in [
            (self.install, not ready and "repo" in entry),
            (
                self.assign,
                name != key and ready and models.compatible(self.role.get(), entry),
            ),
            (self.rollback, len(history) > 1),
            (self.upgrade, remote and installed(self.data["models"][key])),
        ]:
            b["state"] = "normal" if enabled and not self.busy else "disabled"

    def change(self, action):
        if self.busy:
            return
        role = self.role.get()
        args = (role, self.tree.selection()[0]) if action == "assign" else (role,)
        try:
            models.command(action, *args)
            self.refresh(models.registry())
            self.status.configure(
                text=f"Updated {role}. Changes apply on its next request.", fg=MINT
            )
        except Exception as exc:
            messagebox.showerror("Cannot change role", str(exc), parent=self.win)

    def download(self, action):
        if self.busy:
            return
        update = action == "update"
        role = self.role.get()
        name = self.data["roles"][role][-1] if update else self.tree.selection()[0]
        entry = self.data["models"][name]
        if "repo" not in entry:
            return
        question = (
            f"Check for an upgrade to {role} and activate the latest revision if available?"
            if update
            else f"Install {name}?"
        )
        if not messagebox.askyesno(
            "Connect to Hugging Face?",
            question
            + "\n\n"
            + entry["repo"]
            + "\n"
            + entry["file"]
            + f"\n\nCurrent revision: {entry['size'] / 1e9:.2f} GB."
            + (" New size may differ." if update else ""),
            parent=self.win,
        ):
            return
        self.busy = True
        self.role.configure(state="disabled")
        self.select()
        self.status.configure(text=f"Checking {name}…", fg=MINT)
        self.bar.configure(mode="indeterminate" if update else "determinate", value=0)
        if update:
            self.bar.start(45)
        else:
            self.poll(entry)

        def worker():
            error = None
            try:
                models.command(action, role if update else name)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            self.panel.actions.put(lambda: self.complete(role, name, update, error))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self, entry):
        if not self.busy:
            return
        try:
            size = models.path(entry).with_suffix(".part").stat().st_size
        except OSError:
            size = 0
        if size or installed(entry):
            self.bar["value"] = min(100, size / entry["size"] * 100)
            self.status["text"] = (
                "Verifying download…"
                if size >= entry["size"] or installed(entry)
                else f"Downloading   {size / 1e9:.2f} / {entry['size'] / 1e9:.2f} GB"
            )
        self.poll_timer = self.win.after(400, self.poll, entry)

    def complete(self, role, name, update, error):
        self.busy = False
        if not update:
            self.win.after_cancel(self.poll_timer)
        self.bar.stop()
        self.bar.configure(mode="determinate", value=0 if error else 100)
        self.role.configure(state="readonly")
        try:
            self.refresh(models.registry())
            if not update:
                self.tree.selection_set(name)
                self.tree.see(name)
                self.select()
        except Exception as exc:
            error = str(exc)
        if error:
            self.status.configure(
                text="Operation failed. Check disk space and connectivity.", fg=RED
            )
            parent = self.panel.win if self.win.state() == "withdrawn" else self.win
            messagebox.showerror("Model operation failed", error, parent=parent)
        else:
            text = f"{name} installed."
            if update:
                current = self.data["roles"][role][-1]
                text = (
                    f"{role} already current."
                    if current == name
                    else f"Updated {role} to {current}."
                )
            self.status.configure(text=text, fg=MINT)


def launch(project):
    ctypes.windll.user32.SetProcessDPIAware()
    win = tk.Tk()
    Panel(win, project)
    win.mainloop()

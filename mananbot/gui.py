"""Native Windows control panel. All Tk work stays on the main thread."""

import ctypes
import json
import queue
import re
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from tkinter.scrolledtext import ScrolledText
import psutil
from .agent import Manager
from . import models, workspace, devices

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
    tk.Checkbutton(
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
    ).pack(side="left", padx=4)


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
    return "paused" if task.pause.is_set() else task.status


def progress(task):
    """Only report delegation counts actually announced by the planner."""
    steps = [
        match[1]
        for event in task.events
        if (match := re.match(r"^\d\d:\d\d:\d\d  └ (\d+/\d+) ", event))
    ]
    agent = next(
        (
            event[10:].split()[0]
            for event in reversed(task.events)
            if event.endswith(" • inference")
        ),
        task.mode,
    )
    parts = [state(task).upper(), agent]
    if steps:
        parts.append("subtask " + steps[-1])
    parts.append(f"{task.tokens:,} tokens")
    return "   ·   ".join(parts)


def style(win):
    theme = ttk.Style(win)
    theme.theme_use("clam")
    theme.configure(".", font=FONT, background=CARD, foreground=INK, borderwidth=0)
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
        self.manager = Manager([project], self.approve)
        self.project = project = project.resolve(strict=True)
        self.api = None
        self.latest = None
        self.revision = None
        self.memory = tk.BooleanVar()
        self.auto = tk.BooleanVar()
        self.serving = tk.BooleanVar()
        self.saved = workspace.profile() / "memory-projects.bin"
        if self.saved.exists():
            try:
                self.manager.remember = {
                    Path(x)
                    for x in json.loads(workspace.decrypt(self.saved.read_bytes()))
                }
            except Exception as exc:
                messagebox.showerror("Project memory unavailable", str(exc), parent=win)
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
        for name, fn in [
            ("＋   Open project", self.open),
            ("Models & routing", self.models),
            ("USB inventory", self.inventory),
            ("Project history", self.history),
        ]:
            button(side, name, fn).pack(fill="x", padx=16, pady=3)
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
        toggle(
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
        body.pack(fill="both", expand=True, padx=24, pady=22)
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
        self.path = label(body, str(project), DIM, MONO)
        self.path.pack(fill="x", pady=(4, 18))
        line = bar(body, pady=(0, 10))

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
        self.activity = label(line, "ACTIVITY", DIM, MONO)
        self.activity.pack(side="left", expand=True, fill="x")
        self.workbar = ttk.Progressbar(body, mode="indeterminate")
        self.workbar.pack(fill="x")
        self.moving = False
        self.log = area(body, height=9)
        self.log.pack(fill="both", expand=True)
        display(
            self.log,
            "Ready. Choose a project and describe a task.\n\nAuto routes work by complexity. Ask uses no tools.\nRestricted disables shell commands, PC control and device access.\nDesktop requires approval and expires after five minutes.\nCtrl+Alt+F8 stops desktop control.",
        )
        label(body, "NEW TASK", DIM, MONO).pack(fill="x", pady=(16, 8))
        self.prompt = area(body, height=4)
        self.prompt.pack(fill="x")
        self.prompt.bind("<Control-Return>", self.run)
        line = bar(body, pady=(14, 0))
        self.mode = select(
            line,
            [
                "auto",
                "ask",
                "restricted",
                "worker",
                "coder",
                "architect",
                "device",
                "desktop",
            ],
        )
        toggle(line, "Project memory", self.memory, self.remember)
        toggle(line, "Auto-apply edits", self.auto, self.edits)
        button(line, "Run   Ctrl ↵", self.run, True).pack(side="right")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    def set_profile(self, event=None):
        # The engine re-evaluates its load configuration on the next request.
        self.manager.engine.profile = self.profile.get()

    def open(self):
        folder = filedialog.askdirectory(mustexist=True, parent=self.win)
        if folder:
            self.switch(folder)

    def switch(self, folder):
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
        if self.prompt.get("1.0", "end-1c").strip() and not messagebox.askyesno(
            "Switch project",
            "Discard the current draft and switch projects?",
            parent=self.win,
        ):
            return
        if self.api:
            self.serving.set(False)
            self.server()
        if any(t.status not in FINAL for t in self.manager.tasks.copy().values()):
            return messagebox.showinfo(
                "Active tasks",
                "Stop or finish pending tasks before switching projects.",
                parent=self.win,
            )
        self.project = p
        self.manager.roots = {p}
        self.title["text"] = p.name
        self.path["text"] = str(p)
        self.auto.set(False)
        self.memory.set(p in self.manager.remember)
        self.mode.set("auto")
        self.latest = self.revision = self.taskrev = None
        self.prompt.delete("1.0", "end")
        display(self.log, "Ready.")
        self.refresh_tasks()

    def edits(self):
        if not self.auto.get():
            for t in self.manager.tasks.copy().values():
                if t.root == self.project and t.status not in FINAL:
                    t.auto = False

    def remember(self):
        group = self.manager.remember.copy()
        (group.add if self.memory.get() else group.discard)(self.project)
        try:
            tmp = self.saved.with_suffix(".tmp")
            tmp.write_bytes(
                workspace.protect(json.dumps([str(p) for p in group]).encode())
            )
            tmp.replace(self.saved)
        except Exception as exc:
            self.memory.set(self.project in self.manager.remember)
            return messagebox.showerror("Project memory", str(exc), parent=self.win)
        self.manager.remember = group
        if not self.memory.get():
            for t in self.manager.tasks.copy().values():
                if t.root == self.project and t.status not in FINAL:
                    t.memory = False

    def server(self):
        if self.api:
            self.api.shutdown()
            self.api.server_close()
            self.api = None
        if self.serving.get():
            try:
                from .api import start

                self.api = start(self.manager)
            except Exception as exc:
                self.serving.set(False)
                messagebox.showerror("API unavailable", str(exc))

    def run(self, event=None):
        mode = self.mode.get()
        try:
            self.latest = self.manager.submit(
                self.project,
                self.prompt.get("1.0", "end").strip(),
                mode == "ask",
                mode="auto" if mode == "ask" else mode,
                auto=self.auto.get(),
            )
            self.prompt.delete("1.0", "end")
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
            if self.latest.mode == "desktop" and self.latest.status == "running":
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

    def history(self):
        p = self.project
        w, box = self.popup("Project memory • " + p.name)
        display(
            box,
            "\n\n".join(x["goal"] + "\n" + x["result"] for x in workspace.memory(p))
            or "No saved history.",
        )

        def clear():
            if messagebox.askyesno(
                "Clear history", "Delete this project’s saved conversations?", parent=w
            ):
                workspace.memory(p, clear=True)
                w.destroy()

        button(w, "Clear history", clear).pack(pady=10)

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

        def show():
            if (
                self.closing
                or t.cancel.is_set()
                or t.root != self.project
                or t.status in FINAL
            ):
                done.set()
                return
            w, box = self.popup(title)
            display(
                box, "Project: " + str(t.root) + "\nTask: " + t.prompt + "\n\n" + detail
            )
            box.see("1.0")

            def finish(value):
                if not done.is_set():
                    result.append(
                        value and not t.cancel.is_set() and t.root == self.project
                    )
                    done.set()
                if w.winfo_exists():
                    w.destroy()

            def check():
                if (
                    self.closing
                    or t.cancel.is_set()
                    or t.root != self.project
                    or t.status in FINAL
                ):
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
            if t.root == self.project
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
        available = t and t.status not in FINAL and not t.cancel.is_set()
        self.stop_button["state"] = self.pause_button["state"] = (
            "normal" if available else "disabled"
        )
        self.pause_button["text"] = (
            "Resume" if available and t.pause.is_set() else "Pause"
        )
        running = bool(t and state(t) == "running")
        if running != self.moving:
            self.moving = running
            self.workbar.start(35) if running else self.workbar.stop()
        if not t:
            self.activity.configure(text="ACTIVITY", fg=DIM)
            return
        new = (t.id, len(t.events), state(t), t.tokens)
        if new != self.revision:
            self.activity.configure(
                text=progress(t), fg=RED if t.status == "failed" else MINT
            )
            y1, y2 = self.log.yview()
            preserve = self.revision and self.revision[0] == t.id and y2 < 0.99
            self.revision = new
            display(
                self.log, t.prompt + "\n\n" + "\n".join(t.events) + "\n\n" + t.result
            )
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
        win.title("Models & routing   /   mananbot")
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

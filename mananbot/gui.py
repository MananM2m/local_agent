"""Native Windows control panel. All Tk work stays on the main thread."""

import ctypes, queue, threading, json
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


def display(box, msg):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("end", msg)
    box.configure(state="disabled")
    box.see("end")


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


class Panel:
    def __init__(self, win, project):
        self.win = win
        win.title("mananbot    /    Local workspace")
        win.geometry("1150x770")
        win.minsize(980, 660)
        win.configure(bg=BG)
        self.actions = queue.Queue()
        self.manager = Manager([project], self.approve)
        self.project = project
        self.api = None
        self.latest = None
        self.revision = None
        self.memory = tk.BooleanVar()
        self.auto = tk.BooleanVar()
        self.serving = tk.BooleanVar()
        self.saved = workspace.profile() / "memory-projects.bin"
        if self.saved.exists():
            self.manager.remember = {
                Path(x) for x in json.loads(workspace.decrypt(self.saved.read_bytes()))
            }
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
        label(side, "TASKS", DIM, MONO).pack(fill="x", padx=18, pady=(22, 8))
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
        self.tasks.pack(fill="both", expand=True, padx=12)
        self.taskkeys = []
        self.tasks.bind("<<ListboxSelect>>", self.choose)
        toggle(
            bar(side, padx=12, pady=6),
            "VS Code API  ·  8765",
            self.serving,
            self.server,
        )
        self.metrics = label(side, "", DIM, MONO)
        self.metrics.pack(fill="x", padx=16, pady=(5, 18))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=22)
        line = bar(body)
        self.title = label(line, project.name, INK, ("Segoe UI", 16, "bold"))
        self.title.pack(side="left")
        button(
            line,
            "Release VRAM",
            lambda: threading.Thread(
                target=self.manager.engine.close, daemon=True
            ).start(),
        ).pack(side="right")
        self.status = label(line, "", MINT, MONO)
        self.status.pack(side="right", padx=12)
        self.path = label(body, str(project), DIM, MONO)
        self.path.pack(fill="x", pady=(4, 18))
        line = bar(body, pady=(0, 10))
        label(line, "ACTIVITY", DIM, MONO).pack(side="left")
        for name, fn in [
            ("Stop", self.stop),
            ("Pause / resume", self.pause),
            ("Undo edit", self.undo),
        ]:
            button(line, name, fn).pack(side="right", padx=3)
        self.log = area(body, height=9)
        self.log.pack(fill="both", expand=True)
        display(
            self.log,
            "Ready. Choose a project and describe a task.\n\nAuto routes work by complexity. Ask uses no tools.\nDesktop requires approval and expires after five minutes.\nCtrl+Alt+F8 stops desktop control.",
        )
        label(body, "NEW TASK", DIM, MONO).pack(fill="x", pady=(16, 8))
        self.prompt = area(body, height=5)
        self.prompt.pack(fill="x")
        self.prompt.bind("<Control-Return>", self.run)
        line = bar(body, pady=(14, 0))
        self.mode = select(
            line, ["auto", "ask", "worker", "coder", "architect", "device", "desktop"]
        )
        toggle(line, "Project memory", self.memory, self.remember)
        toggle(line, "Auto-apply edits", self.auto)
        button(line, "Run   Ctrl ↵", self.run, True).pack(side="right")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    def open(self):
        folder = filedialog.askdirectory(mustexist=True)
        if not folder:
            return
        p = Path(folder).resolve()
        if str(p).startswith("\\\\") or p == Path(p.anchor):
            return messagebox.showerror("Project", "Select a local project folder.")
        self.project = p
        self.manager.roots.add(p)
        self.title["text"] = p.name
        self.path["text"] = str(p)
        self.auto.set(False)
        self.memory.set(p in self.manager.remember)
        self.latest = None
        self.revision = None
        display(self.log, "Ready.")

    def remember(self):
        group = self.manager.remember
        (group.add if self.memory.get() else group.discard)(self.project)
        self.saved.write_bytes(
            workspace.protect(json.dumps([str(p) for p in group]).encode())
        )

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
        except Exception as exc:
            messagebox.showerror("Cannot submit", str(exc))
        return "break"

    def choose(self, *args):
        if self.tasks.curselection():
            self.latest = self.taskkeys[self.tasks.curselection()[0]]

    def stop(self):
        if self.latest:
            self.latest.cancel.set()
            if self.latest.mode == "desktop":
                self.manager.desktop.disarm()

    def pause(self):
        if self.latest:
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
        label(w, title, INK, ("Segoe UI", 13, "bold")).pack(fill="x", padx=16, pady=14)
        box = area(w)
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
        w, box = self.popup("Model assignments")
        line = bar(w, padx=14, pady=10)
        role = select(line, list(models.DEFAULTS), 16)
        name = select(line, list(models.registry()["models"]), 19)

        def update(op=None):
            try:
                if op == "assign":
                    models.assign(role.get(), name.get())
                if op == "rollback":
                    models.command("rollback", role.get())
                d = models.registry()
                info = []
                for key, stack in d["roles"].items():
                    e = d["models"][stack[-1]]
                    info.append(
                        f"{key:17} {stack[-1]}   {e['size'] / 1e9:.2f} GB   "
                        + ("ready" if models.path(e).is_file() else "missing")
                        + "\n"
                        + e["file"]
                    )
                display(box, "\n\n".join(info))
                box.see("1.0")
            except Exception as exc:
                messagebox.showerror("Models", str(exc), parent=w)

        button(line, "Assign", lambda: update("assign")).pack(side="left")
        button(line, "Roll back", lambda: update("rollback")).pack(side="left", padx=6)
        profile = select(line, ["balanced", "quiet", "fast"], 10)
        profile.set(self.manager.engine.profile)
        profile.bind(
            "<<ComboboxSelected>>",
            lambda e: setattr(self.manager.engine, "profile", profile.get()),
        )
        update()

    def approve(self, t, title, detail):
        done = threading.Event()
        result = []

        def show():
            if t.cancel.is_set():
                return
            w, box = self.popup(title)
            display(
                box, "Project: " + str(t.root) + "\nTask: " + t.prompt + "\n\n" + detail
            )
            box.see("1.0")

            def finish(value):
                result.append(value)
                done.set()
                w.destroy()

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
        return result[0]

    def tick(self):
        while not self.actions.empty():
            self.actions.get_nowait()()
        engine = self.manager.engine
        self.status["text"] = (
            f"{engine.role or 'idle'}    {engine.stats.get('tps', 0)} tok/s"
        )
        self.metrics["text"] = (
            f"CPU {psutil.cpu_percent():.0f}%    RAM {psutil.virtual_memory().percent:.0f}%"
        )
        tasks = [
            t
            for t in reversed(list(self.manager.tasks.values()))
            if t.root == self.project
        ]
        rev = [(t.id, t.status, t.pause.is_set()) for t in tasks]
        if rev != getattr(self, "taskrev", None):
            self.taskrev = rev
            self.taskkeys = tasks
            self.tasks.delete(0, "end")
            if tasks and (not self.latest or self.latest not in tasks):
                self.latest = tasks[0]
            for i, t in enumerate(tasks):
                self.tasks.insert(
                    "end",
                    f" {'paused' if t.pause.is_set() else t.status}   {t.prompt[:23]}",
                )
                if t is self.latest:
                    self.tasks.selection_set(i)
        t = self.latest
        if t:
            new = (t.id, len(t.events), t.status)
            if new != self.revision:
                self.revision = new
                display(
                    self.log,
                    t.prompt + "\n\n" + "\n".join(t.events) + "\n\n" + t.result,
                )
        self.win.after(450, self.tick)

    def close(self):
        self.serving.set(False)
        self.server()
        self.manager.close()
        self.win.destroy()


def launch(project):
    ctypes.windll.user32.SetProcessDPIAware()
    win = tk.Tk()
    Panel(win, project)
    win.mainloop()

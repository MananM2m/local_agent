"""mananbot command line."""

import argparse, json, sys, time
from pathlib import Path
from . import models
from .agent import Manager
from .workspace import undo, memory
from .runtime import Engine


def approve(t, title, detail):
    print("\n", title, "\nProject", t.root, "\n", detail)
    try:
        return input("Type allow to approve this action > ").strip() == "allow"
    except EOFError:
        return False


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    cli = argparse.ArgumentParser(
        prog="mananbot", description="Private local developer agents"
    )
    cli.add_argument(
        "--root", type=Path, default=Path.cwd(), help="trusted project directory"
    )
    sub = cli.add_subparsers(dest="command")
    sub.add_parser("gui")
    for name in ("run", "ask", "desktop"):
        cmd = sub.add_parser(name)
        cmd.add_argument("prompt")
        if name == "run":
            cmd.add_argument(
                "--mode",
                choices=["auto", "coder", "worker", "device", "architect"],
                default="auto",
            )
            cmd.add_argument("--memory", action="store_true")
            cmd.add_argument(
                "--isolate",
                action="store_true",
                help="create a fresh Git worktree from HEAD",
            )
            cmd.add_argument(
                "--checkpoint",
                action="store_true",
                help="commit agent edits locally in an isolated Git worktree",
            )
            cmd.add_argument(
                "--restricted",
                action="store_true",
                help="disable PowerShell, desktop and device actions",
            )
            cmd.add_argument(
                "--max-steps",
                type=int,
                default=10,
                help="maximum tool iterations per worker",
            )
            cmd.add_argument(
                "--seconds",
                type=int,
                default=0,
                help="wall time budget checked between actions",
            )
            cmd.add_argument(
                "--token-budget",
                type=int,
                default=80000,
                help="stop creating agent messages at this many total tokens",
            )
            cmd.add_argument("--auto-edit", action="store_true")
    cmd = sub.add_parser(
        "serve", help="start authenticated localhost API; review actions here"
    )
    cmd = sub.add_parser("models")
    cmd.add_argument(
        "action",
        choices="list search install import assign update rollback remove verify benchmark".split(),
    )
    cmd.add_argument("args", nargs="*")
    sub.add_parser("devices")
    cmd = sub.add_parser("map", help="locate code by declaration or filename")
    cmd.add_argument("query", nargs="?", default="")
    sub.add_parser(
        "download", help="explicitly resume downloads of pinned models and runtimes"
    )
    cmd = sub.add_parser("history")
    cmd.add_argument("--clear", action="store_true")
    cmd = sub.add_parser("undo")
    cmd.add_argument("id")
    cmd = sub.add_parser("inspect")
    cmd.add_argument("path", type=Path)
    cmd.add_argument(
        "prompt", nargs="?", default="Describe or transcribe the input accurately."
    )
    for name in ("image", "sound", "video", "speak"):
        cmd = sub.add_parser(name)
        cmd.add_argument("prompt")
        cmd.add_argument("out", type=Path)
        if name == "image":
            cmd.add_argument("--source", type=Path)
            cmd.add_argument("--seed", type=int, default=-1)
            for key in ("width", "height"):
                cmd.add_argument("--" + key, type=int, default=896)
    args = cli.parse_args()
    root = args.root.resolve(strict=True)
    if not root.is_dir() or str(root).startswith("\\\\") or root == Path(root.anchor):
        cli.error("Use a local project folder.")
    name = args.command
    if name in ("gui", None):
        from .gui import launch

        launch(root)
    elif name == "download":
        from .store import install

        install()
    elif name == "models":
        models.command(args.action, *args.args)
    elif name == "undo":
        print(undo(root, args.id))
    elif name == "history":
        print(json.dumps(memory(root, clear=args.clear), indent=2))
    elif name == "map":
        from .index import outline

        print(outline(root, args.query, limit=8000))
    elif name == "devices":
        from .devices import inventory

        print(json.dumps(inventory(), indent=2))
    elif name in ("image", "inspect", "sound", "speak", "video"):
        from . import image, media

        with Engine() as engine:
            if name == "image":
                print(
                    image.generate(
                        engine,
                        args.prompt,
                        args.out,
                        seed=args.seed,
                        width=args.width,
                        height=args.height,
                        source=args.source,
                    )
                )
            elif name == "inspect":
                print(media.inspect_file(engine, args.path, args.prompt))
            elif name == "speak":
                print(media.speak(args.prompt, args.out))
            else:
                print(getattr(media, name)(engine, args.prompt, args.out))
    else:
        if name == "run" and args.checkpoint and not args.isolate:
            cli.error("--checkpoint requires --isolate")
        if name == "run" and args.isolate:
            from .repository import isolate

            root = isolate(root)
            print("Isolated project", root, flush=True)
        m = Manager([root], approve)
        try:
            if name == "serve":
                from .api import start

                server = start(m)
                print("API listening on 127.0.0.1:8765 for", root, flush=True)
                try:
                    while True:
                        time.sleep(0.5)
                finally:
                    server.shutdown()
                    server.server_close()
            else:
                if getattr(args, "memory", False):
                    m.remember.add(root)
                t = m.submit(
                    root,
                    args.prompt,
                    name == "ask",
                    mode=getattr(
                        args, "mode", "desktop" if name == "desktop" else "auto"
                    ),
                    auto=getattr(args, "auto_edit", False),
                    restricted=getattr(args, "restricted", False),
                    max_steps=getattr(args, "max_steps", 10),
                    token_budget=getattr(args, "token_budget", 80000),
                    seconds=getattr(args, "seconds", 0),
                )
                seen = 0
                while True:
                    while seen < len(t.events):
                        print(t.events[seen], file=sys.stderr, flush=True)
                        seen += 1
                    if t.status not in ("queued", "running"):
                        break
                    time.sleep(0.15)
                print(t.result)
                if name == "run" and args.checkpoint and t.status == "done":
                    from .repository import checkpoint

                    print(checkpoint(root, t.edits))
                return int(t.status != "done")
        finally:
            m.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")

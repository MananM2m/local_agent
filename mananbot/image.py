"""Local DMD2/SDXL rendering. No prompts written to image metadata."""

import subprocess, time, tempfile
from pathlib import Path
from PIL import Image
from .models import current
from .store import TOOLS, HOME


def generate(
    engine, prompt, out, cancel=None, *, seed=-1, width=896, height=896, source=None
):
    if out.suffix.lower() != ".png" or out.exists():
        raise ValueError("Choose an unused PNG filename")
    if not prompt.strip() or prompt.startswith("-") or len(prompt) > 2000:
        raise ValueError("Invalid prompt")
    if not all(512 <= x <= 1280 and x % 64 == 0 for x in (width, height)):
        raise ValueError("Use multiples of 64 from 512 to 1280")
    exe = next((TOOLS / "sd").rglob("sd-cli.exe"))
    with engine.lock, tempfile.TemporaryDirectory(dir=HOME) as tmp:
        engine.close()
        output = Path(tmp) / "result.png"
        cmd = [
            str(exe),
            "-m",
            str(current("image")),
            "-p",
            prompt,
            "-o",
            str(output),
            "-W",
            str(width),
            "-H",
            str(height),
            "-s",
            str(seed),
            "--steps",
            "8",
            "--cfg-scale",
            "1",
            "--sampling-method",
            "lcm",
            "--scheduler",
            "lcm",
            "--vae-tiling",
            "--clip-on-cpu",
            "--type",
            "q8_0",
            "-t",
            "5",
        ]
        if source:
            input_file = Path(tmp) / "input.png"
            with Image.open(source) as im:
                im.convert("RGB").save(input_file)
            cmd.extend(["-i", str(input_file), "--strength", "0.65"])
        with (Path(tmp) / "sd.log").open("wb") as log:
            p = subprocess.Popen(
                cmd,
                cwd=exe.parent,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                end = time.monotonic() + 600
                while p.poll() is None:
                    if cancel and cancel.is_set():
                        raise InterruptedError()
                    if time.monotonic() > end:
                        raise TimeoutError("Image generation timed out")
                    time.sleep(0.2)
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        if p.returncode or not output.is_file():
            raise RuntimeError(
                "SDXL failed: "
                + (Path(tmp) / "sd.log").read_text(errors="replace")[-550:]
            )
        with Image.open(output) as im:
            if all(a == b for a, b in im.convert("RGB").getextrema()):
                raise RuntimeError("Blank render")
            im.info.clear()
            with out.open("xb") as stream:
                im.save(stream, format="PNG")
        return str(out)

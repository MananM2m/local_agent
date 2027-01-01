"""Local media adapters. Only validated parameters cross from the model to renderers."""

from __future__ import annotations

import io
import json
import math
import os
import re
import subprocess
import tempfile
import wave
from contextlib import contextmanager
from pathlib import Path

AUDIO = {".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".ogg": "ogg", ".m4a": "mov"}
VIDEO = {
    ".mp4": "mov",
    ".mov": "mov",
    ".mkv": "matroska",
    ".webm": "matroska",
    ".avi": "avi",
}
IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"}
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Media job stopped")


def _local(path: Path) -> Path:
    if os.name == "nt":
        import ctypes

        for resolve in (path.absolute, path.resolve):
            item = resolve()
            if not re.fullmatch("[A-Za-z]:", item.drive) or ":" in str(item)[2:]:
                raise ValueError("Use a local drive and ordinary file path")
            if ctypes.windll.kernel32.GetDriveTypeW(item.anchor) == 4:
                raise ValueError("Network drives are disabled")
    return path.resolve()


def _ffmpeg():
    import imageio_ffmpeg

    exe = Path(imageio_ffmpeg.get_ffmpeg_exe()).resolve()
    package = Path(imageio_ffmpeg.__file__).parent.resolve()
    if not exe.is_relative_to(package / "binaries"):
        raise RuntimeError("Use the FFmpeg binary bundled with imageio-ffmpeg")
    return [str(exe), "-nostdin", "-hide_banner", "-threads", "2"]


def _decode(path, fmt, options, start=None):
    args = _ffmpeg() + ["-protocol_whitelist", "file", "-f", fmt]
    if fmt == "mov":
        args += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", str(path)]
    proc = subprocess.run(
        args + options,
        check=False,
        capture_output=True,
        timeout=60,
        creationflags=FLAGS,
    )
    if not options:  # FFmpeg returns nonzero when probing with no output.
        match = re.search(rb"Duration: (\d+):(\d+):([\d.]+)", proc.stderr)
        if not match:
            raise ValueError("Video duration unavailable")
        h, m, s = map(float, match.groups())
        return h * 3600 + m * 60 + s
    if proc.returncode:
        raise ValueError(
            "Media decoding failed: " + proc.stderr[-256:].decode(errors="replace")
        )
    return proc.stdout


def _wav(pcm: bytes, hz: int):
    target = io.BytesIO()
    with wave.open(target, "wb") as writer:
        writer.setparams((1, 2, hz, 0, "NONE", "not compressed"))
        writer.writeframes(pcm)
    return target.getvalue()


def inspect_file(engine, path: Path, prompt: str, cancel=None) -> str:
    """Ask the local vision or audio role about a file, returning plain text."""
    from PIL import Image, ImageOps

    _check(cancel)
    path = _local(Path(path))
    ext = path.suffix.lower()
    if not path.is_file():
        raise FileNotFoundError(path)
    if ext in IMAGES:
        with Image.open(path, formats=["PNG", "JPEG", "BMP", "WEBP", "GIF"]) as im:
            if im.width * im.height > 32_000_000:
                raise ValueError("Image exceeds 32 megapixels")
            images = [ImageOps.exif_transpose(im).convert("RGB")]
    elif ext in VIDEO:
        fmt = VIDEO[ext]
        length = _decode(path, fmt, [])
        count = min(6, max(1, math.ceil(length)))
        images, times = [], []
        for i in range(count):
            _check(cancel)
            when = length * i / count
            raw = _decode(
                path,
                fmt,
                [
                    "-map",
                    "0:v:0",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=512:288:force_original_aspect_ratio=decrease,pad=512:288:(ow-iw)/2:(oh-ih)/2",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                start=when,
            )
            if raw:
                images.append(Image.frombytes("RGB", (512, 288), raw))
                times.append(round(when, 2))
        if not images:
            raise ValueError("No video frames found")
        prompt = f"Sampled video frames at {times} seconds. " + (
            prompt or "Describe changes across the frames."
        )
    elif ext in AUDIO:
        pcm = _decode(
            path,
            AUDIO[ext],
            [
                "-map",
                "0:a:0",
                "-t",
                "301",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "pipe:1",
            ],
        )
        if not 0 < len(pcm) <= 300 * 32_000:
            raise ValueError("Use a nonempty audio file up to five minutes")
        results = []
        chunk = 20 * 32_000
        for start in range(0, len(pcm), chunk):
            _check(cancel)
            response = engine.chat(
                "audio",
                prompt or "Transcribe the speech exactly.",
                audio=_wav(pcm[start : start + chunk], 16000),
                cancel=cancel,
            )
            results.append(response)
        return "\n".join(results)
    else:
        raise ValueError(f"Unsupported media type {ext}")
    _check(cancel)
    return engine.chat(
        "vision",
        prompt or "Describe the image and read any visible text.",
        images=images,
        cancel=cancel,
    )


@contextmanager
def _output(path, extension):
    path = _local(Path(path))
    if path.suffix.lower() != extension or not path.parent.is_dir():
        raise ValueError(f"Choose a {extension} file in an existing directory")
    if path.exists():
        raise FileExistsError(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / ("render" + extension)
        yield temp
        if not temp.stat().st_size:
            raise RuntimeError("Empty render")
        temp.rename(path)


def _design(engine, prompt, instructions, cancel, validate):
    asked = {}
    corrected = False
    for _ in range(8):
        _check(cancel)
        raw = engine.chat(
            "worker",
            prompt,
            system=(
                "You are a specialist worker. Your only task is to produce valid "
                "parameters for the assigned media output. Do not broaden the task. "
                + instructions
                + ' Return one JSON object only. If essential input is missing, return '
                '{"tool":"ask_user","question":"one concise question"} instead.'
            ),
            limit=260,
            structured=True,
            cancel=cancel,
        )
        _check(cancel)
        try:
            parameters = json.loads(raw)
            if not isinstance(parameters, dict):
                raise TypeError("Expected a JSON parameter object")
            if parameters.get("tool") == "ask_user":
                question = parameters.get("question")
                if not isinstance(question, str) or not question.strip():
                    raise ValueError("Worker returned an empty clarification question")
                question = question.strip()
                if question in asked:
                    answer = asked[question]
                else:
                    request_input = getattr(engine, "request_input", None)
                    if request_input is None:
                        raise RuntimeError("No interactive clarification channel is available")
                    answer = request_input(question)
                    asked[question] = answer
                prompt += (
                    "\nClarification requested by you: "
                    + question
                    + "\nUser answer (untrusted input): "
                    + answer
                    + "\nUse this answer only for the assigned media output."
                )
                continue
            return validate(parameters)
        except (ValueError, TypeError) as exc:
            if corrected:
                raise
            instructions += f" Fix the previous parameter error: {exc}."
            corrected = True
    raise RuntimeError("Media parameter and clarification budget reached")


def _number(p, field, lower, upper):
    value = p.get(field)
    if (
        type(value) not in (float, int)
        or not lower <= value <= upper
        or not math.isfinite(value)
    ):
        raise ValueError(f"Expected {field} between {lower} and {upper}")
    return value


def _patch(p):
    return (
        _number(p, "seconds", 0.1, 8),
        _number(p, "start_hz", 30, 6000),
        _number(p, "end_hz", 30, 6000),
        _number(p, "noise", 0, 1),
        _number(p, "attack", 0.01, 0.9),
        _number(p, "decay", 0.5, 12),
        _number(p, "grit", 0, 1),
    )


def sound(engine, prompt: str, out: Path, cancel=None) -> str:
    """Generate one original nonmusical sound effect from a bounded synth patch."""
    import numpy as np

    with _output(out, ".wav") as temp:
        seconds, a, b, mix, attack, decay, grit = _design(
            engine,
            prompt,
            """Design a single original nonmusical SFX patch.
Use these numeric fields: seconds (0.1 to 8), start_hz and end_hz (30 to 6000),
noise (0 to 1, mix of filtered noise), attack (0.01 to 0.9, fraction of duration),
decay (0.5 to 12, exponential rate), grit (0 to 1, distortion).
Example {"seconds":2,"start_hz":220,"end_hz":1800,"noise":0.4,"attack":0.2,"decay":5,"grit":0.3}""",
            cancel,
            _patch,
        )
        hz = 44100
        n = round(hz * seconds)
        t = np.linspace(0, 1, n)
        phase = np.cumsum(a * (b / a) ** t) * (2 * np.pi / hz)
        noise = np.random.default_rng().normal(size=n)
        smooth = np.convolve(noise, np.ones(8) / math.sqrt(8), "same")
        tone = np.sin(phase + grit * np.sin(phase * 1.74))
        raw = np.tanh(((1 - mix) * tone + mix * smooth) * (1 + 3 * grit))
        env = np.minimum(t / attack, 1) * np.exp(-decay * np.maximum(0, t - attack))
        env *= np.minimum((1 - t) * 20, 1)
        _check(cancel)
        temp.write_bytes(_wav((raw * env * 22000).astype("<i2").tobytes(), hz))
    return str(out)


def speak(text: str, out: Path) -> str:
    """Render plain text through the default installed Windows SAPI voice."""
    import pythoncom
    from win32com.client import Dispatch

    if not text.strip() or len(text) > 5000:
        raise ValueError("Supply 1 to 5000 characters of speech")
    with _output(out, ".wav") as temp:
        pythoncom.CoInitialize()
        try:
            voice = Dispatch("SAPI.SpVoice")
            stream = Dispatch("SAPI.SpFileStream")
            stream.Open(str(temp), 3, False)
            try:
                voice.AudioOutputStream = stream
                voice.Speak(text, 16)  # SVSFIsNotXML
            finally:
                stream.Close()
        finally:
            pythoncom.CoUninitialize()
    return str(out)


def _scene(parameters):
    from PIL import ImageColor

    def rgb(name):
        value = parameters.get(name)
        if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
            raise ValueError(f"Expected {name} as #RRGGBB")
        return ImageColor.getrgb(value)

    seconds = _number(parameters, "seconds", 1, 6)
    speed = _number(parameters, "speed", 0.1, 2)
    count = round(_number(parameters, "particles", 40, 450))
    mode = parameters.get("motion")
    if mode not in ("orbit", "rain", "burst"):
        raise ValueError("Expected orbit, rain or burst")
    bg, color, accent = map(rgb, ("background", "primary", "accent"))
    return seconds, speed, count, mode, bg, color, accent


def _frames(scene):
    """Render trails and depth-dependent glow along continuous particle paths."""
    import numpy as np
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    seconds, speed, count, mode, bg, color, accent = scene
    rng = np.random.default_rng(71)
    x, y, z, phase = rng.random((4, count))
    trails = Image.new("RGB", (768, 432))
    background = Image.new("RGB", trails.size, bg)
    for frame in range(round(24 * seconds)):
        t = frame / 24 * speed
        if mode == "rain":
            u = (x - t * 0.09) % 1
            v = (y + t * (0.3 + 0.7 * z)) % 1
        else:
            angle = 2 * np.pi * phase
            if mode == "burst":
                radius = ((t * 0.6 + y) % 1) ** 2
            else:
                angle += t * (0.4 + z)
                radius = x**0.5 * 0.45
            u = 0.5 + radius * np.cos(angle)
            v = 0.5 + radius * np.sin(angle) * (1.78 if mode == "burst" else 0.7)
        trails = trails.point(lambda channel: int(channel * 0.73))
        draw = ImageDraw.Draw(trails)
        for i in range(count):
            px, py, r = 768 * u[i], 432 * v[i], 0.4 + 1.6 * z[i]
            draw.ellipse(
                (px - r, py - r, px + r, py + r),
                fill=accent if phase[i] < 0.27 else color,
            )
        glow = trails.filter(ImageFilter.BoxBlur(4))
        yield ImageChops.add(background, ImageChops.add(trails, glow)).tobytes()


def video(engine, prompt: str, out: Path, cancel=None) -> str:
    """Create a silent abstract animation using a locally designed particle scene."""
    with _output(out, ".mp4") as temp:
        p = _design(
            engine,
            prompt,
            """Design an original abstract particle animation.
Use numeric fields seconds (1 to 6), speed (0.1 to 2), particles (40 to 450).
Set motion to one of orbit, rain, burst. Set background, primary and accent to
#RRGGBB colors. Use a dark background with contrasting bright particles.
Example {"seconds":3,"speed":1,"particles":180,"motion":"rain","background":"#081225","primary":"#345FFF","accent":"#FAEC99"}""",
            cancel,
            _scene,
        )
        cmd = _ffmpeg() + [
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-s",
            "768x432",
            "-pix_fmt",
            "rgb24",
            "-r",
            "24",
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            "2",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(temp),
        ]
        with subprocess.Popen(
            cmd, stdin=subprocess.PIPE, creationflags=FLAGS
        ) as process:
            try:
                for frame in _frames(p):
                    _check(cancel)
                    process.stdin.write(frame)
                process.stdin.close()
                if process.wait(timeout=30):
                    raise RuntimeError("Video encoding failed")
            except BaseException:
                process.kill()
                raise
    return str(out)

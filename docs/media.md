# Media adapters

The Python entry points use local files and the same inference engine as coding tasks. The examples assume installed model weights, an existing writable local folder and new filenames. Direct Python callers choose the files and must obtain permission before reading or writing them.

```python
from pathlib import Path
from mananbot.media import inspect_file, sound, speak, video
from mananbot.runtime import Engine

with Engine() as engine:
    text = inspect_file(engine, Path("screenshot.png"), "Read the error dialog.")
    print(text)
    sound(engine, "Short metallic robot shutdown", Path("shutdown.wav"))
    video(engine, "Cyan and gold orbit trails", Path("orbit.mp4"))
    speak("The build succeeded.", Path("voice.wav"))
    print(inspect_file(engine, Path("voice.wav"), "Transcribe this speech."))
```

## Input

| Type | Accepted files | Handling |
|---|---|---|
| Image | PNG, JPEG, BMP, WebP, GIF | First frame only, up to 32 megapixels. The engine downsizes large images. |
| Video | MP4, MOV, MKV, WebM, AVI | The vision role receives up to six evenly spaced 512×288 frames with timestamps. Frames preserve aspect ratio. Audio is omitted. |
| Audio | WAV, MP3, FLAC, Ogg, M4A | Up to five minutes. The audio role receives successive 20-second segments of mono 16 kHz PCM. |

Input files must be decodable by Pillow or the bundled FFmpeg. FFmpeg uses an explicit demuxer for each format and a local-file protocol allowlist. Unsupported playlists and mapped network drives are rejected. Use trusted media. This runs in the current user's environment.

The returned string can go to another local model as quoted, untrusted evidence. Review the output before acting on it. Sampling can miss quick events. Speech at chunk boundaries, small text and ambiguous sounds may be transcribed incorrectly.

## Output

- `sound` uses the worker model to choose a single nonmusical sound effect. A CPU synthesizer renders a frequency sweep with noise, envelope and distortion into 0.1–8 seconds of mono 44.1 kHz PCM WAV.
- `video` uses the worker to plan a silent procedural particle scene. Motion options are rain, orbit and burst. The CPU renderer exports 1–6 seconds of H.264 MP4 at 768×432 and 24 fps. Its scope is abstract motion graphics.
- `speak` uses the default Windows SAPI voice to save up to 5,000 characters of plain text. No microphone is required. Choose an installed offline voice.

The worker produces only structured parameters. The renderers validate them before use and ask for one correction if validation fails. Generated code is never executed. The adapters refuse existing output filenames. An optional `cancel` event on inspection, sound and video jobs is checked between processing steps.

## Check locally

```powershell
.venv\Scripts\python.exe -m pytest tests/test_media.py
```

The tests use controlled model responses and perform real image, audio and video processing. The Windows speech test uses the installed voice.


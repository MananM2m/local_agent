import io
import json
import os
import threading
import wave

import pytest
from PIL import Image

from mananbot import media


class Recorder:
    def __init__(self, reply=None):
        self.calls = []
        self.reply = reply

    def chat(self, role, prompt, **options):
        self.calls.append((role, prompt, options))
        return json.dumps(self.reply) if self.reply else "description"


def test_local_image(tmp_path):
    engine = Recorder()
    path = tmp_path / "sample.png"
    Image.new("L", (20, 30), 128).save(path)
    assert media.inspect_file(engine, path, "What color?") == "description"
    role, _, args = engine.calls[0]
    assert role == "vision"
    assert args["images"][0].getpixel((5, 8)) == (128, 128, 128)


def test_sound_audio_roundtrip(tmp_path):
    engine = Recorder(
        {
            "seconds": 0.25,
            "start_hz": 90,
            "end_hz": 1150,
            "noise": 0.5,
            "attack": 0.07,
            "decay": 5,
            "grit": 0.3,
        }
    )
    path = tmp_path / "sweep.wav"
    assert media.sound(engine, "soft whoosh", path) == str(path)
    assert engine.calls[0][2]["structured"] is True
    assert engine.calls[0][0] == "worker"
    media.inspect_file(engine, path, "Describe the sound")
    assert engine.calls[1][0] == "audio"
    with wave.open(io.BytesIO(engine.calls[1][2]["audio"]), "rb") as reader:
        assert reader.getframerate() == 16000
        assert reader.getnchannels() == 1
        assert reader.getnframes() == 4000
        assert sum(reader.readframes(4000)) > 0
    with pytest.raises(FileExistsError):
        media.sound(engine, "soft whoosh", path)


def test_segment_audio(tmp_path):
    engine = Recorder()
    path = tmp_path / "long.wav"
    path.write_bytes(media._wav(bytes(21 * 32000), 16000))
    assert media.inspect_file(engine, path, "") == "description\ndescription"


def test_video_decodes_multiple_frames(tmp_path):
    engine = Recorder(
        {
            "seconds": 2,
            "speed": 1,
            "motion": "orbit",
            "particles": 50,
            "background": "#012345",
            "primary": "#11FF11",
            "accent": "#FFCCAA",
        }
    )
    path = tmp_path / "orbit.mp4"
    assert media.video(engine, "A planet", path) == str(path)
    media.inspect_file(engine, path, "")
    role, prompt, args = engine.calls[1]
    assert role == "vision" and "seconds" in prompt
    frame1, frame2 = args["images"]
    assert frame1.size == (512, 288)
    assert frame1.tobytes() != frame2.tobytes()


def test_exclude_playlists_and_misleading_extensions(tmp_path):
    for ext in (".m3u8", ".mp4", ".wav"):
        path = tmp_path / ("playlist" + ext)
        path.write_text("#EXTM3U\nhttps://example.invalid/track.wav")
        with pytest.raises(ValueError):
            media.inspect_file(Recorder(), path, "")


@pytest.mark.skipif(os.name != "nt", reason="Windows SAPI only")
def test_speech(tmp_path):
    path = tmp_path / "speech.wav"
    assert media.speak("Local test.", path) == str(path)
    with wave.open(str(path), "rb") as reader:
        assert reader.getnframes() > 0


def test_reject_bad_model_parameters(tmp_path):
    path = tmp_path / "too-long.wav"
    with pytest.raises(ValueError):
        media.sound(Recorder({"seconds": 900}), "", path)
    assert not path.exists()


def test_cancel_before_render(tmp_path):
    engine = Recorder()
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        media.video(engine, "stop", tmp_path / "skip.mp4", event)
    assert not engine.calls


@pytest.mark.skipif(os.name != "nt", reason="Windows network paths only")
def test_network_filename_rejected():
    with pytest.raises(ValueError):
        media.inspect_file(Recorder(), r"\\offline.invalid\media\data.wav", "")


def test_model_parameter_correction(tmp_path):
    from unittest.mock import Mock

    engine = Mock()
    engine.chat.side_effect = [
        '{"seconds": 999}',
        '{"seconds":0.5,"start_hz":220,"end_hz":1800,"noise":0.4,"attack":0.2,"decay":5,"grit":0.3}',
    ]
    path = tmp_path / "corrected.wav"
    media.sound(engine, "Soft sweep", path)
    assert path.is_file()
    assert engine.chat.call_count == 2
    assert "Expected seconds" in engine.chat.call_args.kwargs["system"]


def test_media_worker_can_request_clarification():
    class Interactive:
        def __init__(self):
            self.answers = iter(
                [
                    {"tool": "ask_user", "question": "Which color?"},
                    {"tool": "ask_user", "question": "Which color?"},
                    {"seconds": 1},
                ]
            )
            self.questions = []
            self.prompts = []

        def chat(self, role, prompt, **options):
            self.prompts.append(prompt)
            return json.dumps(next(self.answers))

        def request_input(self, question):
            self.questions.append(question)
            return "blue"

    engine = Interactive()
    result = media._design(engine, "render a particle scene", "scene", None, lambda p: p)
    assert result == {"seconds": 1}
    assert engine.questions == ["Which color?"]
    assert "User answer (untrusted input): blue" in engine.prompts[1]
    assert "User answer (untrusted input): blue" in engine.prompts[2]

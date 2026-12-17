import base64
import io
import struct
import wave
from unittest.mock import Mock

from school.voice import kazakh_audio, mouth_frames, voice_ticket


def test_aigul_audio_and_mouth_timing(monkeypatch):
    wav = io.BytesIO()
    with wave.open(wav, "wb") as pcm:
        pcm.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        pcm.writeframes(struct.pack("<960h", *([0] * 320 + [1200] * 320 + [0] * 320)))
    call = Mock(return_value=Mock(content=wav.getvalue()))
    monkeypatch.setattr("school.voice.requests.post", call)
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "eastus")

    audio = kazakh_audio("Есеп: 2 < 3")
    assert audio["frames"] == [0, 1, 0]
    assert audio["interval"] == 0.02
    assert base64.b64decode(audio["wav"]) == wav.getvalue()
    ssml = call.call_args.kwargs["data"].decode()
    assert "kk-KZ-AigulNeural" in ssml and "2 &lt; 3" in ssml

    call.reset_mock()
    ticket = voice_ticket("Тексер", "ru")            # русский тоже читает Айгуль
    assert ticket["language"] == "ru" and ticket["text"] == "Тексер"
    call.assert_not_called()


def test_quiet_speech_still_moves_the_mouth():
    wav = io.BytesIO()
    with wave.open(wav, "wb") as pcm:
        pcm.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        pcm.writeframes(struct.pack("<1280h", *([0] * 320 + [60] * 320 + [110] * 320 + [0] * 320)))
    silence, quiet, louder, pause = mouth_frames(wav.getvalue())
    assert silence == pause == 0
    assert 0 < quiet < louder == 1


def test_edge_tts_aigul_without_azure(monkeypatch):
    """Без ключа Azure голос Айгуль идёт через edge-tts: MP3 + границы слов."""
    import school.voice as v
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    monkeypatch.delenv("VOICE_DISABLED", raising=False)
    seen = {}

    async def fake_stream(text, voice):
        seen.update(text=text, voice=voice)
        return {"audio": b"ID3fake-mp3", "words": [{"t": 0.1, "d": 0.3, "w": "Сәлем"}]}

    monkeypatch.setattr(v, "_edge_stream", fake_stream)
    clip = v.synthesize("**Сәлем** $x^2$", "kk")
    assert seen["voice"] == "kk-KZ-AigulNeural" and "*" not in seen["text"] and "в квадрате" in seen["text"]
    assert base64.b64decode(clip["mp3"]) == b"ID3fake-mp3" and clip["words"][0]["w"] == "Сәлем"
    assert v.synthesize("Привет", "ru") and seen["voice"] == "kk-KZ-AigulNeural"


def test_spoken_text_has_section_labels():
    from school.voice import reply_text
    r = {"diagnosis": "Д", "hint_steps": ["a", "b"], "check_question": "?"}
    assert reply_text(r, "kk").startswith("Талдау. Д 1-қадам. a 2-қадам. b Өзіңді тексер.")
    assert "Шаг 2. b" in reply_text(r, "ru")

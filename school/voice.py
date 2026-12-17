"""Голос Айгуль (kk-KZ-AigulNeural) и движение рта по тому же звуку.

Два способа синтеза:
* Azure Speech — если заданы AZURE_SPEECH_KEY и AZURE_SPEECH_REGION (WAV + кадры рта на сервере);
* edge-tts — бесплатно и без ключа (тот же нейроголос Microsoft «Айгуль»): MP3 + границы слов,
  кадры рта браузер считает сам по декодированному звуку — губы идут точно в такт голосу.
Голос для русского текста — тоже Айгуль (можно сменить: VOICE_RU="ru-RU-SvetlanaNeural").
"""
import base64
import io
import hmac
import logging
import math
import os
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
import wave
from xml.sax.saxutils import escape

import asyncio
import importlib.util
import secrets as _secrets

import requests

FRAME_SECONDS = 0.02
log = logging.getLogger(__name__)


def mouth_frames(audio: bytes) -> list[float]:
    """Convert 20 ms audio windows to relative mouth opening."""
    levels = []
    with wave.open(io.BytesIO(audio)) as pcm:
        if (pcm.getnchannels(), pcm.getsampwidth(), pcm.getframerate()) != (1, 2, 16000):
            raise ValueError("Unexpected Azure audio format")
        while chunk := pcm.readframes(round(pcm.getframerate() * FRAME_SECONDS)):
            samples = [value for (value,) in struct.iter_unpack("<h", chunk)]
            levels.append(math.sqrt(sum(value * value for value in samples) / len(samples)))
    audible = sorted(level for level in levels if level >= 24)
    if not audible:
        return [0.0 for level in levels]
    reference = audible[round(0.75 * (len(audible) - 1))]
    floor = max(24, reference * 0.08)
    scale = max(1, reference - floor)
    return [round(min(1, max(0, (level - floor) / scale) ** 0.55), 2) for level in levels]


def kazakh_audio(text: str) -> dict | None:
    key = os.getenv("AZURE_SPEECH_KEY")
    region = os.getenv("AZURE_SPEECH_REGION", "").strip().lower()
    if not key or not re.fullmatch(r"[a-z0-9]+", region) or not text.strip():
        return None
    ssml = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="kk-KZ">'
            f'<voice name="kk-KZ-AigulNeural">{escape(text[:3500])}</voice></speak>')
    try:
        result = requests.post(f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
                               data=ssml.encode(), timeout=(3, 10), headers={
                                   "Ocp-Apim-Subscription-Key": key,
                                   "Content-Type": "application/ssml+xml",
                                   "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
                                   "User-Agent": "Robot-Ustaz",
                               })
        result.raise_for_status()
        audio = result.content
        frames = mouth_frames(audio)
        if not frames:
            return None
    except (requests.RequestException, ValueError, EOFError, wave.Error, struct.error) as exc:
        log.warning("Aigul synthesis unavailable (%s)", type(exc).__name__)
        return None
    return {"wav": base64.b64encode(audio).decode(), "frames": frames, "interval": FRAME_SECONDS}


AIGUL = "kk-KZ-AigulNeural"


def voice_name(language: str) -> str:
    if language == "ru":
        return os.getenv("VOICE_RU", AIGUL)
    return os.getenv("VOICE_KK", AIGUL)


def azure_configured() -> bool:
    return bool(os.getenv("AZURE_SPEECH_KEY") and re.fullmatch(
        r"[a-z0-9]+", os.getenv("AZURE_SPEECH_REGION", "").strip().lower()
    ))


def edge_available() -> bool:
    return os.getenv("VOICE_DISABLED") != "1" and importlib.util.find_spec("edge_tts") is not None


def voice_configured() -> bool:
    return azure_configured() or edge_available()


def speech_text(text: str) -> str:
    """Убирает разметку, которую синтезатор прочитал бы буквально."""
    text = re.sub(r"[*_`#$\\]", " ", text)
    text = text.replace("^2", " в квадрате ").replace("^3", " в кубе ").replace("√", " корень из ")
    return re.sub(r"\s+", " ", text).strip()


async def _edge_stream(text: str, voice: str) -> dict:
    import edge_tts

    audio, words = bytearray(), []
    communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary", connect_timeout=8, receive_timeout=30)
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
        elif chunk["type"] == "WordBoundary":   # время в единицах по 100 нс
            words.append({"t": round(chunk["offset"] / 1e7, 3), "d": round(chunk["duration"] / 1e7, 3),
                          "w": chunk["text"]})
    return {"audio": bytes(audio), "words": words}


def edge_audio(text: str, language: str = "kk") -> dict | None:
    """Айгуль через edge-tts: MP3 + границы слов (кадры рта считает браузер)."""
    if not edge_available() or not text.strip():
        return None
    try:
        result = asyncio.run(_edge_stream(speech_text(text)[:3500], voice_name(language)))
    except Exception as exc:  # noqa: BLE001 — сеть, блокировка сервиса и т.п.
        log.warning("edge-tts Aigul unavailable (%s: %s)", type(exc).__name__, exc)
        return None
    if not result["audio"]:
        return None
    return {"mp3": base64.b64encode(result["audio"]).decode(), "words": result["words"], "interval": FRAME_SECONDS}


def synthesize(text: str, language: str = "kk") -> dict | None:
    """Azure (если настроен) → edge-tts → None (тогда браузер озвучит сам)."""
    if azure_configured() and language == "kk":
        clip = kazakh_audio(speech_text(text))
        if clip:
            return clip
    return edge_audio(text, language)


SPOKEN = {"kk": ("Талдау.", "{n}-қадам.", "Өзіңді тексер."), "ru": ("Разбор.", "Шаг {n}.", "Проверь себя.")}


def reply_text(reply: dict, language: str = "kk") -> str:
    """Текст для озвучки: с подписями разделов, как их читает робот."""
    diag, step, check = SPOKEN["ru" if language == "ru" else "kk"]
    parts = [f"{diag} {reply['diagnosis']}"]
    parts += [f"{step.format(n=i + 1)} {h}" for i, h in enumerate(reply["hint_steps"])]
    parts.append(f"{check} {reply['check_question']}")
    return " ".join(parts)


def voice_ticket(text: str, language: str) -> dict | None:
    if not voice_configured():
        return None
    text = text[:3500]
    expires = int(time.time()) + 900
    return {"text": text, "language": language if language in ("kk", "ru") else "kk",
            "expires": expires, "signature": sign_voice(text, expires)}


_PROCESS_KEY = _secrets.token_bytes(32)


def sign_voice(text: str, expires: int) -> str:
    key = os.environ.get("AZURE_SPEECH_KEY", "").encode() or _PROCESS_KEY
    return hmac.digest(key, f"robot-voice:{expires}:{text}".encode(), "sha256").hex()


_voice_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tutor-voice")
_voice_slots = BoundedSemaphore(4)


def submit_voice(text: str, language: str = "kk"):
    if not voice_configured() or not _voice_slots.acquire(blocking=False):
        return None
    try:
        future = _voice_pool.submit(synthesize, text, language)
    except RuntimeError:
        _voice_slots.release()
        return None
    future.add_done_callback(lambda _: _voice_slots.release())
    return future

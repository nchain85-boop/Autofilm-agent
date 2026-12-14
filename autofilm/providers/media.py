"""Image and speech adapters, with offline engines.

Image: Gemini ("Nano Banana") or OpenAI GPT Image. Both receive the white-model
frame as a reference so the storyboard keeps the blocking and camera of the
previs. Offline, the storyboard artist draws a pencil-style frame from the
same render instead (see agents/storyboard.py).

Speech: OpenAI TTS when a key is set, else espeak-ng (installed in the Docker
image), else no audio (subtitles still carry the dialogue).
"""
from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

import httpx

from ..config import MODELS
from .llm import TIMEOUT, ProviderError, _key


# ------------------------------------------------------------------ images
def image_gemini(prompt: str, reference_png: Path, out: Path) -> None:
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{MODELS['gemini_image']}:generateContent")
    ref = base64.b64encode(reference_png.read_bytes()).decode()
    r = httpx.post(url, timeout=TIMEOUT, headers={"x-goog-api-key": _key("gemini")},
                   json={"contents": [{"parts": [
                       {"text": prompt},
                       {"inline_data": {"mime_type": "image/png", "data": ref}}]}],
                       "generationConfig": {"responseModalities": ["IMAGE"]}})
    if r.status_code >= 400:
        raise ProviderError(f"gemini image {r.status_code}: {r.text[:300]}")
    for part in r.json()["candidates"][0]["content"]["parts"]:
        data = part.get("inlineData") or part.get("inline_data")
        if data:
            out.write_bytes(base64.b64decode(data["data"]))
            return
    raise ProviderError("gemini returned no image")


def image_openai(prompt: str, reference_png: Path, out: Path) -> None:
    with reference_png.open("rb") as fh:
        r = httpx.post("https://api.openai.com/v1/images/edits", timeout=TIMEOUT,
                       headers={"Authorization": f"Bearer {_key('openai')}"},
                       data={"model": MODELS["openai_image"], "prompt": prompt,
                             "size": "1536x1024"},
                       files={"image": ("ref.png", fh, "image/png")})
    if r.status_code >= 400:
        raise ProviderError(f"openai image {r.status_code}: {r.text[:300]}")
    out.write_bytes(base64.b64decode(r.json()["data"][0]["b64_json"]))


IMAGE_VENDORS = {"gemini": image_gemini, "openai": image_openai}


# ------------------------------------------------------------------ speech
def tts_openai(text: str, voice: str, instructions: str, out_wav: Path) -> None:
    r = httpx.post("https://api.openai.com/v1/audio/speech", timeout=TIMEOUT,
                   headers={"Authorization": f"Bearer {_key('openai')}"},
                   json={"model": MODELS["openai_tts"], "input": text, "voice": voice,
                         "instructions": instructions, "response_format": "wav"})
    if r.status_code >= 400:
        raise ProviderError(f"openai tts {r.status_code}: {r.text[:300]}")
    out_wav.write_bytes(r.content)


def tts_espeak(engine: str, text: str, voice: str, pitch: int, speed: int, out_wav: Path) -> None:
    subprocess.run([engine, "-v", voice, "-p", str(pitch), "-s", str(speed),
                    "-w", str(out_wav), text], check=True, capture_output=True, timeout=60)


OPENAI_VOICES = ["alloy", "ash", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer"]


def wav_duration(path: Path) -> float:
    import wave
    try:
        with wave.open(str(path)) as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        return float(out.stdout.strip() or 0)


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in {"1", "true", "yes"}

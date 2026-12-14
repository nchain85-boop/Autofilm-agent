"""Sound: score generator, ambience and the final mix (numpy, no extra deps)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000

# mood -> (root midi note, chord intervals, tempo of chord changes in seconds, brightness)
MOODS = {
    "calm":    (57, [[0, 4, 7], [5, 9, 12], [7, 11, 14], [0, 4, 7]], 4.0, 0.35),
    "curious": (55, [[0, 3, 7], [5, 8, 12], [3, 7, 10], [7, 10, 14]], 3.0, 0.4),
    "tense":   (50, [[0, 3, 6], [1, 4, 8], [0, 3, 7], [-1, 3, 6]], 2.5, 0.55),
    "intense": (48, [[0, 3, 7], [1, 5, 8], [0, 3, 7], [-2, 2, 5]], 1.6, 0.7),
    "warm":    (60, [[0, 4, 7, 11], [5, 9, 12], [9, 12, 16], [7, 11, 14]], 4.0, 0.3),
    "neutral": (57, [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]], 3.5, 0.35),
}


def moving_avg(a: np.ndarray, k: int) -> np.ndarray:
    c = np.cumsum(np.concatenate([np.zeros(1, a.dtype), a]).astype(np.float64))
    out = (c[k:] - c[:-k]) / k
    pad_l = (len(a) - len(out)) // 2
    return np.pad(out, (pad_l, len(a) - len(out) - pad_l), mode="edge").astype(np.float32)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        sr, n, ch, sw = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    a = np.frombuffer(raw, dtype={2: np.int16, 4: np.int32, 1: np.uint8}[sw]).astype(np.float32)
    if sw == 1:
        a = (a - 128) / 128
    else:
        a /= float(2 ** (8 * sw - 1))
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != SR:
        x = np.linspace(0, len(a) / sr, int(len(a) * SR / sr), endpoint=False)
        a = np.interp(x, np.arange(len(a)) / sr, a).astype(np.float32)
    return a


def write_wav(path: Path, stereo: np.ndarray) -> None:
    pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def score_segment(mood: str, seconds: float, seed: int = 0) -> np.ndarray:
    root, chords, step, bright = MOODS.get(mood, MOODS["neutral"])
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(seed)
    for ci, start in enumerate(np.arange(0, seconds, step)):
        chord = chords[ci % len(chords)]
        a, b = int(start * SR), min(n, int((start + step + 1.2) * SR))
        tt = t[a:b] - start
        env = np.minimum(1, tt / 1.0) * np.exp(-np.maximum(0, tt - step) * 2.5)
        for iv in chord:
            f = 440 * 2 ** ((root + iv - 69) / 12)
            det = 1 + rng.uniform(-0.002, 0.002)
            tone = np.sin(2 * np.pi * f * det * tt) + bright * 0.4 * np.sin(4 * np.pi * f * tt) \
                + bright * 0.15 * np.sin(6 * np.pi * f * tt)
            out[a:b] += (tone * env).astype(np.float32) * 0.09
        # bass note
        fb = 440 * 2 ** ((root + chord[0] - 12 - 69) / 12)
        out[a:b] += (np.sin(2 * np.pi * fb * tt) * env * 0.08).astype(np.float32)
    if mood in ("tense", "intense"):   # low pulse
        pulse = (np.sin(2 * np.pi * 1.6 * t) > 0.6).astype(np.float32)
        out += np.sin(2 * np.pi * 55 * t).astype(np.float32) * pulse * 0.05
    return out


def ambience(seconds: float, interior: bool, seed: int = 1) -> np.ndarray:
    n = int(seconds * SR)
    rng = np.random.default_rng(seed)
    white = rng.normal(0, 1, n).astype(np.float32)
    brown = np.cumsum(white)
    brown -= moving_avg(brown, 4801)   # remove drift
    brown /= (np.abs(brown).max() + 1e-6)
    if not interior:   # wind swell
        swell = 0.6 + 0.4 * np.sin(2 * np.pi * np.arange(n) / SR / 7.0)
        return (brown * swell * 0.05).astype(np.float32)
    return (brown * 0.018).astype(np.float32)


def mix(total_s: float, voices: list[tuple[float, Path]], scenes: list[tuple[float, float, str, bool]],
        seed: int = 0) -> np.ndarray:
    """voices: (start_s, wav); scenes: (start_s, dur_s, mood, interior). Returns stereo float32."""
    n = int(total_s * SR) + SR
    dia = np.zeros(n, np.float32)
    for start, path in voices:
        a = read_wav(path)
        i = int(start * SR)
        a = a[: max(0, n - i)]
        peak = np.abs(a).max() + 1e-6
        dia[i:i + len(a)] += a * (0.8 / peak)
    music = np.zeros(n, np.float32)
    amb = np.zeros(n, np.float32)
    for k, (start, dur, mood, interior) in enumerate(scenes):
        i = int(start * SR)
        seg = score_segment(mood, dur + 1.0, seed + k)
        fade = np.ones(len(seg), np.float32)
        f = min(len(seg) // 2, int(0.8 * SR))
        fade[:f] = np.linspace(0, 1, f)
        fade[-f:] = np.linspace(1, 0, f)
        seg = seg * fade
        music[i:i + len(seg)] += seg[: n - i]
        am = ambience(dur, interior, seed + 100 + k)
        amb[i:i + len(am)] += am[: n - i]
    # duck the score under dialogue
    env = moving_avg(np.abs(dia), 4800)
    duck = 1 - 0.65 * np.clip(env * 12, 0, 1)
    bed = music * duck * 0.55 + amb
    left = dia + bed * 1.0
    right = dia + np.roll(bed, 240) * 1.0     # tiny delay = width
    st = np.stack([left, right], axis=1)
    peak = np.abs(st).max()
    if peak > 0.98:
        st *= 0.98 / peak
    return st[: int(total_s * SR)]


def levels(stereo: np.ndarray) -> dict:
    mono = stereo.mean(axis=1)
    rms = float(np.sqrt(np.mean(mono ** 2)) + 1e-9)
    peak = float(np.abs(mono).max()) + 1e-9
    return {"rms_db": round(float(20 * np.log10(rms)), 1), "peak_db": round(float(20 * np.log10(peak)), 1)}

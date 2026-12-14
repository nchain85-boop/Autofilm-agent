"""Runtime configuration: which provider plays which role.

With no API keys, every role uses the built-in offline engine, so the whole
pipeline still runs end to end. Add a key and the matching roles switch to the
real model automatically. Any role can be pinned with an env var, e.g.

    AUTOFILM_ROLE_SCREENWRITER=anthropic
    AUTOFILM_ROLE_STORYBOARD=offline
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = Path(os.environ.get("AUTOFILM_RUNS_DIR", ROOT / "runs"))

# Which kind of provider each role needs, and the preferred vendor when keys exist.
ROLES: dict[str, dict] = {
    "screenwriter":    {"kind": "text",  "prefer": ["openai", "anthropic", "gemini"]},
    "designer":        {"kind": "text",  "prefer": ["openai", "gemini", "anthropic"]},
    "cinematographer": {"kind": "text",  "prefer": ["anthropic", "openai", "gemini"]},
    "lighting":        {"kind": "text",  "prefer": ["anthropic", "gemini", "openai"]},
    "storyboard":      {"kind": "image", "prefer": ["gemini", "openai"]},
    "voice":           {"kind": "tts",   "prefer": ["openai"]},
    "previs":          {"kind": "render", "prefer": ["blender"]},
    "finisher":        {"kind": "video", "prefer": []},
    "critic":          {"kind": "text",  "prefer": ["anthropic", "gemini", "openai"]},
}

KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

# Model ids change often: override them with env vars rather than editing code.
MODELS = {
    "openai_text": os.environ.get("OPENAI_TEXT_MODEL", "gpt-5"),
    "openai_image": os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-1"),
    "openai_tts": os.environ.get("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
    "anthropic_text": os.environ.get("ANTHROPIC_TEXT_MODEL", "claude-sonnet-5-5"),
    "gemini_text": os.environ.get("GEMINI_TEXT_MODEL", "gemini-2.5-flash"),
    "gemini_image": os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image-preview"),
}


def cpu_budget() -> int:
    """CPUs we may really use: env override, then container quota, then affinity."""
    if os.environ.get("AUTOFILM_WORKERS"):
        return max(1, int(os.environ["AUTOFILM_WORKERS"]))
    n = os.cpu_count() or 2
    try:
        n = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        pass
    try:   # cgroup v2 quota, e.g. "200000 100000" = 2 CPUs (Docker / Hugging Face Spaces)
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            n = min(n, max(1, round(int(quota) / int(period))))
    except (OSError, ValueError):
        pass
    return max(1, min(n, 8))


def has_key(vendor: str) -> bool:
    env = KEY_ENV.get(vendor)
    return bool(env and os.environ.get(env))


def find_blender() -> str | None:
    cand = [os.environ.get("BLENDER"), shutil.which("blender"),
            "/Applications/Blender.app/Contents/MacOS/Blender",
            r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"]
    for c in cand:
        if c and Path(c).exists():
            return c
    return None


@dataclass
class Settings:
    roles: dict[str, str] = field(default_factory=dict)
    blender: str | None = None
    tts_engine: str | None = None
    width: int = 640
    height: int = 360
    fps: int = 24
    final_width: int = 1280
    final_height: int = 720
    review_threshold: float = 85.0
    max_revisions: int = 1
    budget_s: float = float(os.environ.get("AUTOFILM_BUDGET_S", 600))
    workers: int = field(default_factory=cpu_budget)

    def describe(self) -> dict:
        return {"roles": self.roles, "blender": bool(self.blender),
                "tts_engine": self.tts_engine, "fps": self.fps,
                "previs": f"{self.width}x{self.height}",
                "final": f"{self.final_width}x{self.final_height}",
                "review_threshold": self.review_threshold, "budget_s": self.budget_s}


def load_settings(**overrides) -> Settings:
    roles = {}
    blender = None if os.environ.get("AUTOFILM_NO_BLENDER") else find_blender()
    for role, meta in ROLES.items():
        pinned = os.environ.get(f"AUTOFILM_ROLE_{role.upper()}")
        if pinned:
            roles[role] = pinned
            continue
        choice = "offline"
        for vendor in meta["prefer"]:
            if vendor == "blender" and blender:
                choice = "blender"
                break
            if has_key(vendor):
                choice = vendor
                break
        roles[role] = choice
    tts = "espeak-ng" if shutil.which("espeak-ng") else ("espeak" if shutil.which("espeak") else None)
    s = Settings(roles=roles, blender=blender, tts_engine=tts)
    for k, v in overrides.items():
        if v is not None and hasattr(s, k):
            setattr(s, k, v)
    return s

"""Voice actor: one audio clip per dialogue line, cast per character.

Runs right after the script so the cinematographer can time shots to the
real spoken length of each line.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ..models import Design, Script, VoiceClip
from ..providers import media
from .base import Agent, RunContext

SPEED = {"urgent": 185, "panicked": 195, "furious": 180, "breathless": 185, "excited": 180,
         "weary": 145, "flat": 150, "soft": 145, "quiet": 140, "calm": 150, "peaceful": 140}


class VoiceActor(Agent):
    role = "voice"
    title = "Voice Actor"
    produces = "voices"

    def run(self, ctx: RunContext, script: Script, design: Design) -> list[VoiceClip]:
        vendor = self.provider(ctx)
        chars = {c.id: c for c in design.characters}
        lines = [l for s in script.scenes for l in s.lines]
        voices = {}
        for i, c in enumerate(design.characters):
            voices[c.id] = media.OPENAI_VOICES[(i * 3 + 1) % len(media.OPENAI_VOICES)]
        done = [0]

        def one(line) -> VoiceClip | None:
            out = ctx.path("audio", "voice", f"{line.id}.wav")
            ch = chars.get(line.character)
            used = None
            if vendor == "openai":
                try:
                    media.tts_openai(line.text, voices.get(line.character, "alloy"),
                                     f"Speak as {ch.name if ch else 'the character'}, feeling {line.emotion}.", out)
                    used = "openai"
                except Exception as e:
                    ctx.log(self.role, f"openai tts failed for {line.id} ({e}); using offline voice", "warn")
            if used is None and ctx.settings.tts_engine:
                media.tts_espeak(ctx.settings.tts_engine, line.text, ch.voice if ch else "en",
                                 ch.pitch if ch else 50, SPEED.get(line.emotion, 160), out)
                used = ctx.settings.tts_engine
            done[0] += 1
            ctx.progress(self.role, done[0] / max(1, len(lines)), line.id)
            if used is None:
                return None
            return VoiceClip(line=line.id, character=line.character, path=ctx.rel(out),
                             duration_s=round(media.wav_duration(out), 3), provider=used)

        if not ctx.settings.tts_engine and vendor != "openai":
            ctx.log(self.role, "no speech engine installed (install espeak-ng); film will use subtitles only", "warn")
            return []
        with ThreadPoolExecutor(max_workers=4) as pool:
            clips = [c for c in pool.map(one, lines) if c]
        ctx.data["voice_index"] = {c.line: c.duration_s for c in clips}
        return clips

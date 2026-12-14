"""Finisher: turns the white-model previs into the finished film.

The white-model scenes are re-rendered with materials, motivated lighting,
sky and fog, then graded per scene, subtitled and scored. Title and credits
cards are added and the dialogue, score and ambience are mixed.

A generative video model (video-to-video from each previs clip plus the shot's
video prompt) is the intended upgrade for this role; the adapter slot is
VIDEO_VENDORS below. Until one is configured, the built-in finishing render
is used so the run always ends with a real, watchable film.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from ..models import Design, LightingPlan, Script, ShotList, VoiceClip
from ..render import audio, video
from ..render.raster import _font
from ..render.stage import Stage, ffmpeg_writer
from .base import Agent, RunContext
from .previs import render_all

VIDEO_VENDORS: dict = {}   # e.g. {"runway": fn(previs_clip, prompt, out)} once keys exist

TITLE_S = 3.0
CREDITS_S = 6.0


def grade_filter(lit) -> str:
    g = lit.grade or {}
    con, sat = g.get("contrast", 1.0), g.get("saturation", 1.0)
    gam, lift, gain = g.get("gamma", 1.0), g.get("lift", 0.0), g.get("gain", 1.0)
    warm = (lit.color_temp_k - 5600) / 5600.0          # negative = warmer grade
    rs, bs = round(-warm * 0.12, 3), round(warm * 0.12, 3)
    return (f"eq=contrast={con}:saturation={sat}:gamma={gam}:brightness={lift - (1 - gain) * 0.2:.3f},"
            f"colorbalance=rs={rs}:bs={bs}:rm={rs / 2}:bm={bs / 2},"
            f"vignette=PI/5,noise=alls=2:allf=t")


def line_schedule(ctx: RunContext, script: Script, shots: ShotList, clips: list[VoiceClip],
                  offset: float) -> tuple[dict, list, list]:
    """When every line is spoken: per-shot subtitles and absolute voice placements."""
    by_line = {c.line: c for c in clips}
    lines = {l.id: l for s in script.scenes for l in s.lines}
    names = {c.id: c.name for c in ctx.data["design"].characters}
    subs: dict[str, list] = {}
    voices, srt = [], []
    for sh in shots.shots:
        t = 0.3
        for lid in sh.lines:
            ln = lines.get(lid)
            if not ln:
                continue
            dur = by_line[lid].duration_s if lid in by_line else len(ln.text.split()) / 2.6 + 0.4
            subs.setdefault(sh.id, []).append([round(t, 3), round(t + dur + 0.25, 3),
                                               f"{names.get(ln.character, ln.character)}: {ln.text}"])
            start = offset + sh.start_s + t
            if lid in by_line:
                voices.append((start, ctx.dir / by_line[lid].path))
            srt.append((start, start + dur + 0.25, f"{names.get(ln.character, ln.character)}: {ln.text}"))
            t += dur + 0.15
    return subs, voices, srt


def srt_time(t: float) -> str:
    h, m = int(t // 3600), int(t % 3600 // 60)
    s = t % 60
    return f"{h:02d}:{m:02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def card(lines: list[tuple[str, int, tuple]], W: int, H: int) -> Image.Image:
    im = Image.new("RGB", (W, H), (8, 8, 12))
    d = ImageDraw.Draw(im)
    total = sum(sz + 14 for _, sz, _ in lines)
    y = (H - total) / 2
    for text, sz, col in lines:
        f = _font(int(sz * H / 720))
        tw = d.textlength(text, font=f)
        d.text(((W - tw) / 2, y), text, font=f, fill=col)
        y += f.size + 14 * H / 720
    return im


def write_card(path: Path, im: Image.Image, seconds: float, fps: int, fade: bool = True) -> None:
    W, H = im.size
    proc = ffmpeg_writer(path, W, H, fps)
    n = int(seconds * fps)
    black = Image.new("RGB", (W, H))
    for i in range(n):
        k = 1.0
        if fade:
            k = min(1.0, i / (fps * 0.8), (n - 1 - i) / (fps * 0.8))
        proc.stdin.write(Image.blend(black, im, max(0.0, k)).tobytes())
    proc.stdin.close()
    proc.wait()


class Finisher(Agent):
    role = "finisher"
    title = "Editor & Finisher"
    produces = "film"

    def run(self, ctx: RunContext, script: Script, design: Design, lighting: LightingPlan,
            shots: ShotList, voices: list[VoiceClip], version: int = 1) -> dict:
        s = ctx.settings
        W, H = s.final_width, s.final_height
        stage = Stage(script, design, lighting, shots)
        subs, voice_at, srt = line_schedule(ctx, script, shots, voices, TITLE_S)
        lit = {l.scene: l for l in lighting.scenes}
        vendor = self.provider(ctx)
        if vendor in VIDEO_VENDORS:
            ctx.log(self.role, f"{vendor} video model is configured but not yet implemented here", "warn")
        ctx.log(self.role, "rendering the final look from the white-model scenes")
        clips = render_all(ctx, self.role, stage, "final", W, H, "final/shots",
                           vf_for=lambda sh: grade_filter(lit[sh.scene]),
                           subs_for=lambda sh: subs.get(sh.id),
                           letterbox=ctx.brief.aspect == "2.39:1")

        tag = script.logline.split(". Based on the brief")[0]
        if len(tag) > 90:
            tag = tag[:88].rsplit(" ", 1)[0] + "…"
        title = card([(script.title, 64, (240, 236, 225)), (tag, 22, (170, 165, 155))], W, H)
        tpath = ctx.path("final", "title.mp4")
        write_card(tpath, title, TITLE_S, s.fps)
        roles = ctx.settings.roles
        credit_lines = [("A film by the AutoFilm agent crew", 34, (240, 236, 225))]
        crew = [("Screenwriter", "screenwriter"), ("Casting & design", "designer"),
                ("Cinematography", "cinematographer"), ("Lighting", "lighting"),
                ("Storyboards", "storyboard"), ("Voices", "voice"), ("Previs", "previs"),
                ("Finishing", "finisher"), ("Critic", "critic")]
        for label, role in crew:
            credit_lines.append((f"{label}  ·  {roles.get(role, 'offline')}", 22, (175, 170, 160)))
        credit_lines.append((f"Cast: " + ", ".join(c.name for c in design.characters), 22, (200, 195, 185)))
        cpath = ctx.path("final", "credits.mp4")
        write_card(cpath, card(credit_lines, W, H), CREDITS_S, s.fps)

        silent = ctx.path("final", f"film_v{version}_silent.mp4")
        video.concat([tpath] + clips + [cpath], silent)
        total = TITLE_S + sum(sh.duration_s for sh in shots.shots) + CREDITS_S

        scenes = []
        locs = {l.id: l for l in design.locations}
        for sc in script.scenes:
            sh_in = [sh for sh in shots.shots if sh.scene == sc.id]
            if sh_in:
                scenes.append((TITLE_S + sh_in[0].start_s, sum(x.duration_s for x in sh_in), sc.mood,
                               locs[sc.location].interior if sc.location in locs else True))
        ctx.progress(self.role, 0.95, "mixing sound")
        mixwav = audio.mix(total, voice_at, scenes, seed=ctx.brief.seed)
        wav = ctx.path("final", f"mix_v{version}.wav")
        audio.write_wav(wav, mixwav)
        out = ctx.path("final", f"film_v{version}.mp4")
        video.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav),
                   "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "afade=t=in:d=1,afade=t=out:st="
                   f"{max(0, total - 2):.2f}:d=2", "-shortest", "-movflags", "+faststart", str(out)])
        silent.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
        srt_path = ctx.path("final", f"film_v{version}.srt")
        srt_path.write_text("\n".join(f"{i + 1}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n"
                                      for i, (a, b, t) in enumerate(srt)))
        return {"video": ctx.rel(out), "srt": ctx.rel(srt_path), "duration_s": round(total, 2),
                "audio": audio.levels(mixwav), "voice_lines": len(voice_at),
                "subtitle_lines": len(srt), "engine": "builtin-final-look", "version": version,
                "title_s": TITLE_S}


"""AI critic: watches the finished film, scores it against a rubric and gives
specific, shot-level notes. Notes that carry a `fix` are machine-readable, so
the Director can route them back to the responsible agent and re-render.
"""
from __future__ import annotations

import subprocess
from collections import Counter

import numpy as np
from pydantic import BaseModel

from ..models import Design, LightingPlan, Review, ReviewNote, Script, ShotList
from ..providers.llm import ask_json
from ..render import camera
from .base import Agent, RunContext, dump

WEIGHTS = {"story": 0.2, "cinematography": 0.18, "continuity": 0.14, "pacing": 0.16,
           "sound": 0.12, "visuals": 0.12, "runtime": 0.08}

SYSTEM = """You are the Film Critic of an automated film crew. Score the film 0-10 in each
category (story, cinematography, continuity, pacing, sound, visuals, runtime) and give
specific notes tied to shot ids and timecodes. Be honest and concrete, like a film
school tutor. When a note can be fixed by re-cutting, add a machine fix string:
"split:Sxxx" (break a long take into angles), "vary:Sxxx" (change lens/move to avoid
a jump cut) or "trim:Sxxx:seconds". The measured metrics below are reliable facts."""


def tc(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def sample_luma(path, fps: float = 2.0, W: int = 96, H: int = 54) -> np.ndarray:
    """Decode the film at a low rate/size and return luma frames (n, H, W)."""
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf",
                        f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                       capture_output=True)
    a = np.frombuffer(p.stdout, np.uint8)
    return a[: len(a) // (W * H) * W * H].reshape(-1, H, W)


class _Opinion(BaseModel):
    scores: dict[str, float]
    summary: str
    notes: list[ReviewNote]


class Critic(Agent):
    role = "critic"
    title = "AI Critic"
    produces = "review"

    def run_model(self, ctx: RunContext, vendor: str, **kw) -> Review:
        base = self.run_offline(ctx, **kw)
        script: Script = kw["script"]
        shots: ShotList = kw["shots"]
        summary = [{"id": s.id, "scene": s.scene, "type": s.type, "lens": s.lens_mm, "move": s.move,
                    "dur": s.duration_s, "at": tc(s.start_s), "desc": s.description[:120]} for s in shots.shots]
        user = ("Screenplay:\n" + dump(script) + "\nShot list:\n" + dump(summary) +
                "\nMeasured metrics and the automatic checker's notes:\n" + base.model_dump_json(indent=1))
        op = ask_json(vendor, SYSTEM, user, _Opinion)
        scores = {k: max(0.0, min(10.0, float(op.scores.get(k, base.scores.get(k, 5))))) for k in WEIGHTS}
        overall = round(sum(scores[k] * w for k, w in WEIGHTS.items()) * 10, 1)
        # keep the machine fixes from the measured checks, add the model's notes
        notes = op.notes + [n for n in base.notes if n.fix and n.fix not in {m.fix for m in op.notes}]
        return Review(version=base.version, overall=overall, scores=scores, summary=op.summary,
                      notes=notes, provider=vendor)

    def run_offline(self, ctx: RunContext, script: Script, design: Design, lighting: LightingPlan,
                    shots: ShotList, film: dict, version: int = 1) -> Review:
        notes: list[ReviewNote] = []
        S = shots.shots
        sc_by = {s.id: s for s in script.scenes}
        lay = {l.scene: l for l in design.layouts}
        off = film.get("title_s", 0.0)

        # ---- story
        beats = {s.beat for s in script.scenes}
        story = 6.0 + sum(0.6 for b in ("setup", "inciting", "rising", "climax", "resolution") if b in beats)
        roles = {c.role for c in design.characters}
        if "antagonist" in roles:
            story += 0.5
        else:
            notes.append(ReviewNote(category="story", severity="minor",
                                    note="No antagonist: the conflict stays internal, so the climax lands softly."))
        avg_lines = np.mean([len(s.lines) for s in script.scenes]) if script.scenes else 0
        if avg_lines < 2:
            story -= 1
            notes.append(ReviewNote(category="story", severity="minor", note="Scenes are thin on dialogue."))
        story = min(10.0, story)

        # ---- cinematography
        types = Counter(s.type for s in S)
        lenses = {round(s.lens_mm) for s in S}
        moving = sum(1 for s in S if s.move != "static") / max(1, len(S))
        cine = 5.0 + min(3.0, len(types) * 0.45) + min(1.0, len(lenses) * 0.15) + (1.0 if 0.25 < moving < 0.8 else 0.3)
        if types.most_common(1) and types.most_common(1)[0][1] / max(1, len(S)) > 0.4:
            t, n = types.most_common(1)[0]
            cine -= 1
            notes.append(ReviewNote(category="cinematography", severity="minor",
                                    note=f"{n} of {len(S)} shots are {t}s; the coverage feels repetitive."))
        cine = min(10.0, cine)

        # ---- continuity
        cont = 10.0
        for s in S:
            if camera.crosses_line(s, lay[s.scene]):
                cont -= 1.5
                notes.append(ReviewNote(category="continuity", severity="major", shot=s.id,
                                        timecode=tc(off + s.start_s),
                                        note=f"{s.id} crosses the 180-degree line; screen direction flips.",
                                        fix=f"vary:{s.id}"))
        for a, b in zip(S, S[1:]):
            if a.scene == b.scene and a.type == b.type and a.subject == b.subject and abs(a.lens_mm - b.lens_mm) < 10:
                cont -= 0.7
                notes.append(ReviewNote(category="continuity", severity="minor", shot=b.id,
                                        timecode=tc(off + b.start_s),
                                        note=f"{a.id} to {b.id} is a jump cut: same subject, size and lens.",
                                        fix=f"vary:{b.id}"))
        cont = max(0.0, cont)

        # ---- pacing
        durs = np.array([s.duration_s for s in S]) if S else np.array([1.0])
        asl = float(durs.mean())
        pace = 10.0 - max(0.0, asl - 5.0) * 0.8 - max(0.0, 2.0 - asl) * 1.5
        run = 0
        for s in S:
            run = run + 1 if not s.lines else 0
            if run == 3:
                pace -= 0.4
                notes.append(ReviewNote(category="pacing", severity="minor", shot=s.id,
                                        timecode=tc(off + s.start_s),
                                        note=f"Three silent atmosphere shots in a row end at {s.id}; "
                                             f"the scene drifts. Give {s.id} a different lens and move.",
                                        fix=f"vary:{s.id}"))
            if len(s.lines) >= 2 and s.duration_s > 4.5:
                pace -= 0.5
                notes.append(ReviewNote(category="pacing", severity="minor", shot=s.id,
                                        timecode=tc(off + s.start_s),
                                        note=f"{s.id} plays a {len(s.lines)}-line exchange in one {s.move} "
                                             f"{s.type} ({s.duration_s:.1f}s). Shot/reverse-shot would "
                                             f"show each reaction.", fix=f"split:{s.id}"))
                continue
            if s.duration_s > 6.5 and s.move == "static":
                pace -= 0.6
                notes.append(ReviewNote(category="pacing", severity="major" if s.duration_s > 8 else "minor",
                                        shot=s.id, timecode=tc(off + s.start_s),
                                        note=(f"{s.id} holds a static {s.type} for {s.duration_s:.1f}s; "
                                      f"the scene loses energy. Cut it into two angles."),
                                        fix=f"split:{s.id}"))
        pace = max(0.0, min(10.0, pace))

        # ---- sound
        lines_total = sum(len(s.lines) for s in script.scenes)
        coverage = film.get("voice_lines", 0) / max(1, lines_total)
        lv = film.get("audio", {})
        sound = 4.0 + 4.0 * coverage
        rms = lv.get("rms_db", -60)
        if -32 <= rms <= -12:
            sound += 2.0
        else:
            notes.append(ReviewNote(category="sound", severity="minor",
                                    note=f"Overall loudness {rms} dBFS RMS is outside a comfortable range."))
        if coverage < 1:
            notes.append(ReviewNote(category="sound", severity="major" if coverage < 0.5 else "minor",
                                    note=f"Only {coverage:.0%} of lines are voiced; the rest rely on subtitles."))
        sound = min(10.0, sound)

        # ---- visuals: actually look at the film
        visuals = 8.0
        vpath = ctx.dir / film["video"]
        frames = sample_luma(vpath)
        dark_scenes: set[str] = set()
        if len(frames):
            for s in S:
                i0 = int((off + s.start_s) * 2)
                i1 = max(i0 + 1, int((off + s.start_s + s.duration_s) * 2))
                seg = frames[i0:i1]
                if not len(seg):
                    continue
                m, sd = float(seg.mean()), float(seg.std())
                if m < 28:
                    visuals -= 0.5
                    first = s.scene not in dark_scenes
                    dark_scenes.add(s.scene)
                    notes.append(ReviewNote(category="visuals", severity="minor", shot=s.id,
                                            timecode=tc(off + s.start_s),
                                            note=f"{s.id} is very dark (mean luma {m:.0f}); faces are hard to read."
                                                 + (f" Lift the lighting in {s.scene}." if first else ""),
                                            fix=f"brighten:{s.scene}" if first else None))
                elif m > 225:
                    visuals -= 0.5
                    notes.append(ReviewNote(category="visuals", severity="minor", shot=s.id,
                                            timecode=tc(off + s.start_s), note=f"{s.id} is overexposed."))
                elif sd < 12:
                    visuals -= 0.3
                    notes.append(ReviewNote(category="visuals", severity="info", shot=s.id,
                                            timecode=tc(off + s.start_s),
                                            note=f"{s.id} is flat (low contrast); the frame lacks depth."))
            moods = {sc_by[s.scene].mood for s in S if s.scene in sc_by}
            visuals += min(2.0, len(moods) * 0.4)
        visuals = max(0.0, min(10.0, visuals))

        # ---- runtime
        planned = sum(s.duration_s for s in S)
        err = abs(planned - ctx.brief.duration_s) / ctx.brief.duration_s
        runtime = max(0.0, 10.0 - err * 25)
        if err > 0.1:
            notes.append(ReviewNote(category="runtime", severity="minor",
                                    note=f"Cut runs {planned:.0f}s against a {ctx.brief.duration_s}s brief."))

        scores = {"story": story, "cinematography": cine, "continuity": cont, "pacing": pace,
                  "sound": sound, "visuals": visuals, "runtime": runtime}
        scores = {k: round(v, 1) for k, v in scores.items()}
        overall = round(sum(scores[k] * w for k, w in WEIGHTS.items()) * 10, 1)
        best = max(scores, key=scores.get)
        worst = min(scores, key=scores.get)
        summary = (f"Version {version}: {overall}/100. Strongest area is {best} ({scores[best]}/10); "
                   f"weakest is {worst} ({scores[worst]}/10). {len([n for n in notes if n.fix])} notes can be "
                   f"fixed automatically by re-cutting.")
        notes.sort(key=lambda n: {"major": 0, "minor": 1, "info": 2}[n.severity])
        return Review(version=version, overall=overall, scores=scores, summary=summary, notes=notes,
                      provider="offline-rubric")

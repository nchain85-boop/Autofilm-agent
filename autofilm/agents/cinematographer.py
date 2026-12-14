"""Cinematographer: coverage plan (shot list) for every scene.

Decides shot type, subject, lens, camera move and duration. Camera positions
are then solved geometrically (render/camera.py) from the blocking marks.
"""
from __future__ import annotations

from pydantic import BaseModel

from ..models import Design, Script, Shot, ShotList
from ..providers.llm import ask_json
from ..render import camera
from .base import Agent, RunContext, dump

SYSTEM = """You are the Cinematographer of an automated film crew. Plan coverage for each
scene: an establishing or wide shot, then shots that cover every dialogue line (each
line id must appear in exactly one shot's `lines`), with variety of shot types,
lenses (18-135 mm) and moves. Subjects are character ids. Keep the camera on one
side of the line of action (we enforce `side`=1). A shot's duration must be at least
the spoken length of its lines. Shot ids are S001, S002... in film order."""

LENS = {"establishing": 20, "wide": 24, "two-shot": 35, "medium": 40, "over-shoulder": 50,
        "close-up": 75, "reaction": 65, "insert": 60}

INTENSE = {"furious", "panicked", "resolute", "shaken", "urgent", "breathless", "threatening",
           "cold", "grim", "defiant", "sharp"}


class _Plan(BaseModel):
    shots: list[Shot]


def line_len(ctx: RunContext, line) -> float:
    """Spoken length of a line: real clip length if voice ran first, else an estimate."""
    clips = ctx.data.get("voice_index", {})
    if line.id in clips:
        return clips[line.id]
    return len(line.text.split()) / 2.6 + 0.5


class Cinematographer(Agent):
    role = "cinematographer"
    title = "Cinematographer"
    produces = "shots"

    def run_model(self, ctx: RunContext, vendor: str, script: Script, design: Design,
                  notes: list[str] | None = None) -> ShotList:
        timing = {l.id: round(line_len(ctx, l), 2) for s in script.scenes for l in s.lines}
        user = ("Screenplay:\n" + dump(script) + "\nBlocking:\n" + dump(design.layouts) +
                "\nSpoken length of each line in seconds: " + str(timing))
        if notes:
            user += "\nThe film critic asked for these changes:\n- " + "\n- ".join(notes)
        plan = ask_json(vendor, SYSTEM, user, _Plan)
        return self.finish(ctx, script, design, plan.shots, notes)

    def run_offline(self, ctx: RunContext, script: Script, design: Design,
                    notes: list[str] | None = None) -> ShotList:
        shots: list[Shot] = []
        layouts = {l.scene: l for l in design.layouts}
        cycle = ["over-shoulder", "close-up", "over-shoulder", "reaction", "medium", "close-up"]
        for si, sc in enumerate(script.scenes):
            lay = layouts[sc.id]
            chars = sc.characters
            first = si == 0
            mk = lambda **k: Shot(id="", scene=sc.id, **k)
            est_move = "crane-up" if first else ("pan" if si % 2 else "dolly-in")
            shots.append(mk(type="establishing", subject=chars[:2], lens_mm=LENS["establishing"],
                            move=est_move, duration_s=5.0 if first else 3.5,
                            description=f"Establish {sc.heading.title()}. {sc.action[0]}"))
            walkers = [m.character for m in lay.marks if m.end is not None]
            if walkers:
                shots.append(mk(type="wide", subject=walkers[:1], lens_mm=LENS["wide"], move="track",
                                duration_s=camera.WALK_S,
                                description=f"{walkers[0].title()} crosses to their mark."))
            # dialogue coverage. First pass groups quick exchanges into a single two-shot.
            lines = sc.lines
            i, k = 0, 0
            while i < len(lines):
                ln = lines[i]
                nxt = lines[i + 1] if i + 1 < len(lines) else None
                if (nxt and len(chars) >= 2 and line_len(ctx, ln) < 3.6 and line_len(ctx, nxt) < 3.6
                        and k % 3 == 0):
                    group = [ln, nxt]
                    st = "two-shot"
                    subj = [ln.character, nxt.character]
                    move = "static"
                else:
                    group = [ln]
                    st = "close-up" if ln.emotion in INTENSE else cycle[k % len(cycle)]
                    listener = next((c for c in chars if c != ln.character), ln.character)
                    subj = [listener] if st == "reaction" else [ln.character]
                    move = "dolly-in" if st == "close-up" and ln.emotion in INTENSE else (
                        "handheld" if sc.mood == "intense" else "static")
                dur = sum(line_len(ctx, g) for g in group) + 0.6
                shots.append(mk(type=st, subject=subj, lens_mm=LENS[st], move=move,
                                duration_s=round(dur, 2), lines=[g.id for g in group],
                                description=" / ".join(f"{g.character.title()}: \"{g.text}\"" for g in group)))
                if script.scenes and ctx.data.get("analysis", {}).get("obj", "~") in ln.text.lower() and k < 3:
                    shots.append(mk(type="insert", subject=[ln.character], lens_mm=LENS["insert"],
                                    move="dolly-in", duration_s=2.0,
                                    description=f"Insert: the {ctx.data['analysis']['obj']} in {ln.character.title()}'s hands."))
                i += len(group)
                k += 1
            # pad the scene up to its target with atmosphere shots
            have = sum(s.duration_s for s in shots if s.scene == sc.id)
            pad_moves = ["orbit", "pan", "dolly-out", "track"]
            j = 0
            while have < sc.target_s - 1.0 and j < 12:
                add = min(5.0, sc.target_s - have)
                st = ["wide", "medium", "two-shot"][j % 3]
                shots.append(mk(type=st, subject=chars[:2] if st != "medium" else chars[j % len(chars):][:1],
                                lens_mm=LENS[st], move=pad_moves[j % 4], duration_s=round(max(2.0, add), 2),
                                description=sc.action[j % len(sc.action)]))
                have += max(2.0, add)
                j += 1
        if script.scenes:
            last = script.scenes[-1]
            shots.append(Shot(id="", scene=last.id, type="wide", subject=last.characters[:2], lens_mm=22,
                              move="dolly-out", duration_s=5.0, description="Final image. Pull away and hold."))
        return self.finish(ctx, script, design, shots, notes)

    def revise(self, ctx: RunContext, script: Script, design: Design, prev: ShotList,
               fixes: list[str]) -> ShotList:
        """Apply the critic's machine fixes to the existing cut and re-solve cameras."""
        shots = [s.model_copy(deep=True) for s in prev.shots]
        ctx.log(self.role, f"applying {len(fixes)} fix(es): " + ", ".join(fixes))
        return self.finish(ctx, script, design, shots, fixes)

    # ------------------------------------------------------------------ shared
    def finish(self, ctx: RunContext, script: Script, design: Design, shots: list[Shot],
               notes: list[str] | None) -> ShotList:
        for i, sh in enumerate(shots):
            sh.id = sh.id or f"S{i + 1:03d}"
        if notes:
            shots = apply_notes(ctx, shots, notes)
        layouts = {l.scene: l for l in design.layouts}
        lines = {l.id: l for s in script.scenes for l in s.lines}
        t_scene: dict[str, float] = {}
        t = 0.0
        out = []
        for i, sh in enumerate(shots):
            sh.id = f"S{i + 1:03d}"
            sh.side = 1                      # enforce the 180 degree rule
            spoken = sum(line_len(ctx, lines[l]) for l in sh.lines if l in lines)
            sh.duration_s = round(max(sh.duration_s, spoken + 0.3, 1.2), 2)
            st = t_scene.get(sh.scene, 0.0)
            camera.solve(sh, layouts[sh.scene], design, scene_t=st + sh.duration_s / 2)
            t_scene[sh.scene] = st + sh.duration_s
            sh.start_s = round(t, 3)
            t += sh.duration_s
            out.append(sh)
        return ShotList(shots=out, notes=[f"{len(out)} shots, {t:.1f}s total"])


def apply_notes(ctx: RunContext, shots: list[Shot], notes: list[str]) -> list[Shot]:
    """Machine-readable critic fixes: 'split:S012', 'trim:S004:3.0', 'vary:S010'."""
    by_id = {s.id: s for s in shots}
    out: list[Shot] = []
    splits = {n.split(":")[1] for n in notes if n.startswith("split:")}
    trims = {n.split(":")[1]: float(n.split(":")[2]) for n in notes if n.startswith("trim:")}
    varies = {n.split(":")[1] for n in notes if n.startswith("vary:")}
    for s in shots:
        if s.id in splits and len(s.lines) >= 2:
            # break the static two-shot into shot / reverse shot
            for j, lid in enumerate(s.lines):
                spk = lid
                sub = s.model_copy(deep=True)
                sub.lines = [lid]
                sub.type = "over-shoulder" if j % 2 == 0 else "close-up"
                sub.lens_mm = LENS[sub.type]
                sub.move = "dolly-in" if j == len(s.lines) - 1 else "static"
                speaker = s.subject[j] if j < len(s.subject) else s.subject[0]
                sub.subject = [speaker]
                part = round(s.duration_s / len(s.lines), 2)
                sub.duration_s = part if j < len(s.lines) - 1 else round(s.duration_s - part * (len(s.lines) - 1), 2)
                sub.description = f"Split from {s.id} for rhythm: " + spk
                out.append(sub)
            continue
        if s.id in splits:   # long non-dialogue shot: cut it in two angles
            a, b = s.model_copy(deep=True), s.model_copy(deep=True)
            a.duration_s = round(s.duration_s / 2, 2)
            b.duration_s = round(s.duration_s - a.duration_s, 2)
            b.type = "medium" if s.type != "medium" else "wide"
            b.lens_mm = LENS[b.type]
            out += [a, b]
            continue
        if s.id in trims:
            s.duration_s = trims[s.id]
        if s.id in varies:
            s.move = "orbit" if s.move == "static" else "static"
            s.lens_mm = 32 if s.lens_mm > 40 else 65
        out.append(s)
    del by_id
    return out

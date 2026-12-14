"""Screenwriter: brief -> structured screenplay (beats, scenes, action, dialogue)."""
from __future__ import annotations

import random
import re

from ..models import Beat, Brief, DialogueLine, Scene, Script
from ..providers.llm import ask_json
from . import lexicon as L
from .base import Agent, RunContext

SYSTEM = """You are the Screenwriter in an automated film crew. Write a tight short film
screenplay that a 3D previs crew can stage: few locations, 2-4 characters, clear
blocking in the action lines, and dialogue that can be spoken aloud. Use five beats:
setup, inciting, rising, climax, resolution. Character ids must be lowercase slugs
(e.g. "mara"); every scene's `characters` lists ids used in its lines. Scene ids are
SC01, SC02...; line ids are SC01-L01... Keep total target_s equal to the requested
duration. Locations are lowercase slugs too."""


def scene_count(duration_s: int) -> int:
    return max(3, min(18, round(duration_s / 30)))


def beats_for(n: int) -> list[str]:
    """Spread the five-beat structure across n scenes."""
    if n <= 3:
        return ["inciting", "climax", "resolution"]
    plan = ["setup", "inciting"] + ["rising"] * (n - 4) + ["climax", "resolution"]
    return plan


class Analysis(dict):
    pass


def analyse(brief: Brief) -> dict:
    """Pull setting, job and key object out of the brief text."""
    text = brief.idea.lower()
    genre = brief.genre.lower() if brief.genre.lower() in L.GENRE_PLACES else "drama"
    places = [k for k in L.PLACES if re.search(rf"\b{k}", text)]
    def first(words):   # the word that appears earliest in the brief
        hits = [(m.start(), w) for w in words for m in [re.search(rf"\b{w}", text)] if m]
        return min(hits)[1] if hits else None
    job = first(L.JOBS)
    obj = first([o for o in L.OBJECTS if o != job]) or L.GENRE_OBJECT[genre]
    gender = "f" if re.search(r"\b(she|her|woman|girl|mother|sister|daughter)\b", text) else (
        "m" if re.search(r"\b(he|his|man|boy|father|brother|son)\b", text) else None)
    return {"genre": genre, "places": places, "job": job, "obj": obj, "gender": gender}


def make_title(brief: Brief, a: dict, rng: random.Random) -> str:
    if brief.title:
        return brief.title
    obj = a["obj"].title()
    options = [f"The {obj}", f"After the {obj}", f"What the {obj} Knew", f"The Last {obj}"]
    if a["places"]:
        options.append(f"The {a['places'][0].title()} {obj}")
    return rng.choice(options)


class Screenwriter(Agent):
    role = "screenwriter"
    title = "Screenwriter"
    produces = "script"

    def run_model(self, ctx: RunContext, vendor: str, notes: list[str] | None = None) -> Script:
        b = ctx.brief
        user = (f"Brief: {b.idea}\nGenre: {b.genre}. Tone: {b.tone}. Target length: {b.duration_s} s "
                f"in about {scene_count(b.duration_s)} scenes. Language: {b.language}.")
        if notes:
            user += "\nRevise for these reviewer notes:\n- " + "\n- ".join(notes)
        return ask_json(vendor, SYSTEM, user, Script)

    def run_offline(self, ctx: RunContext, notes: list[str] | None = None) -> Script:
        b = ctx.brief
        rng = random.Random(b.seed)
        a = analyse(b)
        ctx.data["analysis"] = a
        n = scene_count(b.duration_s)
        beat_plan = beats_for(n)

        # cast names (ids are slugs of names)
        g = a["gender"] or rng.choice("fm")
        other = "m" if g == "f" else "f"
        P = rng.choice(L.NAMES[g])
        A = rng.choice([x for x in L.NAMES[other]])
        X = rng.choice([x for x in L.NAMES[g] + L.NAMES[other] if x not in (P, A)])
        cast = {"P": P, "A": A, "X": X}
        use_x = n >= 4

        # locations: brief's own setting first, then genre pool
        pool = a["places"] + [p for p in L.GENRE_PLACES[a["genre"]] if p not in a["places"]]
        n_loc = max(1, min(len(pool), (n + 2) // 3))
        locs = pool[:n_loc]
        comps = L.COMPLICATIONS[a["genre"]][:]
        rng.shuffle(comps)

        per_scene = b.duration_s / n
        scenes: list[Scene] = []
        used_variants: dict[str, int] = {}
        for i, beat in enumerate(beat_plan):
            sid = f"SC{i + 1:02d}"
            loc = locs[0] if beat in ("setup", "resolution") else locs[i % len(locs)]
            place_name = L.PLACES[loc][0]
            comp = comps[i % len(comps)]
            fill = dict(P=P, A=A, X=X, obj=a["obj"], place=place_name.lower(),
                        place2=place_name.split()[-1].lower(), comp=comp,
                        comp_cap=comp[0].upper() + comp[1:], idea=b.idea)
            variants = L.LINES[beat]
            if beat == "rising" and not use_x:
                variants = [v for v in variants if all(s != "X" for s, _, _ in v)]
            if beat == "climax" and not use_x:
                variants = [[("P", "It's now or never.", "resolute"),
                             ("A", "Then do it. I'm right here.", "steady"),
                             ("P", "If this goes wrong, the {obj} was worth it.", "breathless"),
                             ("A", "It won't go wrong. Not tonight.", "firm")]]
            k = used_variants.get(beat, rng.randrange(len(variants)))
            used_variants[beat] = k + 1
            pattern = variants[k % len(variants)]
            # how many lines fit: about one line per 7 seconds of screen time
            want = max(3, round(per_scene / 5.5))
            lines_src = list(pattern)
            for step in range(1, len(variants)):   # add exchanges from other variants
                if len(lines_src) >= want:
                    break
                extra = variants[(k + step) % len(variants)]
                lines_src += [l for l in extra if l not in lines_src][:3]
            lines_src = lines_src[:max(want, 2)]
            lines = []
            chars: list[str] = []
            for j, (who, text, emo) in enumerate(lines_src):
                cid = cast[who].lower()
                if who == "X" and not use_x:
                    cid = cast["A"].lower()
                lines.append(DialogueLine(id=f"{sid}-L{j + 1:02d}", character=cid,
                                          text=text.format(**fill), emotion=emo))
                if cid not in chars:
                    chars.append(cid)
            if P.lower() not in chars:
                chars.insert(0, P.lower())
            acts = [s.format(**fill) for s in L.ACTIONS[beat]]
            tod = L.TIME_BY_BEAT[beat]
            heading = f"{'INT' if L.PLACES[loc][1] else 'EXT'}. {place_name.upper()} - {tod.upper()}"
            scenes.append(Scene(id=sid, heading=heading, location=loc, time_of_day=tod, beat=beat,
                                summary=f"{beat.title()}: " + acts[0], action=acts,
                                characters=chars, lines=lines, mood=L.MOOD_BY_BEAT[beat],
                                target_s=round(per_scene, 1)))

        title = make_title(b, a, rng)
        logline = (f"{P}, a {a['job'] or 'restless ' + ('woman' if g == 'f' else 'man')}, finds a "
                   f"{a['obj']} that changes everything. Based on the brief: \"{b.idea.strip()}\"")
        beats = [Beat(name=bt, summary=next(s.summary for s in scenes if s.beat == bt))
                 for bt in dict.fromkeys(beat_plan)]
        ctx.data["cast_slots"] = {"P": P.lower(), "A": A.lower(), "X": X.lower() if use_x else None,
                                  "job": a["job"], "gender": g}
        return Script(title=title, logline=logline, genre=a["genre"], tone=b.tone,
                      beats=beats, scenes=scenes)


def check_script(script: Script, brief: Brief) -> list[str]:
    """Director's gate: structural problems a later stage would trip over."""
    issues = []
    names = {b.name for b in script.beats} | {s.beat for s in script.scenes}
    for need in ("inciting", "climax"):
        if need not in names:
            issues.append(f"missing a {need} beat")
    total = sum(s.target_s for s in script.scenes)
    if abs(total - brief.duration_s) > brief.duration_s * 0.15:
        issues.append(f"scene timings add up to {total:.0f}s, brief asks for {brief.duration_s}s")
    for s in script.scenes:
        if not s.lines and not s.action:
            issues.append(f"{s.id} is empty")
    return issues

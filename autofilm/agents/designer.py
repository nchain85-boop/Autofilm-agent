"""Casting + production designer: characters, sets and per-scene blocking marks."""
from __future__ import annotations

import math
import random

from ..models import Character, Design, Location, Mark, Prop, SceneLayout, Script
from ..providers.llm import ask_json
from . import lexicon as L
from .base import Agent, RunContext, dump

SYSTEM = """You are the Casting Director and Production Designer of an automated film crew.
From the screenplay, define every character (visual description, wardrobe, a distinct
hex colour, height in metres, age) and every location as a simple 3D set: size in
metres (x width, z depth, the camera side is +z), wall colours and 4-8 props as boxes
with position (x, y=0, z), size (w, h, d) and yaw. Then block each scene: a start
mark (and optional end mark if they walk) and facing yaw for each character in it.
Keep characters inside the set and at least 0.8 m apart. Use the same ids as the script."""

PROP_SIZE = {
    "table": (1.6, 0.75, 0.9), "desk": (1.4, 0.76, 0.7), "chair": (0.5, 0.9, 0.5),
    "counter": (2.4, 0.95, 0.65), "window": (1.6, 1.3, 0.08), "lamp": (0.35, 1.6, 0.35),
    "crate": (0.8, 0.7, 0.8), "barrel": (0.6, 0.9, 0.6), "mast": (0.3, 6.0, 0.3),
    "rail": (4.0, 1.0, 0.08), "console": (1.8, 1.0, 0.6), "pillar": (0.5, 3.2, 0.5),
    "board": (3.0, 1.2, 0.06), "cabinet": (0.9, 1.9, 0.5), "bench": (1.8, 0.45, 0.5),
    "tree": (1.0, 5.5, 1.0), "rock": (1.4, 0.9, 1.1), "boat": (3.2, 0.8, 1.3),
    "post": (0.2, 1.6, 0.2), "car": (4.2, 1.45, 1.8), "sign": (1.2, 2.2, 0.1),
    "vent": (1.0, 1.2, 1.0), "water tank": (2.2, 2.8, 2.2), "pole": (0.08, 2.4, 0.08),
    "sofa": (2.0, 0.85, 0.9), "shelf": (1.8, 2.2, 0.4), "bed": (2.0, 0.6, 1.0),
    "plinth": (0.7, 1.1, 0.7),
}
WALL_PROPS = {"window", "board", "shelf", "cabinet", "counter", "sign", "rail"}

ESPEAK_VOICES = {"f": ["en-gb+f3", "en-us+f2", "en-gb+f4"], "m": ["en-gb+m3", "en-us+m2", "en-gb+m7"]}


def _shade(hex_: str, k: float) -> str:
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(c * k))) for c in (r, g, b))


def build_location(loc_id: str, rng: random.Random) -> Location:
    name, interior, kinds, floor, wall, size = L.PLACES.get(
        loc_id, (loc_id.replace("-", " ").title(), True, ["table", "chair", "lamp"], "#777068", "#b0aaa0", (10, 8)))
    W, D = size
    props: list[Prop] = []
    taken: list[tuple[float, float, float]] = []
    for i, kind in enumerate(kinds):
        w, h, d = PROP_SIZE.get(kind, (1, 1, 1))
        for _ in range(40):
            if kind in WALL_PROPS and interior:
                x = rng.uniform(-W / 2 + w / 2 + 0.3, W / 2 - w / 2 - 0.3)
                z = -D / 2 + d / 2 + 0.02
                y = 1.0 if kind in ("window", "board", "sign") else 0.0
            else:
                x = rng.uniform(-W / 2 + 1, W / 2 - 1)
                z = rng.uniform(-D / 2 + 1, D / 2 - 2)
                y = 0.0
                if abs(x) < 2.4 and -1.6 < z < 1.6:   # keep the acting area clear
                    continue
            r = max(w, d) / 2 + 0.3
            if all(math.hypot(x - tx, z - tz) > r + tr for tx, tz, tr in taken):
                break
        taken.append((x, z, max(w, d) / 2))
        yaw = 0.0 if kind in WALL_PROPS else rng.choice([0, 15, -20, 90, 35])
        props.append(Prop(id=f"{loc_id}-{kind.replace(' ', '')}{i}", kind=kind, pos=(round(x, 2), y, round(z, 2)),
                          size=(w, h, d), rot=yaw, color=_shade(wall, rng.uniform(0.6, 0.85))))
    desc = f"{name}. {'Interior' if interior else 'Exterior'} set, {W} x {D} m, with " + \
        ", ".join(dict.fromkeys(kinds)) + "."
    return Location(id=loc_id, name=name, description=desc, interior=interior, size=(W, D),
                    floor_color=floor, wall_color=wall, props=props)


def block_scene(scene, cast_roles: dict[str, str], rng: random.Random) -> SceneLayout:
    chars = scene.characters
    speakers = [l.character for l in scene.lines]
    pair = [c for c in dict.fromkeys(speakers) if c in chars][:2]
    marks: list[Mark] = []
    base = [(-1.0, 0.0, 0.4), (1.0, 0.0, 0.0), (0.2, 0.0, -1.6), (-2.2, 0.0, -1.0)]
    for i, c in enumerate(chars):
        x, y, z = base[i % len(base)]
        start = (x + rng.uniform(-0.15, 0.15), 0.0, z + rng.uniform(-0.15, 0.15))
        end = None
        if scene.beat in ("inciting", "climax") and i == 0:
            end, start = start, (start[0] - 2.6, 0.0, start[2] + 1.4)
        if scene.beat == "rising" and cast_roles.get(c) == "antagonist":
            end, start = start, (start[0] + 3.0, 0.0, start[2] - 1.2)
        marks.append(Mark(character=c, start=start, end=end))
    # face the nearest scene partner (or the camera side when alone)
    for m in marks:
        px, _, pz = m.end or m.start
        others = sorted((o for o in marks if o is not m),
                        key=lambda o: math.hypot((o.end or o.start)[0] - px, (o.end or o.start)[2] - pz))
        tx, tz = ((others[0].end or others[0].start)[0], (others[0].end or others[0].start)[2]) if others else (px, pz + 3)
        m.facing = round(math.degrees(math.atan2(tx - px, tz - pz)), 1)
    axis = (pair[0], pair[1]) if len(pair) == 2 else None
    return SceneLayout(scene=scene.id, location=scene.location, marks=marks, axis=axis)


class Designer(Agent):
    role = "designer"
    title = "Casting & Production Designer"
    produces = "design"

    def run_model(self, ctx: RunContext, vendor: str, script: Script) -> Design:
        d = ask_json(vendor, SYSTEM, "Screenplay:\n" + dump(script), Design)
        return self._repair(ctx, script, d)

    def _repair(self, ctx: RunContext, script: Script, d: Design) -> Design:
        """Fill anything the model left out, so later stages never hit a missing id."""
        offline = self.run_offline(ctx, script=script)
        have_c = {c.id for c in d.characters}
        d.characters += [c for c in offline.characters if c.id not in have_c]
        have_l = {l.id for l in d.locations}
        d.locations += [l for l in offline.locations if l.id not in have_l]
        have_s = {x.scene for x in d.layouts}
        d.layouts += [x for x in offline.layouts if x.scene not in have_s]
        return d

    def run_offline(self, ctx: RunContext, script: Script) -> Design:
        rng = random.Random(ctx.brief.seed * 31 + 3)
        slots = ctx.data.get("cast_slots", {})
        roles = {}
        if slots:
            roles = {slots["P"]: "protagonist", slots["A"]: "ally"}
            if slots.get("X"):
                roles[slots["X"]] = "antagonist"
        ids = list(dict.fromkeys(c for s in script.scenes for c in s.characters))
        chars = []
        palette = L.PALETTE[:]
        rng.shuffle(palette)
        for i, cid in enumerate(ids):
            role = roles.get(cid, "protagonist" if i == 0 else "support")
            gender = "f" if cid.title() in L.NAMES["f"] else "m"
            job = slots.get("job") if role == "protagonist" else None
            age = rng.randint(24, 62)
            wardrobe = L.WARDROBE[(i + ctx.brief.seed) % len(L.WARDROBE)]
            chars.append(Character(
                id=cid, name=cid.title(), role=role, age=age,
                description=(f"{cid.title()}, {age}, the {role}" + (f", a {job}" if job else "") +
                             f". {'Guarded' if role == 'antagonist' else 'Open'} posture, "
                             f"{'sharp' if role == 'antagonist' else 'tired but warm'} eyes."),
                wardrobe=wardrobe, color=palette[i % len(palette)],
                height=round(rng.uniform(1.62, 1.72) if gender == "f" else rng.uniform(1.74, 1.88), 2),
                voice=ESPEAK_VOICES[gender][i % 3], pitch=rng.randint(38, 62)))
        cast_roles = {c.id: c.role for c in chars}
        locs = [build_location(l, rng) for l in dict.fromkeys(s.location for s in script.scenes)]
        layouts = [block_scene(s, cast_roles, rng) for s in script.scenes]
        return Design(characters=chars, locations=locs, layouts=layouts)

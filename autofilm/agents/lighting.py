"""Lighting designer: key/fill/ambient, colour temperature, sky and grade per scene."""
from __future__ import annotations

import math
import zlib

from pydantic import BaseModel

from ..models import Design, LightingPlan, SceneLighting, Script
from ..providers.llm import ask_json
from .base import Agent, RunContext, dump

SYSTEM = """You are the Lighting Designer / colourist of an automated film crew. For each
scene choose a motivated key light direction (a unit vector the light travels along;
y must be negative, light comes from above), colours as hex, key intensity 0.4-1.6,
fill ratio 0.1-0.8, sky gradient, fog 0-0.6, colour temperature in Kelvin and a grade
{lift, gamma, gain, saturation, contrast} near 1.0 (lift near 0). Explain each choice
in `rationale`. Match time of day and mood; keep scenes in one location consistent."""

TOD = {
    #           key K, sky top,   sky bottom, ambient,  key elev deg, intensity
    "dawn":  (3800, "#6d7fa6", "#f2b98c", "#6e6a7a", 12, 0.9),
    "day":   (5600, "#5d8fc9", "#cfe0ef", "#8c8f94", 55, 1.25),
    "dusk":  (3200, "#3b3f6b", "#e58a5c", "#5d5068", 8, 0.85),
    "night": (7500, "#0c1222", "#26324d", "#3a4560", 35, 0.7),
}
MOOD = {
    "calm":    dict(fill=0.55, sat=0.95, con=0.95, fog=0.05),
    "curious": dict(fill=0.45, sat=1.0, con=1.0, fog=0.08),
    "tense":   dict(fill=0.22, sat=0.8, con=1.15, fog=0.18),
    "intense": dict(fill=0.15, sat=0.85, con=1.25, fog=0.25),
    "warm":    dict(fill=0.6, sat=1.1, con=0.95, fog=0.06),
    "neutral": dict(fill=0.45, sat=1.0, con=1.0, fog=0.05),
}


def kelvin_to_hex(k: int) -> str:
    t = k / 100.0
    r = 255 if t <= 66 else 329.7 * ((t - 60) ** -0.1332)
    g = 99.47 * math.log(t) - 161.1 if t <= 66 else 288.1 * ((t - 60) ** -0.0755)
    b = 255 if t >= 66 else (0 if t <= 19 else 138.5 * math.log(t - 10) - 305.0)
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, c))) for c in (r, g, b))


def _lift(hex_: str, k: float) -> str:
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(min(255, int(c * k + 12)) for c in (r, g, b))


class _Plan(BaseModel):
    scenes: list[SceneLighting]


class LightingDesigner(Agent):
    role = "lighting"
    title = "Lighting Designer"
    produces = "lighting"

    def run_model(self, ctx: RunContext, vendor: str, script: Script, design: Design) -> LightingPlan:
        brief = [{"scene": s.id, "heading": s.heading, "mood": s.mood, "beat": s.beat,
                  "location": s.location} for s in script.scenes]
        plan = ask_json(vendor, SYSTEM, "Scenes:\n" + dump(brief), _Plan)
        have = {l.scene for l in plan.scenes}
        extra = self.run_offline(ctx, script, design).scenes
        return LightingPlan(scenes=plan.scenes + [l for l in extra if l.scene not in have])

    def run_offline(self, ctx: RunContext, script: Script, design: Design) -> LightingPlan:
        out = []
        locs = {l.id: l for l in design.locations}
        for i, s in enumerate(script.scenes):
            k, top, bottom, amb, elev, inten = TOD[s.time_of_day]
            m = MOOD.get(s.mood, MOOD["neutral"])
            interior = locs[s.location].interior if s.location in locs else True
            # interiors at night are motivated by a practical lamp: warmer, lower
            if interior and s.time_of_day == "night":
                k, elev, inten = 3000, 28, 0.95
            az = math.radians(35 + 50 * ((zlib.crc32(s.location.encode()) % 7) / 7.0))   # stable per location
            el = math.radians(elev)
            key_dir = (-math.cos(el) * math.sin(az), -math.sin(el), -math.cos(el) * math.cos(az))
            gain = 1.05 if s.mood in ("warm", "calm") else 1.0
            out.append(SceneLighting(
                scene=s.id, key_dir=tuple(round(x, 3) for x in key_dir), key_color=kelvin_to_hex(k),
                key_intensity=inten, fill_ratio=m["fill"], ambient_color=amb, sky_top=top,
                sky_bottom=bottom, fog=m["fog"] + (0.1 if not interior and s.time_of_day == "dawn" else 0),
                color_temp_k=k,
                grade={"lift": 0.02 if s.mood in ("tense", "intense") else 0.0, "gamma": 1.0,
                       "gain": gain, "saturation": m["sat"], "contrast": m["con"]},
                rationale=(f"{s.time_of_day.title()} {'interior' if interior else 'exterior'}, {s.mood} mood: "
                           f"{k}K key at {elev} deg elevation, fill ratio {m['fill']:.2f} "
                           f"{'for hard, contrasty shadows' if m['fill'] < 0.3 else 'for soft, open faces'}.")))
        return LightingPlan(scenes=out)

    def revise(self, ctx: RunContext, plan: LightingPlan, fixes: list[str]) -> LightingPlan:
        """Critic fixes such as 'brighten:SC03': more key and ambient, a touch more gain."""
        scenes = {f.split(":")[1] for f in fixes if f.startswith("brighten:")}
        out = plan.model_copy(deep=True)
        for l in out.scenes:
            if l.scene in scenes:
                l.key_intensity = round(min(1.8, l.key_intensity * 1.35), 2)
                l.fill_ratio = round(min(0.8, l.fill_ratio + 0.15), 2)
                l.ambient_color = _lift(l.ambient_color, 1.35)
                l.grade = {**l.grade, "gain": round(l.grade.get("gain", 1.0) + 0.08, 2),
                           "lift": max(0.0, l.grade.get("lift", 0.0) - 0.02) + 0.03}
                l.rationale += " Revised after review: lifted key, fill and ambience so faces read."
        ctx.log(self.role, f"brightened {', '.join(sorted(scenes))}")
        return out

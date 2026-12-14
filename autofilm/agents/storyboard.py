"""Storyboard artist + prompt writer.

For every shot it writes the image prompt and the video prompt (the "prompts"
deliverable), then draws a board frame. The white-model key frame is the
reference, so boards always match the blocking and lens of the previs.
Offline it turns that key frame into a pencil-and-marker sketch panel.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from ..models import Design, LightingPlan, Script, Shot, ShotList, StoryboardFrame
from ..providers import media
from ..render import camera
from ..render.raster import _font, shot_camera
from ..render.stage import Stage
from .base import Agent, RunContext

STYLE = "cinematic storyboard frame, film still composition"


def image_prompt(shot: Shot, script: Script, design: Design, lighting: LightingPlan) -> str:
    sc = next(s for s in script.scenes if s.id == shot.scene)
    chars = {c.id: c for c in design.characters}
    lit = next(l for l in lighting.scenes if l.scene == shot.scene)
    who = "; ".join(f"{chars[c].name}: {chars[c].description} Wearing {chars[c].wardrobe}"
                    for c in shot.subject if c in chars)
    return (f"{STYLE}. {sc.heading}. {shot.type} shot, {shot.lens_mm:.0f}mm lens, camera move: {shot.move}. "
            f"{shot.description} Characters: {who}. Lighting: {lit.rationale} Colour temperature "
            f"{lit.color_temp_k}K. Mood: {sc.mood}. Keep the exact composition, blocking and camera angle "
            f"of the reference white-model frame.")


def video_prompt(shot: Shot, script: Script, design: Design, lighting: LightingPlan) -> str:
    return (image_prompt(shot, script, design, lighting).replace(STYLE, "photoreal cinematic shot") +
            f" Duration {shot.duration_s:.1f}s. Follow the camera path and character motion of the "
            f"reference previs clip exactly; restyle it into a finished live-action look.")


def sketch(im: Image.Image) -> Image.Image:
    """Pencil look: edges + soft tone on warm paper."""
    g = ImageOps.grayscale(im)
    edges = g.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 - min(255, v * 4))
    tone = g.filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: 150 + v * 0.42)
    a = np.minimum(np.asarray(edges, np.float32), np.asarray(tone, np.float32))
    rng = np.random.default_rng(3)
    a = a - rng.normal(0, 5, a.shape)              # paper grain
    a = np.clip(a, 0, 255).astype(np.uint8)
    paper = np.stack([a * 1.0, a * 0.97, a * 0.9], -1).clip(0, 255).astype(np.uint8)
    return Image.fromarray(paper)


def panel(img: Image.Image, shot: Shot, scene_heading: str) -> Image.Image:
    W, H = img.size
    pad, cap = 18, 74
    out = Image.new("RGB", (W + pad * 2, H + pad * 2 + cap), (246, 242, 233))
    out.paste(img, (pad, pad))
    d = ImageDraw.Draw(out)
    d.rectangle([pad - 2, pad - 2, pad + W + 1, pad + H + 1], outline=(30, 30, 30), width=3)
    f1, f2 = _font(22), _font(16)
    d.text((pad, H + pad + 10), f"{shot.id}  ·  {shot.type.upper()}  ·  {shot.lens_mm:.0f}mm  ·  "
           f"{shot.move}  ·  {shot.duration_s:.1f}s", font=f1, fill=(20, 20, 20))
    desc = shot.description if len(shot.description) < 110 else shot.description[:107] + "..."
    d.text((pad, H + pad + 40), f"{scene_heading}  —  {desc}", font=f2, fill=(70, 60, 50))
    # camera move arrow
    cx, cy = pad + W - 70, pad + 50
    arrows = {"dolly-in": (0, 0, "IN"), "dolly-out": (0, 0, "OUT"), "pan": (40, 0, "PAN"),
              "track": (40, 0, "TRACK"), "crane-up": (0, -35, "CRANE"), "orbit": (30, -10, "ORBIT")}
    if shot.move in arrows:
        dx, dy, label = arrows[shot.move]
        col = (200, 40, 40)
        if dx or dy:
            d.line([cx - dx, cy - dy, cx + dx, cy + dy], fill=col, width=5)
            ang = math.atan2(dy, dx)
            tip = (cx + dx, cy + dy)
            d.polygon([tip, (tip[0] - 14 * math.cos(ang - 0.5), tip[1] - 14 * math.sin(ang - 0.5)),
                       (tip[0] - 14 * math.cos(ang + 0.5), tip[1] - 14 * math.sin(ang + 0.5))], fill=col)
        else:
            r = 22 if label == "IN" else 30
            d.rectangle([cx - r, cy - r * 0.6, cx + r, cy + r * 0.6], outline=col, width=4)
        d.text((cx - 28, cy + 26), label, font=f2, fill=col)
    return out


class StoryboardArtist(Agent):
    role = "storyboard"
    title = "Storyboard Artist"
    produces = "storyboards"

    def run(self, ctx: RunContext, script: Script, design: Design, lighting: LightingPlan,
            shots: ShotList) -> list[StoryboardFrame]:
        vendor = self.provider(ctx)
        stage = Stage(script, design, lighting, shots)
        heads = {s.id: s.heading for s in script.scenes}
        prompts = {}
        frames: list[StoryboardFrame] = []
        refs = []
        W, H = 960, 540
        for sh in shots.shots:
            r = stage.renderer(sh.scene, "white")
            c, l = shot_camera(sh, 0.5, sh.start_s)
            key = r.frame(c, l, camera.fov_from_lens(sh.lens_mm), W, H,
                          t=stage.scene_t0[sh.id] + sh.duration_s / 2, labels=True)
            ref = ctx.path("boards", "ref", f"{sh.id}.png")
            key.save(ref)
            refs.append((sh, ref))
            prompts[sh.id] = {"image": image_prompt(sh, script, design, lighting),
                              "video": video_prompt(sh, script, design, lighting)}
        ctx.save("prompts", prompts)

        def one(item):
            sh, ref = item
            out = ctx.path("boards", f"{sh.id}.png")
            used = "offline-sketch"
            if vendor in media.IMAGE_VENDORS:
                try:
                    media.IMAGE_VENDORS[vendor](prompts[sh.id]["image"], ref, out)
                    used = vendor
                    img = Image.open(out).convert("RGB").resize((W, H))
                    panel(img, sh, heads[sh.scene]).save(out)
                except Exception as e:
                    ctx.log(self.role, f"{vendor} image failed for {sh.id} ({e}); sketching offline", "warn")
                    used = "offline-sketch"
            if used == "offline-sketch":
                panel(sketch(Image.open(ref)), sh, heads[sh.scene]).save(out, optimize=False)
            return StoryboardFrame(shot=sh.id, image=ctx.rel(out), prompt=prompts[sh.id]["image"], provider=used)

        workers = 4 if vendor in media.IMAGE_VENDORS else 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, fr in enumerate(pool.map(one, refs)):
                frames.append(fr)
                ctx.progress(self.role, (i + 1) / len(refs), fr.shot)
        return frames

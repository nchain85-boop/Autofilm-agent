"""Built-in white-model renderer (numpy + Pillow, no GPU, no Blender needed).

Renders the same scene description the Blender script uses: a set (floor,
walls, props as boxes) and characters as simple mannequins. Two looks:

* "white"  - grey clay previs with edge lines, name tags and a burn-in HUD
* "final"  - coloured materials, motivated key/fill light, sky and fog,
             later graded by the finisher

Static geometry is lit once per scene; each frame only projects, sorts and
fills polygons (painter's algorithm), so a 640x360 frame takes a few ms.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..models import Character, Location, SceneLayout, SceneLighting, Shot
from . import camera as cam_mod

NEAR = 0.08


def hex_rgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float) / 255.0


def _font(size: int):
    for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ------------------------------------------------------------------ geometry
@dataclass
class Mesh:
    verts: np.ndarray      # (N,3)
    faces: np.ndarray      # (F,4) indices; triangles repeat their last index
    color: np.ndarray      # (F,3) base colour per face
    two_sided: bool = False
    kind: str = "prop"


def quad_grid(origin, u, v, nu, nv, color, kind, two_sided=False) -> Mesh:
    origin, u, v = (np.array(x, float) for x in (origin, u, v))
    verts = [origin + u * (i / nu) + v * (j / nv) for j in range(nv + 1) for i in range(nu + 1)]
    faces = []
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            faces.append([a, a + 1, a + nu + 2, a + nu + 1])
    col = np.tile(hex_rgb(color) if isinstance(color, str) else color, (len(faces), 1))
    return Mesh(np.array(verts), np.array(faces), col, two_sided, kind)


def box(center, size, yaw_deg, color, kind="prop") -> Mesh:
    cx, cy, cz = center
    w, h, d = size
    x, z = w / 2, d / 2
    v = np.array([[-x, 0, -z], [x, 0, -z], [x, 0, z], [-x, 0, z],
                  [-x, h, -z], [x, h, -z], [x, h, z], [-x, h, z]], float)
    a = math.radians(yaw_deg)
    R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    v = v @ R.T + np.array([cx, cy, cz])
    f = np.array([[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]])
    return Mesh(v, f, np.tile(hex_rgb(color), (6, 1)), False, kind)


def prism(radius_b, radius_t, y0, y1, sides=8):
    verts, faces = [], []
    for i in range(sides):
        a = 2 * math.pi * i / sides
        verts.append([radius_b * math.cos(a), y0, radius_b * math.sin(a)])
    for i in range(sides):
        a = 2 * math.pi * i / sides
        verts.append([radius_t * math.cos(a), y1, radius_t * math.sin(a)])
    for i in range(sides):
        j = (i + 1) % sides
        faces.append([i, i + sides, j + sides, j])
    faces.append(list(range(sides))[::-1][:4])          # caps are approximated
    faces.append(list(range(sides, 2 * sides))[:4])
    return np.array(verts, float), faces


def sphere(radius, cy, rings=5, segs=8):
    verts = [[0, cy + radius, 0]]
    for r in range(1, rings):
        phi = math.pi * r / rings
        for s in range(segs):
            th = 2 * math.pi * s / segs
            verts.append([radius * math.sin(phi) * math.cos(th), cy + radius * math.cos(phi),
                          radius * math.sin(phi) * math.sin(th)])
    verts.append([0, cy - radius, 0])
    faces = []
    for s in range(segs):
        faces.append([0, 1 + (s + 1) % segs, 1 + s, 1 + s])
    for r in range(rings - 2):
        for s in range(segs):
            a = 1 + r * segs + s
            b = 1 + r * segs + (s + 1) % segs
            faces.append([a, b, b + segs, a + segs])
    last = len(verts) - 1
    base = 1 + (rings - 2) * segs
    for s in range(segs):
        faces.append([base + s, base + (s + 1) % segs, last, last])
    return np.array(verts, float), faces


def mannequin(ch: Character, look: str) -> list[tuple[np.ndarray, list, np.ndarray]]:
    """Local-space parts: (verts, faces, colour). Facing +z."""
    h = ch.height
    body = hex_rgb(ch.color) if look == "final" else np.array([0.86, 0.86, 0.86])
    skin = np.array([0.86, 0.70, 0.58]) if look == "final" else np.array([0.92, 0.92, 0.92])
    legs = np.array([0.22, 0.22, 0.26]) if look == "final" else np.array([0.78, 0.78, 0.78])
    parts = []
    v, f = prism(0.14, 0.17, 0.0, h * 0.47, 8)
    parts.append((v, f, legs))
    v, f = prism(0.17, 0.21, h * 0.47, h * 0.80, 8)
    parts.append((v, f, body))
    v, f = prism(0.045, 0.045, h * 0.80, h * 0.85, 6)
    parts.append((v, f, skin))
    v, f = sphere(h * 0.075, h * 0.89, 5, 8)
    parts.append((v, f, skin))
    nose = np.array([[-0.04, h * 0.875, 0.10], [0.04, h * 0.875, 0.10], [0.0, h * 0.905, 0.175],
                     [0.0, h * 0.85, 0.15]])
    parts.append((nose, [[0, 1, 2, 2], [1, 0, 3, 3]], skin * 0.85))
    for side in (-1, 1):   # arms
        v, f = prism(0.045, 0.05, h * 0.42, h * 0.78, 6)
        v = v + np.array([side * 0.24, 0, 0.02])
        parts.append((v, f, body * 0.92))
    return parts


# ------------------------------------------------------------------ scene
class SceneRenderer:
    def __init__(self, location: Location, layout: SceneLayout, chars: list[Character],
                 lighting: SceneLighting, look: str = "white"):
        self.loc, self.layout, self.look, self.L = location, layout, look, lighting
        self.chars = {c.id: c for c in chars if any(m.character == c.id for m in layout.marks)}
        self.key_dir = np.array(lighting.key_dir, float)
        self.key_dir /= np.linalg.norm(self.key_dir) + 1e-9
        self.fill_dir = np.array([-self.key_dir[0], self.key_dir[1] * 0.5, -self.key_dir[2]])
        self.fill_dir /= np.linalg.norm(self.fill_dir) + 1e-9
        if look == "white":
            self.key_col = np.array([1.0, 1.0, 1.0]) * 0.95
            self.amb = np.array([0.42, 0.42, 0.44])
            self.fill_k = 0.35
        else:
            self.key_col = hex_rgb(lighting.key_color) * lighting.key_intensity
            self.amb = hex_rgb(lighting.ambient_color) * 0.75
            self.fill_k = lighting.fill_ratio
        self.static = self._build_static()
        self.char_parts = {cid: mannequin(c, look) for cid, c in self.chars.items()}

    # build floor / walls / props once and light them once
    def _build_static(self):
        W, D = self.loc.size
        meshes: list[Mesh] = []
        white = self.look == "white"
        fc = "#bdbdbd" if white else self.loc.floor_color
        wc = "#d6d6d6" if white else self.loc.wall_color
        if self.loc.interior:
            meshes.append(quad_grid((-W / 2, 0, -D / 2), (0, 0, D), (W, 0, 0), max(2, int(D)), max(2, int(W)), fc, "floor", True))
            Hh = self.loc.wall_height
            meshes.append(quad_grid((-W / 2, 0, -D / 2), (W, 0, 0), (0, Hh, 0), max(2, int(W / 1.5)), 2, wc, "wall", True))
            meshes.append(quad_grid((-W / 2, 0, D / 2), (0, 0, -D), (0, Hh, 0), max(2, int(D / 1.5)), 2, wc, "wall", True))
            meshes.append(quad_grid((W / 2, 0, -D / 2), (0, 0, D), (0, Hh, 0), max(2, int(D / 1.5)), 2, wc, "wall", True))
        else:
            G = 60.0
            meshes.append(quad_grid((-G / 2, 0, -G / 2), (0, 0, G), (G, 0, 0), 20, 20, fc, "floor", True))
        for p in self.loc.props:
            col = "#c8c8c8" if white else p.color
            meshes.append(box(p.pos, p.size, p.rot, col))
        verts, faces, cols, two = [], [], [], []
        off = 0
        for m in meshes:
            verts.append(m.verts)
            faces.append(m.faces + off)
            cols.append(m.color)
            two += [m.two_sided or m.kind in ("floor", "wall")] * len(m.faces)
            off += len(m.verts)
        V = np.vstack(verts)
        F = np.vstack(faces)
        C = np.vstack(cols)
        N = self._normals(V, F)
        lit = self._shade(C, N, two=np.array(two))
        is_floor = np.zeros(len(F), bool)
        fl = 0
        for m in meshes:
            if m.kind == "floor":
                is_floor[fl:fl + len(m.faces)] = True
            fl += len(m.faces)
        return dict(V=V, F=F, N=N, C=lit, two=np.array(two), floor=is_floor)

    @staticmethod
    def _normals(V, F):
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n, axis=1, keepdims=True)
        return n / np.maximum(ln, 1e-9)

    def _shade(self, C, N, two=None):
        nd = N.copy()
        k = -(nd @ self.key_dir)
        f = -(nd @ self.fill_dir)
        if two is not None:
            k = np.where(two, np.abs(k), k)
            f = np.where(two, np.abs(f), f)
        k = np.clip(k, 0, 1)[:, None]
        f = np.clip(f, 0, 1)[:, None]
        sky = np.clip(N[:, 1], 0, 1)[:, None] * 0.15
        light = self.amb + self.key_col * k + self.key_col * self.fill_k * f * 0.6 + sky
        return np.clip(C * light, 0, 1)

    def _char_geo(self, t: float):
        out = []
        for cid, parts in self.char_parts.items():
            p = cam_mod.char_pos(self.layout, cid, t)
            yaw = math.radians(cam_mod.char_facing(self.layout, cid, t))
            walking = any(m.character == cid and m.end is not None for m in self.layout.marks) and t < cam_mod.WALK_S
            bob = 0.03 * abs(math.sin(t * 7.0)) if walking else 0.006 * math.sin(t * 1.7 + len(cid))
            R = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
            for v, f, col in parts:
                wv = v @ R.T + p + np.array([0, bob, 0])
                F = np.array(f)
                N = self._normals(wv, F)
                out.append((wv, F, self._shade(np.tile(col, (len(F), 1)), N), N, cid))
        return out

    # ------------------------------------------------------------------ frame
    def frame(self, cam_pos, look_at, fov, W, H, t=0.0, hud: str | None = None,
              labels: bool = True, edges: bool | None = None) -> Image.Image:
        edges = (self.look == "white") if edges is None else edges
        c = np.array(cam_pos, float)
        fwd = np.array(look_at, float) - c
        fwd /= np.linalg.norm(fwd) + 1e-9
        right = np.cross(fwd, [0, 1, 0])
        right /= np.linalg.norm(right) + 1e-9
        up = np.cross(right, fwd)
        focal = (W / 2) / math.tan(fov / 2)

        img = Image.new("RGB", (W, H))
        self._background(img)
        draw = ImageDraw.Draw(img, "RGBA")
        fog = self.L.fog if self.look == "final" else 0.0
        fog_col = hex_rgb(self.L.sky_bottom) * 0.8 if self.look == "final" else None

        polys = []   # (depth, pts, rgb, is_floor)
        S = self.static
        self._collect(polys, S["V"], S["F"], S["N"], S["C"], S["two"], S["floor"], c, fwd, right, up, focal, W, H, fog, fog_col)
        heads = {}
        for wv, F, col, N, cid in self._char_geo(t):
            self._collect(polys, wv, F, N, col, np.zeros(len(F), bool), np.zeros(len(F), bool), c, fwd, right, up,
                          focal, W, H, fog, fog_col)
            top = max(heads.get(cid, (0, None))[0], float(wv[:, 1].max()))
            heads[cid] = (top, cam_mod.char_pos(self.layout, cid, t))
        heads = [(cid, top, centre) for cid, (top, centre) in heads.items()]

        floor = [p for p in polys if p[3]]
        rest = [p for p in polys if not p[3]]
        floor.sort(key=lambda p: -p[0])
        rest.sort(key=lambda p: -p[0])
        line = (60, 60, 66, 150) if edges else None
        for d, pts, rgb, _ in floor:
            draw.polygon(pts, fill=tuple(int(x * 255) for x in rgb), outline=(90, 90, 96, 60) if edges else None)
        self._shadows(draw, c, fwd, right, up, focal, W, H, t)
        for d, pts, rgb, _ in rest:
            draw.polygon(pts, fill=tuple(int(x * 255) for x in rgb), outline=line)

        if labels and self.look == "white":
            f = _font(max(10, H // 30))
            for cid, top, centre in heads:
                v = np.array([centre[0], top + 0.12, centre[2]]) - c
                z = v @ fwd
                if z > 0.3:
                    sx = W / 2 + (v @ right) * focal / z
                    sy = H / 2 - (v @ up) * focal / z
                    name = self.chars[cid].name
                    tw = draw.textlength(name, font=f)
                    draw.rectangle([sx - tw / 2 - 3, sy - f.size - 4, sx + tw / 2 + 3, sy], fill=(20, 20, 24, 150))
                    draw.text((sx - tw / 2, sy - f.size - 3), name, font=f, fill=(255, 255, 255, 230))
        if hud:
            f = _font(max(10, H // 28))
            draw.rectangle([0, H - f.size - 10, W, H], fill=(0, 0, 0, 140))
            draw.text((8, H - f.size - 6), hud, font=f, fill=(255, 235, 140, 255))
        return img

    def _background(self, img):
        W, H = img.size
        cached = getattr(self, "_bg", None)
        if cached is not None and cached.size == (W, H):
            img.paste(cached)
            return
        if self.look == "white":
            top, bot = np.array([0.80, 0.81, 0.83]), np.array([0.93, 0.93, 0.94])
        else:
            top, bot = hex_rgb(self.L.sky_top), hex_rgb(self.L.sky_bottom)
        g = np.linspace(0, 1, H)[:, None]
        col = (top[None, :] * (1 - g) + bot[None, :] * g)
        arr = (np.repeat(col[:, None, :], W, axis=1) * 255).astype(np.uint8)
        self._bg = Image.fromarray(arr)
        img.paste(self._bg)

    def _collect(self, polys, V, F, N, C, two, floor, c, fwd, right, up, focal, W, H, fog, fog_col):
        rel = V - c
        x, y, z = rel @ right, rel @ up, rel @ fwd
        centroid = V[F].mean(axis=1)
        facing = ((c - centroid) * N).sum(axis=1)
        visible = (facing > 0) | two
        fz = z[F]
        any_front = (fz > NEAR).any(axis=1)
        all_front = (fz > NEAR).all(axis=1)
        depth = np.linalg.norm(centroid - c, axis=1)
        cols = C
        if fog and fog_col is not None:
            k = np.clip(1 - np.exp(-fog * depth * 0.08), 0, 0.85)[:, None]
            cols = C * (1 - k) + fog_col * k
        sx = W / 2 + x * focal / np.maximum(z, NEAR)
        sy = H / 2 - y * focal / np.maximum(z, NEAR)
        idx = np.nonzero(visible & any_front)[0]
        lim = 8 * max(W, H)
        for i in idx:
            f = F[i]
            if all_front[i]:
                pts = [(sx[j], sy[j]) for j in _uniq(f)]
            else:
                pts = _clip_near([(x[j], y[j], z[j]) for j in _uniq(f)], focal, W, H)
                if len(pts) < 3:
                    continue
            if max(abs(p[0]) for p in pts) > lim or max(abs(p[1]) for p in pts) > lim:
                continue
            polys.append((depth[i], pts, cols[i], bool(floor[i])))

    def _shadows(self, draw, c, fwd, right, up, focal, W, H, t):
        """Soft contact shadow under each character, cast away from the key light."""
        kd = self.key_dir
        push = np.array([kd[0], 0, kd[2]]) * 0.35
        alpha = 70 if self.look == "white" else int(110 * (1 - self.fill_k * 0.6))
        for cid in self.chars:
            p = cam_mod.char_pos(self.layout, cid, t) + push
            ring = []
            for k in range(12):
                a = 2 * math.pi * k / 12
                q = p + np.array([math.cos(a) * 0.42, 0.005, math.sin(a) * 0.32]) - c
                z = q @ fwd
                if z <= NEAR:
                    ring = []
                    break
                ring.append((W / 2 + (q @ right) * focal / z, H / 2 - (q @ up) * focal / z))
            if ring:
                draw.polygon(ring, fill=(0, 0, 0, alpha))


def _uniq(f):
    out = []
    for j in f:
        if not out or out[-1] != j:
            out.append(j)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def _clip_near(pts3, focal, W, H):
    out = []
    n = len(pts3)
    for i in range(n):
        a, b = pts3[i], pts3[(i + 1) % n]
        ain, bin_ = a[2] > NEAR, b[2] > NEAR
        if ain:
            out.append(a)
        if ain != bin_:
            k = (NEAR - a[2]) / (b[2] - a[2])
            out.append(tuple(a[j] + (b[j] - a[j]) * k for j in range(3)))
    return [(W / 2 + p[0] * focal / p[2], H / 2 - p[1] * focal / p[2]) for p in out]


# ------------------------------------------------------------------ shots
def ease(k: float) -> float:
    return k * k * (3 - 2 * k)


def shot_camera(shot: Shot, k: float, t_abs: float):
    e = ease(k)
    cs, ce = np.array(shot.cam_start), np.array(shot.cam_end)
    ls, le = np.array(shot.look_start), np.array(shot.look_end)
    cpos = cs + (ce - cs) * e
    look = ls + (le - ls) * e
    if shot.move == "handheld":
        cpos = cpos + np.array([math.sin(t_abs * 2.3) * 0.03 + math.sin(t_abs * 5.1) * 0.012,
                                math.sin(t_abs * 3.1) * 0.02, math.sin(t_abs * 1.7) * 0.02])
        look = look + np.array([math.sin(t_abs * 2.9) * 0.025, math.sin(t_abs * 4.3) * 0.015, 0])
    return cpos, look


def draw_subtitle(img: Image.Image, text: str, letterbox: int = 0) -> None:
    W, H = img.size
    d = ImageDraw.Draw(img)
    f = _font(max(14, H // 22))
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if d.textlength(test, font=f) > W * 0.8 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = test
    lines.append(cur)
    y = H - max(letterbox, int(H * 0.06)) - len(lines) * (f.size + 6) - 6
    for ln in lines:
        tw = d.textlength(ln, font=f)
        x = (W - tw) / 2
        d.text((x, y), ln, font=f, fill=(255, 255, 255), stroke_width=max(2, f.size // 12), stroke_fill=(0, 0, 0))
        y += f.size + 6


def iter_shot_frames(renderer: SceneRenderer, shot: Shot, scene_t0: float, fps: int, W: int, H: int,
                     hud: bool, subs: list | None = None, letterbox: bool = False):
    n = max(1, round(shot.duration_s * fps))
    fov = cam_mod.fov_from_lens(shot.lens_mm)
    for i in range(n):
        k = i / max(1, n - 1)
        t_scene = scene_t0 + i / fps
        cpos, look = shot_camera(shot, k, shot.start_s + i / fps)
        text = None
        if hud:
            tc = shot.start_s + i / fps
            text = (f"{shot.id}  {shot.type.upper()}  {shot.lens_mm:.0f}mm  {shot.move}   "
                    f"{int(tc // 60):02d}:{tc % 60:05.2f}")
        im = renderer.frame(cpos, look, fov, W, H, t=t_scene, hud=text)
        bar = 0
        if letterbox:
            bar = int((H - W / 2.39) / 2)
            ImageDraw.Draw(im).rectangle([0, 0, W, bar], fill=(0, 0, 0))
            ImageDraw.Draw(im).rectangle([0, H - bar, W, H], fill=(0, 0, 0))
        if subs:
            tl = i / fps
            for t0, t1, txt in subs:
                if t0 <= tl < t1:
                    draw_subtitle(im, txt, bar)
        yield im

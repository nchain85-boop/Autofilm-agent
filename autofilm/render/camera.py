"""Camera solver: turns a shot description (type, subject, lens, move) into
camera positions that respect the scene blocking and the 180-degree rule.

Creative choices come from the cinematographer (offline engine or a model);
the geometry always comes from here, so a model can never put the camera
inside a wall or across the line.
"""
from __future__ import annotations

import math

import numpy as np

from ..models import Design, SceneLayout, Shot

WALK_S = 4.0   # characters with an end mark walk during the first seconds of a scene


def fov_from_lens(mm: float, sensor_w: float = 36.0) -> float:
    """Horizontal field of view in radians for a full-frame lens."""
    return 2 * math.atan(sensor_w / (2 * mm))


def char_pos(layout: SceneLayout, cid: str, t: float) -> np.ndarray:
    m = next((m for m in layout.marks if m.character == cid), None)
    if m is None:
        return np.array([0.0, 0.0, 0.0])
    a = np.array(m.start, float)
    if m.end is None:
        return a
    k = min(1.0, max(0.0, t / WALK_S))
    k = k * k * (3 - 2 * k)
    return a + (np.array(m.end, float) - a) * k


def char_facing(layout: SceneLayout, cid: str, t: float) -> float:
    m = next((m for m in layout.marks if m.character == cid), None)
    if m is None:
        return 0.0
    if m.end is not None and t < WALK_S:
        d = np.array(m.end) - np.array(m.start)
        return math.degrees(math.atan2(d[0], d[2]))
    return m.facing


def heights(design: Design) -> dict[str, float]:
    return {c.id: c.height for c in design.characters}


def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-6 else v


def solve(shot: Shot, layout: SceneLayout, design: Design, scene_t: float = 99.0) -> Shot:
    """Fill cam/look start/end for a shot. scene_t is when in the scene it happens."""
    H = heights(design)
    subj = [s for s in shot.subject if any(m.character == s for m in layout.marks)]
    all_chars = [m.character for m in layout.marks]
    if not subj:
        subj = all_chars[:1]
    pos = {c: char_pos(layout, c, scene_t) for c in all_chars}

    # the line of action: the axis pair, else subject facing direction
    if layout.axis and all(a in pos for a in layout.axis):
        A, B = pos[layout.axis[0]], pos[layout.axis[1]]
    else:
        A = pos[subj[0]] if subj else np.zeros(3)
        yaw = math.radians(char_facing(layout, subj[0], scene_t)) if subj else 0.0
        B = A + np.array([math.sin(yaw), 0, math.cos(yaw)]) * 2
    d = _unit((B - A) * np.array([1, 0, 1]))
    n = np.array([-d[2], 0.0, d[0]])
    if n[2] < 0:                      # cameras live on the open (+z) side of the set
        n = -n
    n = n * shot.side
    mid = (A + B) / 2
    up = np.array([0, 1.0, 0])

    def head(c):
        return pos[c] + up * (H.get(c, 1.75) * 0.92)

    def chest(c):
        return pos[c] + up * (H.get(c, 1.75) * 0.72)

    s0 = subj[0]
    others = [c for c in all_chars if c != s0]
    partner = others[0] if others else None
    t = shot.type
    if t == "establishing":
        cam = mid + n * 9.0 + d * 2.5 + up * 3.2
        look = mid + up * 1.1
    elif t == "wide":
        cam = mid + n * 6.5 + d * 0.8 + up * 2.0
        look = mid + up * 1.2
    elif t == "two-shot":
        cam = mid + n * 3.8 + up * 1.55
        look = mid + up * 1.4
    elif t == "over-shoulder" and partner:
        p = pos[partner]
        away = _unit((p - pos[s0]) * np.array([1, 0, 1]))
        cam = p + away * 0.85 + n * 0.55 + up * (H.get(partner, 1.75) * 0.95)
        look = head(s0)
    elif t in ("close-up", "reaction"):
        tgt = partner if partner is not None else pos[s0] + n * 2
        toward = _unit(((pos[tgt] if isinstance(tgt, str) else tgt) - pos[s0]) * np.array([1, 0, 1]))
        cam = head(s0) + _unit(toward * 0.8 + n * 0.6) * 2.4
        look = head(s0)
    elif t == "medium":
        tgt = pos[partner] if partner else pos[s0] + n * 2
        toward = _unit((tgt - pos[s0]) * np.array([1, 0, 1]))
        cam = chest(s0) + _unit(toward * 0.6 + n * 0.8) * 2.6 + up * 0.15
        look = chest(s0) + up * 0.12
    elif t == "insert":
        cam = chest(s0) + _unit(n + d * 0.3) * 0.9 - up * 0.15
        look = chest(s0) - up * 0.25
    else:
        cam = mid + n * 4 + up * 1.6
        look = mid + up * 1.3

    cam_end, look_end = cam.copy(), look.copy()
    mv = shot.move
    if mv == "dolly-in":
        cam_end = cam + (look - cam) * 0.28
    elif mv == "dolly-out":
        cam_end = cam - (look - cam) * 0.35
    elif mv == "pan":
        look = look - d * 1.2
        look_end = look + d * 2.4
    elif mv == "orbit":
        ang = math.radians(18)
        off = cam - look
        rot = np.array([[math.cos(ang), 0, math.sin(ang)], [0, 1, 0], [-math.sin(ang), 0, math.cos(ang)]])
        cam_end = look + rot @ off
    elif mv == "crane-up":
        cam = cam - up * 1.8
        cam_end = cam + up * 3.0
    elif mv == "track":
        cam = cam - d * 1.0
        cam_end = cam + d * 2.0
        look_end = look + d * 1.0
    loc = next((l for l in design.locations if l.id == layout.location), None)
    for v in (cam, cam_end):
        v[1] = max(0.35, v[1])
        if loc is not None and loc.interior:     # keep the camera on the set
            W, D = loc.size
            v[0] = min(W / 2 - 0.3, max(-W / 2 + 0.3, v[0]))
            v[2] = min(D / 2 + 1.5, max(-D / 2 + 0.3, v[2]))
            v[1] = min(loc.wall_height - 0.2, v[1])
    shot.cam_start = tuple(round(float(x), 3) for x in cam)
    shot.cam_end = tuple(round(float(x), 3) for x in cam_end)
    shot.look_start = tuple(round(float(x), 3) for x in look)
    shot.look_end = tuple(round(float(x), 3) for x in look_end)
    return shot


def crosses_line(shot: Shot, layout: SceneLayout) -> bool:
    """True when the camera sits on the wrong side of the 180-degree line."""
    if not layout.axis:
        return False
    A = char_pos(layout, layout.axis[0], 99)
    B = char_pos(layout, layout.axis[1], 99)
    d = (B - A)
    n = np.array([-d[2], 0, d[0]])
    if n[2] < 0:
        n = -n
    c = np.array(shot.cam_start) - (A + B) / 2
    return float(np.dot(c, n)) < -0.05

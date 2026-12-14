"""Glue between production data and renderers, plus the per-shot video writer
that runs in worker processes."""
from __future__ import annotations

import subprocess
from pathlib import Path

from ..models import Design, LightingPlan, Script, Shot, ShotList
from .raster import SceneRenderer, iter_shot_frames


class Stage:
    def __init__(self, script: Script, design: Design, lighting: LightingPlan, shots: ShotList):
        self.script, self.design, self.lighting, self.shots = script, design, lighting, shots
        self.layouts = {l.scene: l for l in design.layouts}
        self.locs = {l.id: l for l in design.locations}
        self.lit = {l.scene: l for l in lighting.scenes}
        self._cache: dict = {}
        # when inside its scene each shot starts (for walking characters)
        self.scene_t0: dict[str, float] = {}
        acc: dict[str, float] = {}
        for s in shots.shots:
            self.scene_t0[s.id] = acc.get(s.scene, 0.0)
            acc[s.scene] = acc.get(s.scene, 0.0) + s.duration_s

    def renderer(self, scene: str, look: str) -> SceneRenderer:
        key = (scene, look)
        if key not in self._cache:
            lay = self.layouts[scene]
            self._cache[key] = SceneRenderer(self.locs[lay.location], lay, self.design.characters,
                                             self.lit[scene], look)
        return self._cache[key]

    def payload(self) -> dict:
        return {"script": self.script.model_dump(), "design": self.design.model_dump(),
                "lighting": self.lighting.model_dump(), "shots": self.shots.model_dump()}

    @classmethod
    def from_payload(cls, p: dict) -> "Stage":
        return cls(Script.model_validate(p["script"]), Design.model_validate(p["design"]),
                   LightingPlan.model_validate(p["lighting"]), ShotList.model_validate(p["shots"]))


def ffmpeg_writer(out: Path, W: int, H: int, fps: int, vf: str | None = None, crf: int = 20):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", str(out)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def render_shot_job(args: tuple) -> str:
    """Worker-process entry: render one shot to an mp4.
    args = (payload, shot_id, look, W, H, fps, out, vf, hud[, subs, letterbox])."""
    payload, shot_id, look, W, H, fps, out, vf, hud = args[:9]
    subs = args[9] if len(args) > 9 else None
    letterbox = args[10] if len(args) > 10 else False
    stage = Stage.from_payload(payload)
    shot: Shot = next(s for s in stage.shots.shots if s.id == shot_id)
    r = stage.renderer(shot.scene, look)
    proc = ffmpeg_writer(Path(out), W, H, fps, vf)
    for im in iter_shot_frames(r, shot, stage.scene_t0[shot.id], fps, W, H, hud=hud,
                               subs=subs, letterbox=letterbox):
        proc.stdin.write(im.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {shot_id}")
    return out

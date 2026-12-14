"""Previs (white model): renders every shot as grey-clay animation.

Uses Blender (Workbench engine) when it is installed, and the built-in
renderer otherwise. Both read the same stage JSON. Shots whose inputs did not
change since the last render are reused, so a revision only re-renders the
shots the critic asked to change.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from ..config import ROOT
from ..models import Design, LightingPlan, Script, ShotList
from ..render import video
from ..render.stage import Stage, render_shot_job
from .base import Agent, RunContext


def shot_hash(stage: Stage, shot, look: str, extra: str = "") -> str:
    lay = stage.layouts[shot.scene]
    blob = json.dumps([shot.model_dump(exclude={"id", "start_s"}), lay.model_dump(),
                       stage.locs[lay.location].model_dump(), stage.lit[shot.scene].model_dump(),
                       [c.model_dump() for c in stage.design.characters],
                       round(min(stage.scene_t0[shot.id], 5.0), 2), look, extra],
                      sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def render_all(ctx: RunContext, agent: str, stage: Stage, look: str, W: int, H: int, folder: str,
               vf_for=None, hud: bool = False, subs_for=None, letterbox: bool = False) -> list[Path]:
    """Render every shot (with caching) in parallel; returns clip paths in film order."""
    payload = stage.payload()
    jobs, clips = [], []
    for sh in stage.shots.shots:
        vf = vf_for(sh) if vf_for else None
        subs = subs_for(sh) if subs_for else None
        h = shot_hash(stage, sh, look, f"{W}x{H}{hud}{vf}{subs}{letterbox}")
        out = ctx.path(folder, f"shot_{h}.mp4")   # content-addressed: survives renumbering
        clips.append(out)
        if not out.exists():
            jobs.append((payload, sh.id, look, W, H, ctx.settings.fps, str(out), vf, hud, subs, letterbox))
    reused = len(clips) - len(jobs)
    if reused:
        ctx.log(agent, f"reusing {reused} unchanged shot(s), rendering {len(jobs)}")
    video.parallel(jobs, render_shot_job, ctx.settings.workers,
                   lambda n, t: ctx.progress(agent, n / max(1, t), f"{n}/{t} shots"))
    return clips


class Previs(Agent):
    role = "previs"
    title = "Previs (Blender white model)"
    produces = "previs"

    def run(self, ctx: RunContext, script: Script, design: Design, lighting: LightingPlan,
            shots: ShotList) -> dict:
        stage = Stage(script, design, lighting, shots)
        ctx.save("stage", stage.payload())         # also feeds the 3D viewer in the web UI
        W, H = ctx.settings.width, ctx.settings.height
        engine = "builtin"
        clips: list[Path] = []
        if self.provider(ctx) == "blender" and ctx.settings.blender:
            try:
                clips = self._blender(ctx, stage, W, H)
                engine = "blender"
            except Exception as e:
                ctx.log(self.role, f"Blender render failed ({e}); using the built-in renderer", "warn")
                clips = []
        if not clips:
            clips = render_all(ctx, self.role, stage, "white", W, H, "previs/shots", hud=True)
        out = ctx.path("previs", "previs.mp4")
        video.concat(clips, out)
        return {"engine": engine, "video": ctx.rel(out),
                "shots": {sh.id: ctx.rel(c) for sh, c in zip(shots.shots, clips)}}

    def _blender(self, ctx: RunContext, stage: Stage, W: int, H: int) -> list[Path]:
        outdir = ctx.path("previs", "blender", "x").parent
        script = ROOT / "autofilm" / "render" / "blender_previs.py"
        cmd = [ctx.settings.blender, "-b", "--factory-startup", "-P", str(script), "--",
               "--payload", str(ctx.path("data", "stage.json")), "--out", str(outdir),
               "--fps", str(ctx.settings.fps), "--res", f"{W}x{H}"]
        ctx.log(self.role, "rendering with Blender (Workbench)")
        total = len(stage.shots.shots)
        done = 0
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in proc.stdout:
            if line.startswith("AUTOFILM_SHOT_DONE"):
                done += 1
                ctx.progress(self.role, done / total * 0.9, line.split()[1])
        if proc.wait() != 0:
            raise RuntimeError("blender exited with an error")
        clips = []
        for sh in stage.shots.shots:
            mp4 = outdir / f"{sh.id}.mp4"
            video.encode_frames(str(outdir / sh.id / "f_%04d.png"), ctx.settings.fps, mp4)
            shutil.rmtree(outdir / sh.id, ignore_errors=True)
            clips.append(mp4)
        return clips

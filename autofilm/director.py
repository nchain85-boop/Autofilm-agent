"""The Director: orchestrates the whole crew from brief to reviewed film.

    brief
      -> Screenwriter            script            (gate: structure, runtime)
      -> Designer                cast, sets, blocking
      -> Voice actor             dialogue audio    (real line lengths feed the shot timing)
      -> Cinematographer         shot list         (gate: coverage, 180-degree rule)
      -> Lighting designer       lighting + grade
      -> Storyboard artist       prompts + boards
      -> Previs                  white-model video (Blender or built-in)
      -> Finisher                final film
      -> Critic                  score + notes
      -> (score below threshold and fixable notes) back to Cinematographer,
         re-render only the changed shots, re-score.

Every step emits events (for the web UI) and writes its output to the run
folder, so a run can be inspected afterwards step by step.
"""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable

from .agents.base import RunContext
from .agents.cinematographer import Cinematographer
from .agents.critic import Critic
from .agents.designer import Designer
from .agents.finisher import Finisher
from .agents.lighting import LightingDesigner
from .agents.previs import Previs
from .agents.screenwriter import Screenwriter, check_script
from .agents.storyboard import StoryboardArtist
from .agents.voice import VoiceActor
from .config import RUNS_DIR, Settings, load_settings
from .models import Brief, Script, ShotList
from .render import camera

STAGES = [
    ("screenwriter", "Screenwriter", "Writes the screenplay"),
    ("designer", "Casting & Design", "Characters, sets and blocking"),
    ("voice", "Voice Actor", "Records every line"),
    ("cinematographer", "Cinematographer", "Shot list, lenses and moves"),
    ("lighting", "Lighting Designer", "Light, colour and grade"),
    ("storyboard", "Storyboard Artist", "Prompts and boards"),
    ("previs", "Previs", "Blender white-model video"),
    ("finisher", "Editor & Finisher", "Final film with sound"),
    ("critic", "AI Critic", "Scores the film and gives notes"),
    ("revision", "Director's Revision", "Routes notes back and re-cuts"),
]


class Run:
    def __init__(self, brief: Brief, settings: Settings | None = None, run_id: str | None = None,
                 on_event: Callable[[dict], None] | None = None):
        self.id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.dir = RUNS_DIR / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.settings = settings or load_settings()
        self.events: list[dict] = []
        self.listeners: list[Callable[[dict], None]] = [on_event] if on_event else []
        self.state = {"id": self.id, "status": "queued", "brief": brief.model_dump(),
                      "settings": self.settings.describe(), "stages": {k: {"status": "pending"} for k, _, _ in STAGES},
                      "outputs": {}, "started": time.time(), "finished": None, "reviews": []}
        self.ctx = RunContext(self.id, brief, self.settings, self.dir, emit=self.emit)
        self.lock = threading.Lock()
        self._write_state()

    # ------------------------------------------------------------------ events
    def emit(self, ev: dict) -> None:
        ev.setdefault("t", time.time())
        with self.lock:
            ev["seq"] = len(self.events)
            self.events.append(ev)
            with (self.dir / "events.jsonl").open("a") as fh:
                fh.write(json.dumps(ev, default=str) + "\n")
            if ev["type"] == "progress" and ev["agent"] in self.state["stages"]:
                self.state["stages"][ev["agent"]]["progress"] = ev["frac"]
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:
                pass

    def _write_state(self) -> None:
        (self.dir / "state.json").write_text(json.dumps(self.state, indent=1, default=str))

    def _stage(self, key: str, status: str, **info) -> None:
        st = self.state["stages"][key]
        st["status"] = status
        st.update(info)
        if status == "running":
            st["t0"] = time.time()
        if status in ("done", "skipped", "failed") and "t0" in st:
            st["elapsed_s"] = round(time.time() - st["t0"], 2)
        self._write_state()
        self.emit({"type": "stage", "stage": key, "status": status, **info})

    def _output(self, key: str, value) -> None:
        self.state["outputs"][key] = value
        self._write_state()

    # ------------------------------------------------------------------ pipeline
    def execute(self) -> dict:
        ctx = self.ctx
        self.state["status"] = "running"
        self.emit({"type": "run", "status": "running", "settings": self.settings.describe()})
        try:
            # 1. script
            self._stage("screenwriter", "running", provider=self.settings.roles["screenwriter"])
            sw = Screenwriter()
            script: Script = sw.run(ctx)
            issues = check_script(script, ctx.brief)
            if issues and sw.provider(ctx) != "offline":
                ctx.log("director", "script gate failed: " + "; ".join(issues) + ". Asking for a rewrite.", "warn")
                script = sw.run(ctx, notes=issues)
                issues = check_script(script, ctx.brief)
            if issues:
                ctx.log("director", "script gate: " + "; ".join(issues), "warn")
            ctx.save("script", script)
            self._output("script", "data/script.json")
            self._stage("screenwriter", "done", summary=f"\"{script.title}\" · {len(script.scenes)} scenes · "
                        f"{sum(len(s.lines) for s in script.scenes)} lines", gate=issues or "passed")

            # 2. design
            self._stage("designer", "running", provider=self.settings.roles["designer"])
            design = Designer().run(ctx, script=script)
            ctx.save("design", design)
            self._output("design", "data/design.json")
            self._stage("designer", "done", summary=f"{len(design.characters)} characters · "
                        f"{len(design.locations)} sets · {sum(len(l.props) for l in design.locations)} props")

            # 3. voices (before shots, so timing uses real line lengths)
            self._stage("voice", "running", provider=self.settings.roles["voice"] if self.settings.tts_engine
                        or self.settings.roles["voice"] != "offline" else "none")
            voices = VoiceActor().run(ctx, script=script, design=design)
            ctx.save("voices", [v.model_dump() for v in voices])
            self._output("voices", "data/voices.json")
            self._stage("voice", "done" if voices else "skipped",
                        summary=f"{len(voices)} clips · {sum(v.duration_s for v in voices):.0f}s of dialogue")

            # 4. shots
            self._stage("cinematographer", "running", provider=self.settings.roles["cinematographer"])
            cine = Cinematographer()
            shots: ShotList = cine.run(ctx, script=script, design=design)
            gate = self._shot_gate(script, design, shots)
            if gate:
                shots = cine.revise(ctx, script, design, shots, gate)
            ctx.save("shots", shots)
            self._output("shots", "data/shots.json")
            self._stage("cinematographer", "done", summary=f"{len(shots.shots)} shots · "
                        f"{sum(s.duration_s for s in shots.shots):.0f}s", gate=gate or "passed")

            # 5. lighting
            self._stage("lighting", "running", provider=self.settings.roles["lighting"])
            lighting = LightingDesigner().run(ctx, script=script, design=design)
            ctx.save("lighting", lighting)
            self._output("lighting", "data/lighting.json")
            self._stage("lighting", "done", summary=f"{len(lighting.scenes)} lighting setups")

            # 6. storyboards
            self._stage("storyboard", "running", provider=self.settings.roles["storyboard"])
            boards = StoryboardArtist().run(ctx, script=script, design=design, lighting=lighting, shots=shots)
            ctx.save("storyboards", [b.model_dump() for b in boards])
            self._output("storyboards", "data/storyboards.json")
            self._output("prompts", "data/prompts.json")
            self._stage("storyboard", "done", summary=f"{len(boards)} frames · {len(boards) * 2} prompts")

            # 7-9. previs, final, review
            film, review = self._shoot(script, design, lighting, shots, voices, version=1)

            # 10. revision loop
            rev = 0
            while rev < self.settings.max_revisions:
                fixes = list(dict.fromkeys(n.fix for n in review.notes if n.fix))
                majors = [n for n in review.notes if n.fix and n.severity == "major"]
                # re-cut when the score is under the bar, or when there is enough to fix that
                # it is worth it (only the changed shots are re-rendered, so it is cheap)
                worth = review.overall < self.settings.review_threshold or majors or len(fixes) >= 3
                if not fixes or not worth:
                    break
                rev += 1
                # route each note to the agent responsible for it
                cut = [f for f in fixes if f.split(":")[0] in ("split", "vary", "trim")]
                light = [f for f in fixes if f.startswith("brighten:")]
                # stay inside the time budget: estimate what the re-cut will cost
                est = self._recut_estimate(shots, cut, light)
                spent = time.time() - self.state["started"]
                if spent + est > self.settings.budget_s:
                    ctx.log("director", f"re-cut would take about {est:.0f}s and overrun the "
                            f"{self.settings.budget_s / 60:.0f}-minute budget ({spent:.0f}s used); keeping v{review.version}", "warn")
                    self._stage("revision", "skipped", summary=f"skipped: about {est:.0f}s more would overrun the "
                                f"{self.settings.budget_s / 60:.0f}-min budget. {len(fixes)} notes kept.")
                    rev = -1
                    break
                who = ([f"{len(cut)} to the cinematographer"] if cut else []) + \
                      ([f"{len(light)} to the lighting designer"] if light else [])
                self._stage("revision", "running", summary="routing " + " and ".join(who))
                ctx.log("director", f"score {review.overall} with {len(fixes)} fixable notes: routing " + ", ".join(who))
                if cut:
                    shots = cine.revise(ctx, script, design, shots, cut)
                    ctx.save("shots", shots)
                if light:
                    lighting = LightingDesigner().revise(ctx, lighting, light)
                    ctx.save("lighting", lighting)
                film, review2 = self._shoot(script, design, lighting, shots, voices, version=1 + rev)
                self._stage("revision", "done", summary=f"v{rev} {review.overall} -> v{rev + 1} {review2.overall}",
                            before=review.overall, after=review2.overall)
                review = review2
            if rev == 0:
                self._stage("revision", "skipped", summary="no fixable notes" if review.overall >= self.settings.review_threshold
                            else "nothing the crew can fix automatically")

            self.state["status"] = "done"
            self.state["finished"] = time.time()
            self.state["elapsed_s"] = round(self.state["finished"] - self.state["started"], 1)
            self._write_state()
            self.emit({"type": "run", "status": "done", "film": film["video"], "score": review.overall,
                       "elapsed_s": self.state["elapsed_s"]})
        except Exception as e:
            traceback.print_exc()
            self.state["status"] = "failed"
            self.state["error"] = str(e)
            for k, v in self.state["stages"].items():
                if v["status"] == "running":
                    v["status"] = "failed"
            self._write_state()
            self.emit({"type": "run", "status": "failed", "error": str(e)})
        return self.state

    def _recut_estimate(self, shots: ShotList, cut: list[str], light: list[str]) -> float:
        """Seconds a re-cut should take, from how long this run's renders took so far."""
        st = self.state["stages"]
        render = st["previs"].get("elapsed_s", 0) + st["finisher"].get("elapsed_s", 0)
        lit_scenes = {f.split(":")[1] for f in light}
        touched = len(cut) * 1.6 + sum(1 for s in shots.shots if s.scene in lit_scenes)
        frac = min(1.0, touched / max(1, len(shots.shots)))
        # titles, mixing and muxing do not shrink with the number of shots
        fixed = 0.12 * st["finisher"].get("elapsed_s", 0)
        return frac * render + fixed + st["critic"].get("elapsed_s", 0)

    def _shot_gate(self, script, design, shots: ShotList) -> list[str]:
        """Cheap checks before the expensive render."""
        fixes = []
        lay = {l.scene: l for l in design.layouts}
        for s in shots.shots:
            if camera.crosses_line(s, lay[s.scene]):
                fixes.append(f"vary:{s.id}")
        covered = {l for s in shots.shots for l in s.lines}
        missing = [l.id for sc in script.scenes for l in sc.lines if l.id not in covered]
        if missing:
            self.ctx.log("director", f"shot gate: {len(missing)} lines have no shot ({', '.join(missing[:5])})", "warn")
        if fixes:
            self.ctx.log("director", f"shot gate: {len(fixes)} shots cross the line; correcting", "warn")
        return fixes

    def _shoot(self, script, design, lighting, shots, voices, version: int):
        ctx = self.ctx
        tag = f" (v{version})" if version > 1 else ""
        self._stage("previs", "running", provider=self.settings.roles["previs"], version=version)
        previs = Previs().run(ctx, script=script, design=design, lighting=lighting, shots=shots)
        self._output("previs" if version == 1 else f"previs_v{version}", previs)
        self._output("stage", "data/stage.json")
        self._stage("previs", "done", summary=f"{previs['engine']} · {len(previs['shots'])} shots{tag}",
                    video=previs["video"])

        self._stage("finisher", "running", provider=self.settings.roles["finisher"], version=version)
        film = Finisher().run(ctx, script=script, design=design, lighting=lighting, shots=shots,
                              voices=voices, version=version)
        self._output("film" if version == 1 else f"film_v{version}", film)
        self._output("film_latest", film)
        self._stage("finisher", "done", summary=f"{film['duration_s']:.0f}s film{tag}", video=film["video"])

        self._stage("critic", "running", provider=self.settings.roles["critic"], version=version)
        review = Critic().run(ctx, script=script, design=design, lighting=lighting, shots=shots,
                              film=film, version=version)
        ctx.save(f"review_v{version}", review)
        self.state["reviews"].append(review.model_dump())
        self._output("review_latest", f"data/review_v{version}.json")
        self._stage("critic", "done", summary=f"{review.overall}/100{tag}", score=review.overall)
        self.emit({"type": "review", "review": review.model_dump()})
        return film, review


def run_sync(brief: Brief, **settings_overrides) -> dict:
    r = Run(brief, load_settings(**settings_overrides))
    return r.execute()


def list_runs() -> list[dict]:
    out = []
    if not RUNS_DIR.exists():
        return out
    for d in sorted(RUNS_DIR.iterdir(), reverse=True):
        f = d / "state.json"
        if f.exists():
            try:
                s = json.loads(f.read_text())
                out.append({"id": s["id"], "status": s["status"], "idea": s["brief"]["idea"][:90],
                            "score": (s["reviews"][-1]["overall"] if s.get("reviews") else None),
                            "started": s["started"], "elapsed_s": s.get("elapsed_s")})
            except Exception:
                continue
    return out


def load_state(run_id: str) -> dict | None:
    f = RUNS_DIR / run_id / "state.json"
    return json.loads(f.read_text()) if f.exists() and Path(run_id).name == run_id else None

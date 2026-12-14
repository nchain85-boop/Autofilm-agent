"""Fast offline tests: contracts, gates, camera rules, renderer, review loop pieces."""
from pathlib import Path

import numpy as np
import pytest

from autofilm.agents.base import RunContext
from autofilm.agents.cinematographer import Cinematographer, apply_notes
from autofilm.agents.designer import Designer
from autofilm.agents.lighting import LightingDesigner, kelvin_to_hex
from autofilm.agents.screenwriter import Screenwriter, analyse, check_script, scene_count
from autofilm.config import load_settings
from autofilm.models import Brief
from autofilm.render import camera
from autofilm.render.raster import SceneRenderer, shot_camera


@pytest.fixture()
def crew(tmp_path: Path):
    brief = Brief(idea="A lighthouse keeper finds a message in a bottle from her future self",
                  genre="sci-fi", duration_s=150)
    ctx = RunContext("t", brief, load_settings(), tmp_path)
    script = Screenwriter().run(ctx)
    design = Designer().run(ctx, script=script)
    shots = Cinematographer().run(ctx, script=script, design=design)
    lighting = LightingDesigner().run(ctx, script=script, design=design)
    return ctx, script, design, shots, lighting


def test_brief_analysis_reads_the_idea():
    a = analyse(Brief(idea="A lighthouse keeper finds a message in a bottle from her future self"))
    assert a["places"] == ["lighthouse"]
    assert a["job"] == "keeper"
    assert a["obj"] == "message"
    assert a["gender"] == "f"


def test_scene_count_scales_with_length():
    assert scene_count(60) == 3
    assert scene_count(600) > scene_count(120)


def test_script_passes_the_gate(crew):
    ctx, script, *_ = crew
    assert check_script(script, ctx.brief) == []
    assert script.scenes[0].location == "lighthouse"
    ids = [l.id for s in script.scenes for l in s.lines]
    assert len(ids) == len(set(ids))


def test_design_covers_every_scene_and_character(crew):
    _, script, design, *_ = crew
    assert {l.scene for l in design.layouts} == {s.id for s in script.scenes}
    cast = {c.id for c in design.characters}
    for s in script.scenes:
        assert set(s.characters) <= cast


def test_every_line_is_covered_and_cameras_respect_the_line(crew):
    _, script, design, shots, _ = crew
    covered = [l for s in shots.shots for l in s.lines]
    assert sorted(covered) == sorted(l.id for s in script.scenes for l in s.lines)
    lay = {l.scene: l for l in design.layouts}
    assert not any(camera.crosses_line(s, lay[s.scene]) for s in shots.shots)
    total = sum(s.duration_s for s in shots.shots)
    assert abs(total - 150) < 150 * 0.2


def test_critic_fixes_rewrite_the_cut(crew):
    ctx, script, design, shots, _ = crew
    two = next(s for s in shots.shots if len(s.lines) >= 2)
    out = apply_notes(ctx, [s.model_copy(deep=True) for s in shots.shots], [f"split:{two.id}"])
    assert len(out) == len(shots.shots) + len(two.lines) - 1
    revised = Cinematographer().revise(ctx, script, design, shots, [f"split:{two.id}"])
    assert [s.id for s in revised.shots] == [f"S{i + 1:03d}" for i in range(len(revised.shots))]


def test_renderer_draws_both_looks(crew):
    _, script, design, shots, lighting = crew
    sh = shots.shots[0]
    lay = next(l for l in design.layouts if l.scene == sh.scene)
    loc = next(l for l in design.locations if l.id == lay.location)
    lit = next(l for l in lighting.scenes if l.scene == sh.scene)
    for look in ("white", "final"):
        r = SceneRenderer(loc, lay, design.characters, lit, look)
        c, l = shot_camera(sh, 0.5, 0)
        im = np.asarray(r.frame(c, l, camera.fov_from_lens(sh.lens_mm), 320, 180, t=1.0))
        assert im.shape == (180, 320, 3)
        assert im.std() > 10          # not a blank frame


def test_kelvin_colours():
    assert kelvin_to_hex(6600).startswith("#ff")
    warm, cool = kelvin_to_hex(3000), kelvin_to_hex(9000)
    assert int(warm[5:7], 16) < int(cool[5:7], 16)

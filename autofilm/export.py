"""Export finished runs as a static site (for GitHub Pages or any static host).

    python -m autofilm export site/            # every finished run
    python -m autofilm export site/ --run ID   # just one

The site is the normal web UI in read-only mode: films, white model, 3D
viewer, boards, script, review. Generation needs the server.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .config import ROOT, RUNS_DIR, load_settings
from .director import STAGES, list_runs, load_state
from .config import KEY_ENV, MODELS, ROLES

KEEP = ("data", "boards", "previs/previs.mp4", "final")


def export(out: Path, run_ids: list[str] | None = None) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    web = ROOT / "web"
    shutil.copytree(web, out / "web", dirs_exist_ok=True)
    html = (web / "index.html").read_text()
    html = html.replace('href="/web/', 'href="web/').replace('src="/web/', 'src="web/')
    html = html.replace('"/web/vendor/', '"./web/vendor/')
    html = html.replace("<body>", "<body>\n<script>window.AUTOFILM_STATIC = true;</script>", 1)
    (out / "index.html").write_text(html)
    (out / ".nojekyll").write_text("")

    runs = [r for r in list_runs() if r["status"] == "done" and (not run_ids or r["id"] in run_ids)]
    api = out / "api" / "runs"
    api.mkdir(parents=True, exist_ok=True)
    s = load_settings()
    cfg = {"settings": s.describe(), "stages": [{"key": k, "title": t, "desc": d} for k, t, d in STAGES],
           "roles": {r: {"kind": m["kind"], "provider": s.roles[r], "prefer": m["prefer"]} for r, m in ROLES.items()},
           "keys": {v: False for v in KEY_ENV}, "models": MODELS, "budget_s": s.budget_s}
    (out / "api" / "config.json").write_text(json.dumps(cfg))
    (out / "api" / "runs.json").write_text(json.dumps(runs))
    for r in runs:
        st = load_state(r["id"])
        (api / f"{r['id']}.json").write_text(json.dumps(st, default=float))
        src, dst = RUNS_DIR / r["id"], out / "runs" / r["id"]
        for k in KEEP:
            p = src / k
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "ref" not in f.parts and "shots" not in f.parts:
                        (dst / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dst / f.relative_to(src))
            elif p.is_file():
                (dst / k).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst / k)
    return out

"""Command line: `python -m autofilm run "idea..."` or `python -m autofilm serve`."""
from __future__ import annotations

import argparse
import json
import time

from .models import Brief


def main() -> None:
    ap = argparse.ArgumentParser(prog="autofilm", description="Fully automated generative film agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="generate a film end to end")
    r.add_argument("idea")
    r.add_argument("--genre", default="drama")
    r.add_argument("--tone", default="hopeful")
    r.add_argument("--duration", type=int, default=120, help="target film length in seconds")
    r.add_argument("--aspect", default="16:9", choices=["16:9", "2.39:1"])
    r.add_argument("--title")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--workers", type=int)
    s = sub.add_parser("serve", help="start the web app")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    e = sub.add_parser("export", help="export finished runs as a static site")
    e.add_argument("out")
    e.add_argument("--run", action="append")
    a = ap.parse_args()

    if a.cmd == "export":
        from pathlib import Path

        from .export import export
        print(export(Path(a.out), a.run))
        return

    if a.cmd == "run":
        from .config import load_settings
        from .director import Run
        brief = Brief(idea=a.idea, genre=a.genre, tone=a.tone, duration_s=a.duration, aspect=a.aspect,
                      title=a.title, seed=a.seed)
        t0 = time.time()

        def show(ev):
            if ev["type"] == "stage" and ev["status"] in ("running", "done", "skipped", "failed"):
                print(f"[{time.time() - t0:6.1f}s] {ev['stage']:<16} {ev['status']:<8} {ev.get('summary', '')}")
            elif ev["type"] == "log" and ev.get("level") == "warn":
                print(f"          ! {ev['agent']}: {ev['msg']}")
        run = Run(brief, load_settings(workers=a.workers), on_event=show)
        print(f"run {run.id} -> {run.dir}")
        state = run.execute()
        print(json.dumps({"status": state["status"], "film": state["outputs"].get("film_latest", {}).get("video"),
                          "score": state["reviews"][-1]["overall"] if state["reviews"] else None,
                          "elapsed_s": state.get("elapsed_s")}, indent=1))
    else:
        import uvicorn
        uvicorn.run("autofilm.server:app", host=a.host, port=a.port)


if __name__ == "__main__":
    main()

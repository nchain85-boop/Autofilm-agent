"""Web app: start runs, stream live progress, browse every agent's output."""
from __future__ import annotations

import asyncio
import json
import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import KEY_ENV, MODELS, ROLES, ROOT, RUNS_DIR, has_key, load_settings
from .director import STAGES, Run, list_runs, load_state
from .models import Brief

app = FastAPI(title="AutoFilm Agent")
WEB = ROOT / "web"
ACTIVE: dict[str, Run] = {}
SLOT = threading.Semaphore(1)          # one film renders at a time; others queue


@app.get("/", response_class=HTMLResponse)
def index():
    return (WEB / "index.html").read_text()


app.mount("/web", StaticFiles(directory=WEB), name="web")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config")
def config():
    s = load_settings()
    return {"settings": s.describe(), "stages": [{"key": k, "title": t, "desc": d} for k, t, d in STAGES],
            "roles": {r: {"kind": m["kind"], "provider": s.roles[r], "prefer": m["prefer"]} for r, m in ROLES.items()},
            "keys": {v: has_key(v) for v in KEY_ENV}, "models": MODELS, "budget_s": s.budget_s}


def _worker(run: Run):
    with SLOT:
        run.execute()


@app.post("/api/runs")
def start(brief: Brief):
    run = Run(brief, load_settings())
    ACTIVE[run.id] = run
    threading.Thread(target=_worker, args=(run,), daemon=True).start()
    return {"id": run.id}


@app.get("/api/runs")
def runs():
    return list_runs()


@app.get("/api/runs/{run_id}")
def state(run_id: str):
    if run_id in ACTIVE:
        return JSONResponse(json.loads(json.dumps(ACTIVE[run_id].state, default=float)))
    s = load_state(run_id)
    if not s:
        raise HTTPException(404, "no such run")
    return s


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, after: int = -1):
    """Server-sent events: replays past events, then streams new ones."""
    async def gen():
        sent = after
        while True:
            run = ACTIVE.get(run_id)
            if run is not None:
                evs = run.events[sent + 1:]
            else:
                f = RUNS_DIR / run_id / "events.jsonl"
                evs = [json.loads(l) for l in f.read_text().splitlines()[sent + 1:]] if f.exists() else []
            for ev in evs:
                sent = ev.get("seq", sent + 1)
                yield f"data: {json.dumps(ev, default=str)}\n\n"
            st = run.state["status"] if run else (load_state(run_id) or {}).get("status")
            if st in ("done", "failed") and not evs:
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.4)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/runs/{run_id}/{path:path}")
def files(run_id: str, path: str):
    base = (RUNS_DIR / run_id).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target)


def main():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()


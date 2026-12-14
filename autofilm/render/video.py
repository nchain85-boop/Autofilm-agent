"""ffmpeg helpers: concatenation, shot rendering pools, muxing."""
from __future__ import annotations

import json
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable


def run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {p.stderr[-800:]}")


def concat(clips: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{c.resolve().as_posix()}'\n" for c in clips))
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", "-movflags", "+faststart", str(out)])
    lst.unlink(missing_ok=True)


def encode_frames(pattern: str, fps: int, out: Path, vf: str | None = None) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", pattern]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)]
    run(cmd)


def parallel(jobs: list[tuple], fn: Callable, workers: int, on_done: Callable[[int, int], None]) -> list:
    results = [None] * len(jobs)
    if workers <= 1:
        for i, j in enumerate(jobs):
            results[i] = fn(j)
            on_done(i + 1, len(jobs))
        return results
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(fn, j): i for i, j in enumerate(jobs)}
        for n, f in enumerate(as_completed(futs)):
            results[futs[f]] = f.result()
            on_done(n + 1, len(jobs))
    return results


def probe_duration(path: Path) -> float:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
                        str(path)], capture_output=True, text=True)
    try:
        return float(json.loads(p.stdout)["format"]["duration"])
    except Exception:
        return 0.0

"""Shared agent plumbing: run context, events and the offline fallback rule."""
from __future__ import annotations

import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel

from ..config import Settings
from ..models import Brief


@dataclass
class RunContext:
    run_id: str
    brief: Brief
    settings: Settings
    dir: Path
    emit: Callable[[dict], None] = lambda e: None
    data: dict[str, Any] = field(default_factory=dict)   # agent outputs by key
    cancelled: bool = False

    def path(self, *parts: str) -> Path:
        p = self.dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def rel(self, p: Path) -> str:
        return str(p.relative_to(self.dir)).replace("\\", "/")

    def save(self, key: str, obj: BaseModel | dict | list) -> None:
        self.data[key] = obj
        payload = obj.model_dump(mode="json") if isinstance(obj, BaseModel) else obj
        self.path("data", f"{key}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))

    def log(self, agent: str, msg: str, level: str = "info") -> None:
        self.emit({"type": "log", "agent": agent, "level": level, "msg": msg, "t": time.time()})

    def progress(self, agent: str, frac: float, msg: str = "") -> None:
        self.emit({"type": "progress", "agent": agent, "frac": round(frac, 3), "msg": msg})


class Agent:
    """One crew member. `role` maps to a provider in settings.roles."""
    role: str = ""
    title: str = ""
    produces: str = ""

    def provider(self, ctx: RunContext) -> str:
        return ctx.settings.roles.get(self.role, "offline")

    def run(self, ctx: RunContext, **kw) -> Any:
        vendor = self.provider(ctx)
        if vendor not in ("offline", "blender"):
            try:
                ctx.log(self.role, f"asking {vendor}")
                return self.run_model(ctx, vendor, **kw)
            except Exception as e:   # never let one provider kill the whole film
                ctx.log(self.role, f"{vendor} failed ({e}); falling back to offline engine", "warn")
                traceback.print_exc()
        return self.run_offline(ctx, **kw)

    def run_model(self, ctx: RunContext, vendor: str, **kw) -> Any:
        raise NotImplementedError

    def run_offline(self, ctx: RunContext, **kw) -> Any:
        raise NotImplementedError


def dump(obj: BaseModel | list | dict) -> str:
    if isinstance(obj, BaseModel):
        return obj.model_dump_json(indent=1)
    return json.dumps(obj, indent=1, ensure_ascii=False, default=lambda o: o.model_dump())

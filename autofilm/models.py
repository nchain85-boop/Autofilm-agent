"""Data contracts passed between agents.

Every agent reads and writes these pydantic models. Because the contracts are
strict, any provider (offline engine, GPT, Claude, Gemini...) can fill a role
as long as it returns JSON that validates against the model for that role.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Vec3 = tuple[float, float, float]


# ---------------------------------------------------------------- brief
class Brief(BaseModel):
    idea: str = Field(..., min_length=3, max_length=2000)
    title: Optional[str] = None
    genre: str = "drama"
    tone: str = "hopeful"
    duration_s: int = Field(120, ge=20, le=900)
    aspect: Literal["16:9", "2.39:1"] = "16:9"
    language: str = "en"
    seed: int = 7


# ---------------------------------------------------------------- script
class DialogueLine(BaseModel):
    id: str                      # e.g. "SC02-L03"
    character: str               # character id or "NARRATOR"
    text: str
    emotion: str = "neutral"


class Beat(BaseModel):
    name: str                    # setup / inciting / rising / climax / resolution
    summary: str


class Scene(BaseModel):
    id: str                      # "SC01"
    heading: str                 # "INT. LIGHTHOUSE - NIGHT"
    location: str                # location id
    time_of_day: Literal["dawn", "day", "dusk", "night"] = "day"
    beat: str
    summary: str
    action: list[str]
    characters: list[str]
    lines: list[DialogueLine]
    mood: str = "neutral"
    target_s: float = 30.0


class Script(BaseModel):
    title: str
    logline: str
    genre: str
    tone: str
    beats: list[Beat]
    scenes: list[Scene]


# ---------------------------------------------------------------- design
class Character(BaseModel):
    id: str
    name: str
    role: str                    # protagonist / ally / antagonist / support
    age: int
    description: str
    wardrobe: str
    color: str                   # hex, used by blockers and final look
    height: float = 1.75
    voice: str = "en"            # espeak / TTS voice id
    pitch: int = 50


class Prop(BaseModel):
    id: str
    kind: str                    # table, chair, lamp, crate, window, door, pillar, bench...
    pos: Vec3
    size: Vec3
    rot: float = 0.0             # yaw in degrees
    color: str = "#9a9a9a"


class Location(BaseModel):
    id: str
    name: str
    description: str
    interior: bool = True
    size: tuple[float, float] = (12.0, 9.0)   # width (x) , depth (z) in metres
    wall_height: float = 3.2
    floor_color: str = "#7a7068"
    wall_color: str = "#b9b2a8"
    props: list[Prop] = []


class Mark(BaseModel):
    character: str
    start: Vec3
    end: Optional[Vec3] = None   # if set, the character walks start -> end during the scene
    facing: float = 0.0          # yaw degrees


class SceneLayout(BaseModel):
    scene: str
    location: str
    marks: list[Mark]
    axis: tuple[str, str] | None = None   # 180 degree line between two characters


class Design(BaseModel):
    characters: list[Character]
    locations: list[Location]
    layouts: list[SceneLayout]


# ---------------------------------------------------------------- camera
ShotType = Literal["establishing", "wide", "two-shot", "medium", "over-shoulder",
                   "close-up", "insert", "reaction"]
Move = Literal["static", "dolly-in", "dolly-out", "pan", "orbit", "crane-up", "handheld", "track"]


class Shot(BaseModel):
    id: str                      # "S001"
    scene: str
    type: ShotType
    subject: list[str]           # character ids (or prop id for inserts)
    lens_mm: float
    move: Move
    duration_s: float
    lines: list[str] = []        # dialogue line ids covered by this shot
    description: str = ""
    cam_start: Vec3 = (0, 1.6, 5)
    cam_end: Vec3 = (0, 1.6, 5)
    look_start: Vec3 = (0, 1.4, 0)
    look_end: Vec3 = (0, 1.4, 0)
    side: int = 1                # which side of the axis the camera sits on (+1/-1)
    start_s: float = 0.0         # offset in the film (filled by the editor)


class ShotList(BaseModel):
    shots: list[Shot]
    notes: list[str] = []


# ---------------------------------------------------------------- lighting
class SceneLighting(BaseModel):
    scene: str
    key_dir: Vec3                # direction the key light travels
    key_color: str
    key_intensity: float
    fill_ratio: float            # fill / key
    ambient_color: str
    sky_top: str
    sky_bottom: str
    fog: float = 0.0
    color_temp_k: int = 5600
    grade: dict = {}             # lift / gamma / gain / saturation / contrast
    rationale: str = ""


class LightingPlan(BaseModel):
    scenes: list[SceneLighting]


# ---------------------------------------------------------------- outputs
class StoryboardFrame(BaseModel):
    shot: str
    image: str                   # relative path
    prompt: str
    provider: str


class VoiceClip(BaseModel):
    line: str
    character: str
    path: str
    duration_s: float
    provider: str


class ReviewNote(BaseModel):
    category: str
    severity: Literal["info", "minor", "major"]
    shot: Optional[str] = None
    timecode: Optional[str] = None
    note: str
    fix: Optional[str] = None    # machine-readable fix the Director can route


class Review(BaseModel):
    version: int
    overall: float
    scores: dict[str, float]
    summary: str
    notes: list[ReviewNote]
    provider: str

"""Build spec: a build as a list of parts, each one primitive on an integer block grid. No model calls here.

GRID. x runs left to right as seen from the build's front, y runs up (0 = the lowest block), z runs from the front
(z = 0) to the back. Every coordinate is a block position; `from` and `to` are inclusive corners (any order).
Directions are named from the front: front (-z), back (+z), left (-x), right (+x), up (+y), down (-y).

PARTS (shape.kind):
- box          a filled box of one block
- hollow_box   the shell of a box (walls, floor and ceiling); `open_faces` leaves sides out (e.g. ["top", "bottom"])
- block        a single block at `from` (`to` is ignored)
- stairs       every cell of the box is a stair facing `facing` (the side the tall part is on = the way you walk to
               climb it), `half` "bottom" (normal) or "top" (upside down). climb = true makes a diagonal staircase:
               layer k of the box holds only row k counted from the side opposite `facing`
- slab         a slab layer: every cell of the box is a slab in its `half` ("bottom" or "top")
- post         fence or wall posts: every cell of the box is a post; neighbouring posts of a part connect
- panel        thin panels (trapdoor, door, pane): every cell holds a plate against its `facing` side (up / down =
               a horizontal plate at the top / bottom of the cell; panes sit in the middle of the cell)
- roof         a gable or shed roof run of stairs over the footprint from..to (x and z), starting at from.y.
               gable: `ridge` "x" or "z" = the axis the ridge runs along; the two slopes climb towards it, an odd
               width gets a slab cap on the ridge. shed: one slope climbing towards `facing`. The roof's top height
               follows from the footprint; to.y is recomputed.

A part: name, block_id (the guess; null when unknown), shape, state, evidence. Evidence = where the part is visible:
[{screenshot (1-based index into the spec's screenshot list), box [x0, y0, x1, y1] around the visible part, block
[x0, y0, x1, y1] tight around one typical block of it}], in the screenshot's own pixels. A part with no evidence is
"unknown": its block_id is cleared and it gets no block guess.

state: "likely" | "check" | "unsure" (the app's three states, app/states.py), "unknown" (no evidence), "confirmed"
(the builder picked the block), or null before block guesses are made.

Validation is strict (unknown keys are errors). Later parts overwrite earlier ones when expanded to voxels.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_PARTS = 80
GRID_MAX = 96            # every coordinate in 0..GRID_MAX-1
MAX_VOXELS = 120_000
KINDS = ("box", "hollow_box", "block", "stairs", "slab", "post", "panel", "roof")
FACINGS = ("front", "back", "left", "right")
PANEL_FACINGS = FACINGS + ("up", "down")
FACES = ("top", "bottom", "front", "back", "left", "right")
STATES = ("likely", "check", "unsure", "unknown", "confirmed")
# unit vector (dx, dz) of each horizontal direction
DIR = {"front": (0, -1), "back": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPPOSITE = {"front": "back", "back": "front", "left": "right", "right": "left", "up": "down", "down": "up"}


class SpecError(ValueError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    screenshot: int = Field(ge=1)
    box: list[float] = Field(min_length=4, max_length=4)
    block: list[float] | None = Field(default=None, min_length=4, max_length=4)

    @field_validator("box", "block")
    @classmethod
    def _ordered(cls, v):
        if v is None:
            return v
        x0, y0, x1, y1 = v
        if x1 <= x0 or y1 <= y0:
            raise ValueError("box must be [x0, y0, x1, y1] with x1 > x0 and y1 > y0")
        return [round(float(a), 1) for a in v]


class Shape(_Strict):
    kind: Literal[KINDS]
    from_: list[int] = Field(alias="from", min_length=3, max_length=3)
    to: list[int] | None = Field(default=None, min_length=3, max_length=3)
    facing: Literal[PANEL_FACINGS] | None = None
    half: Literal["bottom", "top"] | None = None
    climb: bool | None = None
    roof: Literal["gable", "shed"] | None = None
    ridge: Literal["x", "z"] | None = None
    open_faces: list[Literal[FACES]] | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("from_", "to")
    @classmethod
    def _in_grid(cls, v):
        if v is None:
            return v
        if any(not (0 <= c < GRID_MAX) for c in v):
            raise ValueError(f"coordinates must be in 0..{GRID_MAX - 1}")
        return v


class Part(_Strict):
    name: str = Field(min_length=1, max_length=80)
    block_id: str | None = None
    shape: Shape
    state: Literal[STATES] | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    # Filled by guesses.py (A3); never by the reconstruction call.
    guess: dict | None = None


class View(_Strict):
    screenshot: int = Field(ge=1)
    side: str
    elevation_deg: float = Field(ge=-10, le=90)


class BuildSpec(_Strict):
    version: Literal[1] = 1
    screenshots: list[str] = Field(default_factory=list)
    views: list[View] = Field(default_factory=list)
    parts: list[Part] = Field(max_length=MAX_PARTS)


def validate(data: dict, n_screenshots: int | None = None, valid_block=None, lenient: bool = False
             ) -> tuple[BuildSpec, list[str]]:
    """Strict validation, then normalisation. Returns (spec, warnings). Raises SpecError.

    Normalisation (each change is a warning): `to` defaults to `from` for a single block; fields a kind does not use
    are cleared; required fields a kind needs are checked (stairs: facing; slab: half; panel: facing; roof: roof
    type, and ridge for gable / facing for shed); a climbing stair box must be as deep along `facing` as it is tall;
    a roof's to.y is recomputed; evidence pointing at a screenshot that does not exist is dropped; a part with no
    evidence becomes unknown (block_id cleared, state "unknown"); `valid_block(block_id)` (optional) returns the
    repaired ID or None, and an invalid ID on a part with evidence is an error.
    lenient=True (model output): a part with an error is dropped with a warning, an invalid block ID is cleared with
    a warning (the part keeps its evidence, so it still gets a block guess), and the spec is kept."""
    try:
        spec = BuildSpec.model_validate(data)
    except ValidationError as e:
        if not lenient or "parts" not in data:
            raise SpecError(_short(e)) from e
        keep, warnings = [], []
        for i, p in enumerate(data["parts"]):
            try:
                Part.model_validate(p)
                keep.append(p)
            except ValidationError as pe:
                warnings.append(f"part {i + 1} dropped: {_short(pe)}")
        spec, more = validate({**data, "parts": keep[:MAX_PARTS]}, n_screenshots, valid_block, lenient)
        return spec, warnings + more
    warnings: list[str] = []
    dropped: list[int] = []
    for i, p in enumerate(spec.parts):
        try:
            _normalise(i, p, n_screenshots, valid_block, lenient, warnings)
        except SpecError as e:
            if not lenient:
                raise
            warnings.append(f"dropped: {e}")
            dropped.append(i)
    if dropped:
        spec.parts = [p for i, p in enumerate(spec.parts) if i not in dropped]
    n = len(voxels(spec))
    if n > MAX_VOXELS:
        raise SpecError(f"the build expands to {n} blocks (limit {MAX_VOXELS})")
    return spec, warnings


def _normalise(i: int, p: Part, n_screenshots, valid_block, lenient: bool, warnings: list[str]) -> None:
    tag = f"part {i + 1} ({p.name})"
    s = p.shape
    if s.to is None or s.kind == "block":
        s.to = list(s.from_)
    if s.kind in ("stairs",) and s.facing not in FACINGS:
        raise SpecError(f"{tag}: stairs need facing front/back/left/right")
    if s.kind == "stairs" and s.half is None:
        s.half = "bottom"
    if s.kind == "slab" and s.half is None:
        raise SpecError(f"{tag}: a slab layer needs half top or bottom")
    if s.kind == "panel" and s.facing is None:
        raise SpecError(f"{tag}: a panel needs facing")
    if s.kind == "roof":
        if s.roof is None:
            raise SpecError(f"{tag}: a roof needs roof gable or shed")
        if s.roof == "gable" and s.ridge is None:
            raise SpecError(f"{tag}: a gable roof needs ridge x or z")
        if s.roof == "shed" and s.facing not in FACINGS:
            raise SpecError(f"{tag}: a shed roof needs facing front/back/left/right")
    for f, used in (("facing", s.kind in ("stairs", "panel") or (s.kind == "roof" and s.roof == "shed")),
                    ("half", s.kind in ("stairs", "slab")), ("climb", s.kind == "stairs"),
                    ("roof", s.kind == "roof"), ("ridge", s.kind == "roof" and s.roof == "gable"),
                    ("open_faces", s.kind == "hollow_box")):
        if not used and getattr(s, f) not in (None, False, []):
            setattr(s, f, None)
    if s.kind == "stairs" and s.climb:
        lo, hi = _bounds(s)
        along = (hi[0] - lo[0] + 1) if s.facing in ("left", "right") else (hi[2] - lo[2] + 1)
        if along != hi[1] - lo[1] + 1:
            warnings.append(f"{tag}: a climbing stair run must be as deep as it is tall; made a flat run")
            s.climb = False
    if s.kind == "roof":
        base = s.from_[1]   # the roof starts at from.y; to.y follows from the footprint
        s.to = [s.to[0], base, s.to[2]]
        lo, hi = _bounds(s)
        top = base + _roof_rows(s, lo, hi) - 1
        if top >= GRID_MAX:
            raise SpecError(f"{tag}: the roof is taller than the grid")
        s.to = [s.to[0], top, s.to[2]]
    if n_screenshots is not None:
        keep = [e for e in p.evidence if e.screenshot <= n_screenshots]
        if len(keep) < len(p.evidence):
            warnings.append(f"{tag}: evidence for a screenshot that does not exist dropped")
        p.evidence = keep
    if not p.evidence:
        p.block_id, p.state = None, "unknown"
        p.guess = None
    elif valid_block is not None:
        fixed = valid_block(p.block_id) if p.block_id else None
        if fixed is None and lenient:
            warnings.append(f"{tag}: {p.block_id!r} is not a known block ID; cleared")
        elif fixed is None:
            raise SpecError(f"{tag}: {p.block_id!r} is not a known block ID")
        if fixed is not None and fixed != p.block_id:
            warnings.append(f"{tag}: block ID {p.block_id} read as {fixed}")
        p.block_id = fixed
    if p.state == "unknown" and p.evidence:
        p.state = None


def _short(e: ValidationError) -> str:
    errs = e.errors()
    msgs = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in errs[:5]]
    return "; ".join(msgs) + (f" (+{len(errs) - 5} more)" if len(errs) > 5 else "")


def dump(spec: BuildSpec) -> dict:
    return spec.model_dump(by_alias=True, exclude_none=False)


# ---------- voxels ----------

@dataclass(frozen=True)
class Voxel:
    part: int                 # index into spec.parts
    form: str                 # cube | stairs | slab | post | panel
    facing: str | None = None
    half: str | None = None


def _bounds(s: Shape) -> tuple[list[int], list[int]]:
    a, b = s.from_, s.to or s.from_
    return [min(a[i], b[i]) for i in range(3)], [max(a[i], b[i]) for i in range(3)]


def _roof_rows(s: Shape, lo, hi) -> int:
    if s.roof == "gable":
        width = (hi[2] - lo[2] + 1) if s.ridge == "x" else (hi[0] - lo[0] + 1)
        return (width + 1) // 2
    return (hi[0] - lo[0] + 1) if s.facing in ("left", "right") else (hi[2] - lo[2] + 1)


def expand(s: Shape) -> dict[tuple[int, int, int], tuple]:
    """One part's cells -> (form, facing, half)."""
    lo, hi = _bounds(s)
    xs, ys, zs = range(lo[0], hi[0] + 1), range(lo[1], hi[1] + 1), range(lo[2], hi[2] + 1)
    out: dict[tuple[int, int, int], tuple] = {}
    k = s.kind
    if k in ("box", "block"):
        for x in xs:
            for y in ys:
                for z in zs:
                    out[(x, y, z)] = ("cube", None, None)
    elif k == "hollow_box":
        open_ = set(s.open_faces or [])
        for x in xs:
            for y in ys:
                for z in zs:
                    on = ((x == lo[0] and "left" not in open_) or (x == hi[0] and "right" not in open_)
                          or (y == lo[1] and "bottom" not in open_) or (y == hi[1] and "top" not in open_)
                          or (z == lo[2] and "front" not in open_) or (z == hi[2] and "back" not in open_))
                    if on:
                        out[(x, y, z)] = ("cube", None, None)
    elif k == "stairs":
        dx, dz = DIR[s.facing]
        for x in xs:
            for y in ys:
                for z in zs:
                    if s.climb:
                        # row index counted from the side opposite `facing`
                        if dx:
                            row = (x - lo[0]) if dx > 0 else (hi[0] - x)
                        else:
                            row = (z - lo[2]) if dz > 0 else (hi[2] - z)
                        if row != y - lo[1]:
                            continue
                    out[(x, y, z)] = ("stairs", s.facing, s.half)
    elif k == "slab":
        for x in xs:
            for y in ys:
                for z in zs:
                    out[(x, y, z)] = ("slab", None, s.half)
    elif k == "post":
        for x in xs:
            for y in ys:
                for z in zs:
                    out[(x, y, z)] = ("post", None, None)
    elif k == "panel":
        for x in xs:
            for y in ys:
                for z in zs:
                    out[(x, y, z)] = ("panel", s.facing, None)
    elif k == "roof":
        y0 = lo[1]
        if s.roof == "gable":
            if s.ridge == "x":   # slopes climb along z, from the front and from the back
                n = (hi[2] - lo[2] + 2) // 2
                for i in range(n):
                    zf, zb = lo[2] + i, hi[2] - i
                    for x in xs:
                        if zf == zb:
                            out[(x, y0 + i, zf)] = ("slab", None, "bottom")
                        else:
                            out[(x, y0 + i, zf)] = ("stairs", "back", "bottom")
                            out[(x, y0 + i, zb)] = ("stairs", "front", "bottom")
            else:                # slopes climb along x
                n = (hi[0] - lo[0] + 2) // 2
                for i in range(n):
                    xl, xr = lo[0] + i, hi[0] - i
                    for z in zs:
                        if xl == xr:
                            out[(xl, y0 + i, z)] = ("slab", None, "bottom")
                        else:
                            out[(xl, y0 + i, z)] = ("stairs", "right", "bottom")
                            out[(xr, y0 + i, z)] = ("stairs", "left", "bottom")
        else:   # shed: one slope climbing towards `facing`
            dx, dz = DIR[s.facing]
            for x in xs:
                for z in zs:
                    if dx:
                        row = (x - lo[0]) if dx > 0 else (hi[0] - x)
                    else:
                        row = (z - lo[2]) if dz > 0 else (hi[2] - z)
                    out[(x, y0 + row, z)] = ("stairs", s.facing, "bottom")
    return out


def voxels(spec: BuildSpec) -> dict[tuple[int, int, int], Voxel]:
    """Every part expanded on the grid; a later part overwrites an earlier one."""
    out: dict[tuple[int, int, int], Voxel] = {}
    for i, p in enumerate(spec.parts):
        for pos, (form, facing, half) in expand(p.shape).items():
            out[pos] = Voxel(i, form, facing, half)
    return out


def counts(spec: BuildSpec) -> dict:
    """Parts and blocks: total, unknown, and blocks per part (after overwriting)."""
    vox = voxels(spec)
    per_part = [0] * len(spec.parts)
    for v in vox.values():
        per_part[v.part] += 1
    unknown = [i for i, p in enumerate(spec.parts) if not p.evidence]
    return {"parts": len(spec.parts), "unknown_parts": len(unknown), "blocks": len(vox),
            "unknown_blocks": sum(per_part[i] for i in unknown), "blocks_per_part": per_part,
            "hidden_parts": sum(1 for n in per_part if n == 0)}


# ---------- geometry (shared idea with the viewer: unit-cell boxes per form) ----------

def cell_boxes(v: Voxel, neighbours=None) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
    """Axis-aligned boxes inside the unit cell [0,1]^3 (x right, y up, z back) that draw one voxel.
    neighbours(dx, dz) -> True when the horizontal neighbour is a post or a solid block (for post bars)."""
    if v.form == "cube":
        return [((0, 0, 0), (1, 1, 1))]
    if v.form == "slab":
        return [((0, 0.5, 0), (1, 1, 1))] if v.half == "top" else [((0, 0, 0), (1, 0.5, 1))]
    if v.form == "stairs":
        base = ((0, 0.5, 0), (1, 1, 1)) if v.half == "top" else ((0, 0, 0), (1, 0.5, 1))
        y0, y1 = (0.0, 0.5) if v.half == "top" else (0.5, 1.0)
        step = {"back": ((0, y0, 0.5), (1, y1, 1)), "front": ((0, y0, 0), (1, y1, 0.5)),
                "right": ((0.5, y0, 0), (1, y1, 1)), "left": ((0, y0, 0), (0.5, y1, 1))}[v.facing]
        return [base, step]
    if v.form == "post":
        out = [((0.375, 0, 0.375), (0.625, 1, 0.625))]
        if neighbours:
            for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if neighbours(dx, dz):
                    x0, x1 = (0.625, 1) if dx > 0 else (0, 0.375) if dx < 0 else (0.4375, 0.5625)
                    z0, z1 = (0.625, 1) if dz > 0 else (0, 0.375) if dz < 0 else (0.4375, 0.5625)
                    out.append(((x0, 0.4, z0), (x1, 0.9, z1)))
        return out
    if v.form == "panel":
        t = 0.1875
        return [{"front": ((0, 0, 0), (1, 1, t)), "back": ((0, 0, 1 - t), (1, 1, 1)),
                 "left": ((0, 0, 0), (t, 1, 1)), "right": ((1 - t, 0, 0), (1, 1, 1)),
                 "up": ((0, 1 - t, 0), (1, 1, 1)), "down": ((0, 0, 0), (1, t, 1))}[v.facing or "front"]]
    return [((0, 0, 0), (1, 1, 1))]


def pane_centre(boxes, facing: str | None):
    """Panes sit in the middle of the cell, not against a side."""
    if facing in ("front", "back"):
        return [((0, 0, 0.4375), (1, 1, 0.5625))]
    if facing in ("left", "right"):
        return [((0.4375, 0, 0), (0.5625, 1, 1))]
    return boxes


# ---------- tool schema (the reconstruction calls return this) ----------

def _nullable(t: dict) -> dict:
    return {"anyOf": [t, {"type": "null"}]}


INT3 = {"type": "array", "items": {"type": "integer"}, "description": "[x, y, z]"}
BOX4 = {"type": "array", "items": {"type": "number"}, "description": "[x0, y0, x1, y1] in the screenshot's pixels"}
SHAPE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["kind", "from", "to", "facing", "half", "climb", "roof", "ridge", "open_faces"],
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "from": INT3, "to": INT3,
        "facing": _nullable({"type": "string", "enum": list(PANEL_FACINGS)}),
        "half": _nullable({"type": "string", "enum": ["bottom", "top"]}),
        "climb": _nullable({"type": "boolean"}),
        "roof": _nullable({"type": "string", "enum": ["gable", "shed"]}),
        "ridge": _nullable({"type": "string", "enum": ["x", "z"]}),
        "open_faces": _nullable({"type": "array", "items": {"type": "string", "enum": list(FACES)}}),
    },
}
EVIDENCE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["screenshot", "box", "block"],
    "properties": {"screenshot": {"type": "integer", "description": "1-based screenshot number"},
                   "box": BOX4, "block": BOX4},
}
PART_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["name", "block_id", "shape", "evidence"],
    "properties": {
        "name": {"type": "string", "description": "short name, e.g. 'front wall', 'roof, left slope'"},
        "block_id": _nullable({"type": "string", "description": "Minecraft block ID without 'minecraft:'"}),
        "shape": SHAPE_SCHEMA,
        "evidence": {"type": "array", "items": EVIDENCE_SCHEMA},
    },
}
VIEW_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["screenshot", "side", "elevation_deg"],
    "properties": {"screenshot": {"type": "integer"},
                   "side": {"type": "string", "enum": ["front", "back", "left", "right", "front-left corner",
                                                       "front-right corner", "back-left corner",
                                                       "back-right corner", "interior", "top"]},
                   "elevation_deg": {"type": "number", "description": "camera height angle: 0 = level, 90 = straight down"}},
}

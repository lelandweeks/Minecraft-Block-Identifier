"""Reconstruction calls (Claude Fable): screenshots -> build spec (app/model3d/spec.py).

Call 1, per screenshot: which side of the build it shows, the camera's height angle, the rough size in blocks of what
is visible, notable features.
Call 2, all screenshots together plus call 1's answers: the build spec (tool call, at most 80 parts).
Critique, at most 2 rounds: the current spec is rendered (app/model3d/render.py) from the side each screenshot shows;
every render is sent beside its screenshot with the spec, and the model rates how close the model is (0-10), lists
the differences and returns a corrected spec. A last call rates the final round's spec. The round the model itself
rated highest is kept (a tie keeps the later round); every round is saved.

Screenshots get the app's auto-exposure (app/light.py) and the app's size cap (app/client.prepare_image; Fable reads
images up to 2576 px unscaled, so its pixel coordinates are those of the image sent). Evidence boxes are scaled back
to the original screenshot's pixels.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from app import assets, light
from app.client import ModelClient, ModelError, ToolResult, image_block, prepare_image
from app.model3d import render as R
from app.model3d import spec as S

MODEL = "claude-fable-5-2"
EFFORT_VIEW = "medium"
EFFORT_SPEC = "high"
SPEC_MAX_TOKENS = 64000
ROUNDS = 2
RENDER_SIZE = 768

# ---------- screenshots ----------


@dataclass
class Shot:
    name: str
    path: Path
    img: Image.Image     # original pixels
    sent: Image.Image    # auto-exposed, size-capped: what the model sees

    @property
    def scale(self) -> tuple[float, float]:
        return self.img.width / self.sent.width, self.img.height / self.sent.height


def load_shot(path: Path, name: str | None = None) -> Shot:
    img = Image.open(path).convert("RGB")
    corr = light.Correction(light.exposure_gain(img))
    return Shot(name or path.stem, path, img, prepare_image(corr.apply(img)))


def _shot_blocks(shots: list[Shot], cache_last: bool = True) -> list[dict]:
    out: list[dict] = []
    for k, sh in enumerate(shots, 1):
        out.append({"type": "text", "text": f"Screenshot {k} ({sh.sent.width} x {sh.sent.height} pixels):"})
        out.append(image_block(sh.sent))
    if cache_last and out:
        out[-1] = {**out[-1], "cache_control": {"type": "ephemeral"}}
    return out


# ---------- call 1 ----------

SYSTEM_VIEW = [{"type": "text", "text": (
    "You look at one screenshot of a Minecraft build. Say which side of the build it shows (the front is the side "
    "with the main entrance; if you cannot tell, pick the most likely), how high the camera is (0 = level with the "
    "build, 90 = straight down), the rough size in blocks of the part of the build you can see (count blocks using "
    "known sizes: a door is 2 blocks tall and 1 wide, a fence post is 1 wide, a slab is half a block, a player is "
    "2 tall), and its notable features (walls, roof shape, windows, doors, stairs, fences, chimneys, lights, "
    "plants). Be brief.")}]

TOOL_VIEW = {
    "name": "describe_view",
    "description": "Describe what one screenshot shows of the build.",
    "input_schema": {
        "type": "object", "additionalProperties": False,
        "required": ["side", "elevation_deg", "visible_size", "features"],
        "properties": {
            "side": S.VIEW_SCHEMA["properties"]["side"],
            "elevation_deg": {"type": "number"},
            "visible_size": {"type": "object", "additionalProperties": False,
                             "required": ["width", "height", "depth"],
                             "properties": {"width": {"type": "integer"}, "height": {"type": "integer"},
                                            "depth": {"type": "integer"}},
                             "description": "blocks: width left-right, height, depth front-back (0 if not visible)"},
            "features": {"type": "array", "items": {"type": "string"}},
        },
    },
}


async def call1(client: ModelClient, shot: Shot) -> tuple[dict, ToolResult]:
    content = [{"type": "text", "text": f"The screenshot ({shot.sent.width} x {shot.sent.height} pixels):"},
               image_block(shot.sent), {"type": "text", "text": "Which side of the build does it show?"}]
    res = await client.call_tool(system=SYSTEM_VIEW, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_VIEW, max_tokens=16000, model=MODEL, effort=EFFORT_VIEW)
    d = dict(res.data)
    try:
        d["elevation_deg"] = max(-10.0, min(90.0, float(d.get("elevation_deg", 25))))
    except (TypeError, ValueError):
        d["elevation_deg"] = 25.0
    return d, res


# ---------- call 2 and the critique ----------

GRID_HELP = """THE GRID. x runs left to right as seen from the build's front, y runs up (0 = the lowest block of the build, \
including foundations), z runs from the front (z = 0) to the back. Every coordinate is a whole block. "from" and "to" are \
inclusive corners. Directions are named from the front: front (-z), back (+z), left (-x), right (+x), up, down.

PART KINDS (shape.kind):
- box: a filled box of one block.
- hollow_box: the shell of a box (4 walls, floor, ceiling); open_faces leaves sides out, e.g. ["top", "bottom"] for walls only.
- block: one block at "from".
- stairs: every cell of the box is a stair. facing = the side the tall part is on (the way you walk to climb it); \
half "bottom" (normal) or "top" (upside down). climb true = a diagonal staircase: layer k of the box holds only row k, \
counted from the side opposite "facing" (the box must be as deep along facing as it is tall).
- slab: a slab layer; every cell is a slab in its half "bottom" or "top".
- post: fence or wall posts; every cell is a post, neighbouring posts connect.
- panel: thin panels (trapdoor, door, glass pane, iron bars): every cell holds a plate against its "facing" side; \
facing up / down = a horizontal plate at the top / bottom of the cell (a closed trapdoor); a door is 2 cells tall.
- roof: a gable or shed roof run of stairs over the footprint from..to in x and z, starting at height from.y. \
gable: ridge "x" or "z" = the axis the ridge runs along; both slopes climb towards it, an odd width gets a slab on the \
ridge. shed: one slope climbing towards "facing". The roof's height follows from its footprint.
Unused shape fields are null. Parts are applied in order and a later part overwrites the cells of earlier ones, so put \
large parts first (a whole wall as one box) and details after (windows as panels over the wall, a door, trim, lights).

BLOCK IDS. Minecraft Java block IDs without "minecraft:", e.g. spruce_planks, stone_bricks, oak_stairs, \
cobblestone_wall, spruce_trapdoor, glass_pane, lantern. Use the exact block of the part (stairs parts use a *_stairs \
block, slab layers a *_slab, posts a *_fence or *_wall, panels a *_trapdoor, *_door or *_pane).

EVIDENCE. For each part, list every screenshot where it is visible: "box" = [x0, y0, x1, y1] around the visible \
part, "block" = [x0, y0, x1, y1] tight around ONE clearly visible, typical block of the part (it is used to identify \
the block, so pick a well-lit, unobstructed one), both in that screenshot's pixels. A part that no screenshot shows \
(for example a back wall when no screenshot shows the back) may be included when the build needs it, but give it \
evidence [] and block_id null: it will be shown as unknown and never guessed.

VIEWS. For every screenshot give the side it shows and the camera's height angle (0 = level, 90 = straight down), \
consistent with your grid (the front is z = 0)."""

SYSTEM_SPEC = [{"type": "text", "cache_control": {"type": "ephemeral"}, "text": (
    "You rebuild a Minecraft build as a block model from screenshots of it. The model is a list of parts, each one "
    "simple shape on an integer block grid with one block ID.\n\n" + GRID_HELP + "\n\n"
    "Count blocks using known sizes: a door is 2 blocks tall and 1 wide, a fence post is 1 wide, a slab is half a "
    "block, a trapdoor is one block wide, a lantern sits in one block, a player is 2 tall. Make the sizes agree "
    "across screenshots. Prefer fewer, larger parts; use at most 80 parts. Model what you can see; do not invent "
    "interiors or hidden sides.")}]

PARTS_PROPS = {"views": {"type": "array", "items": S.VIEW_SCHEMA},
               "parts": {"type": "array", "items": S.PART_SCHEMA}}

TOOL_SPEC = {
    "name": "build_spec",
    "description": "The build as a list of parts on the block grid, and the side each screenshot shows.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["views", "parts"],
                     "properties": PARTS_PROPS},
}

TOOL_CRITIQUE = {
    "name": "corrected_spec",
    "description": ("Rate how closely the current model's renders match the screenshots, list the differences, and "
                    "give the full corrected build (every part, not only the changes)."),
    "input_schema": {"type": "object", "additionalProperties": False,
                     "required": ["rating", "differences", "views", "parts"],
                     "properties": {"rating": {"type": "integer", "description": "0-10 for the CURRENT model: "
                                                                                 "10 = the renders show the same build"},
                                    "differences": {"type": "array", "items": {"type": "string"}},
                                    **PARTS_PROPS}},
}

TOOL_RATE = {
    "name": "rate_spec",
    "description": "Rate how closely the model's renders match the screenshots and list the differences.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["rating", "differences"],
                     "properties": {"rating": {"type": "integer", "description": "0-10: 10 = the renders show the "
                                                                                 "same build"},
                                    "differences": {"type": "array", "items": {"type": "string"}}}},
}

RENDER_NOTE = ("Each render is the current model drawn from the side and height its screenshot shows, with flat "
               "colours (each block's average texture colour), darker block outlines, and grey hatching for parts "
               "no screenshot shows. The render is fitted to the frame, so compare shape and proportions, not scale "
               "or exact framing.")


def to_spec(data: dict, shots: list[Shot], views_fallback: list[dict]) -> tuple[S.BuildSpec, list[str]]:
    """The model's tool input -> a validated spec in original-screenshot pixels."""
    parts = []
    for p in data.get("parts", []) or []:
        p = json.loads(json.dumps(p))
        ev = []
        for e in p.get("evidence", []) or []:
            k = e.get("screenshot")
            if not isinstance(k, int) or not 1 <= k <= len(shots):
                continue
            sx, sy = shots[k - 1].scale
            W, H = shots[k - 1].img.size

            def conv(b):
                if not isinstance(b, list) or len(b) != 4:
                    return None
                x0, y0, x1, y1 = (float(v) for v in b)
                x0, x1 = sorted((x0 * sx, x1 * sx))
                y0, y1 = sorted((y0 * sy, y1 * sy))
                x0, x1 = max(0.0, x0), min(float(W), x1)
                y0, y1 = max(0.0, y0), min(float(H), y1)
                return [x0, y0, x1, y1] if x1 - x0 >= 1 and y1 - y0 >= 1 else None
            box, blk = conv(e.get("box")), conv(e.get("block"))
            if box is None and blk is None:
                continue
            ev.append({"screenshot": k, "box": box or blk, "block": blk})
        p["evidence"] = ev
        parts.append(p)
    views = data.get("views") or []
    have = {v.get("screenshot") for v in views if isinstance(v, dict)}
    views = [v for v in views if isinstance(v, dict) and isinstance(v.get("screenshot"), int)
             and 1 <= v["screenshot"] <= len(shots)]
    views += [{"screenshot": k, "side": f["side"], "elevation_deg": f["elevation_deg"]}
              for k, f in enumerate(views_fallback, 1) if k not in have]
    views = sorted({v["screenshot"]: {**v, "elevation_deg": max(-10.0, min(90.0, float(v["elevation_deg"])))}
                    for v in views}.values(), key=lambda v: v["screenshot"])
    return S.validate({"screenshots": [s.name for s in shots], "views": views, "parts": parts},
                      n_screenshots=len(shots), valid_block=assets.repair_id, lenient=True)


def spec_for_prompt(spec: S.BuildSpec, shots: list[Shot]) -> str:
    """The spec as the model wrote it: evidence in the pixels of the images it sees."""
    d = S.dump(spec)
    for p in d["parts"]:
        p.pop("state", None)
        p.pop("guess", None)
        for e in p["evidence"]:
            sx, sy = shots[e["screenshot"] - 1].scale
            for k in ("box", "block"):
                if e.get(k):
                    b = e[k]
                    e[k] = [round(b[0] / sx), round(b[1] / sy), round(b[2] / sx), round(b[3] / sy)]
    return json.dumps({"views": d["views"], "parts": d["parts"]}, separators=(",", ":"))


def renders_for(spec: S.BuildSpec) -> list[tuple[int, Image.Image | None]]:
    """(screenshot number, render or None for an interior view) for every view of the spec."""
    out = []
    for v in spec.views:
        out.append((v.screenshot, None if v.side == "interior"
                    else R.render(spec, v.side, v.elevation_deg, RENDER_SIZE)))
    return out


async def call2(client: ModelClient, shots: list[Shot], views: list[dict]) -> tuple[dict, ToolResult]:
    notes = [{"screenshot": k, **v} for k, v in enumerate(views, 1)]
    content = [*_shot_blocks(shots),
               {"type": "text", "text": ("Notes from a first look at each screenshot on its own (the side each "
                                         "shows may be wrong; decide from all screenshots together):\n"
                                         + json.dumps(notes, separators=(",", ":")))},
               {"type": "text", "text": "Rebuild this build as a block model."}]
    res = await client.call_tool(system=SYSTEM_SPEC, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_SPEC, max_tokens=SPEC_MAX_TOKENS, model=MODEL, effort=EFFORT_SPEC,
                                 stream=True)
    return res.data, res


def _critique_content(shots: list[Shot], spec: S.BuildSpec, renders) -> list[dict]:
    content = [*_shot_blocks(shots),
               {"type": "text", "text": "The current model:\n" + spec_for_prompt(spec, shots)},
               {"type": "text", "text": RENDER_NOTE}]
    for k, img in renders:
        if img is None:
            content.append({"type": "text", "text": f"Screenshot {k} is an interior view: no render."})
            continue
        v = next(x for x in spec.views if x.screenshot == k)
        content += [{"type": "text", "text": f"Render of the current model as screenshot {k} shows it "
                                             f"({v.side}, camera at {v.elevation_deg:.0f} degrees):"},
                    image_block(img)]
    return content


async def critique(client: ModelClient, shots: list[Shot], spec: S.BuildSpec, renders,
                   max_tokens: int = SPEC_MAX_TOKENS) -> tuple[dict, ToolResult]:
    content = _critique_content(shots, spec, renders) + [{"type": "text", "text": (
        "Compare each render with its screenshot: overall size and proportions, block counts, roof shape and "
        "height, where windows, doors and details are, and block colours. Rate the current model, list the main "
        "differences, then give the full corrected model.")}]
    res = await client.call_tool(system=SYSTEM_SPEC, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_CRITIQUE, max_tokens=max_tokens, model=MODEL, effort=EFFORT_SPEC,
                                 stream=True)
    return res.data, res


async def rate(client: ModelClient, shots: list[Shot], spec: S.BuildSpec, renders) -> tuple[dict, ToolResult]:
    content = _critique_content(shots, spec, renders) + [{"type": "text", "text": (
        "Compare each render with its screenshot: overall size and proportions, block counts, roof shape and "
        "height, where windows, doors and details are, and block colours. Rate the model and list the main "
        "differences.")}]
    res = await client.call_tool(system=SYSTEM_SPEC, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_RATE, max_tokens=SPEC_MAX_TOKENS, model=MODEL, effort=EFFORT_SPEC,
                                 stream=True)
    return res.data, res


def _rating(d: dict) -> int | None:
    try:
        return max(0, min(10, int(d.get("rating"))))
    except (TypeError, ValueError):
        return None


def _cost(res: ToolResult) -> float:
    return 0.0 if res.cached else res.cost_usd


async def reconstruct(client: ModelClient, shots: list[Shot], out_dir: Path | None = None, rounds: int = ROUNDS,
                      progress=None, critique_max_tokens: int = SPEC_MAX_TOKENS) -> dict:
    """The whole stage: call 1 per screenshot, call 2, `rounds` critique rounds and a last rating. Returns
    {"rounds": [{spec, warnings, rating, differences, cost}], "kept": index, "views": call 1 answers, "cost"}.
    `out_dir` gets round<n>.json and round<n>_view<k>.png (the renders the model was shown).
    A critique that runs out of output tokens ends the loop: that round's spec is then rated by the last call."""
    say = progress or (lambda *_: None)
    cost = 0.0
    say("views", 0, len(shots))
    r1 = await asyncio.gather(*(call1(client, s) for s in shots))
    views = [d for d, _ in r1]
    cost += sum(_cost(r) for _, r in r1)
    say("spec", 0, 1)
    data, res = await call2(client, shots, views)
    cost += _cost(res)
    spec, warns = to_spec(data, shots, views)
    rounds_out = [{"spec": spec, "warnings": warns, "rating": None, "differences": [], "cost": _cost(res)}]
    for n in range(1, rounds + 1):
        say("critique", n, rounds)
        cur = rounds_out[-1]
        rend = renders_for(cur["spec"])
        _save_round(out_dir, n - 1, cur, rend)
        try:
            data, res = await critique(client, shots, cur["spec"], rend, critique_max_tokens)
        except ModelError as e:
            if "output tokens" not in str(e):
                raise
            cur["warnings"] = cur["warnings"] + [f"critique round {n} ran out of output tokens; loop ended"]
            break
        cost += _cost(res)
        cur["rating"], cur["differences"] = _rating(data), list(data.get("differences") or [])[:20]
        try:
            spec, warns = to_spec(data, shots, views)
        except S.SpecError as e:
            warns, spec = [f"round {n} spec rejected: {e}"], None
        if spec is None or not spec.parts:
            cur["warnings"] = cur["warnings"] + (warns or ["empty corrected spec"])
            break
        rounds_out.append({"spec": spec, "warnings": warns, "rating": None, "differences": [], "cost": _cost(res)})
    last = rounds_out[-1]
    if last["rating"] is None:
        say("rating", 1, 1)
        rend = renders_for(last["spec"])
        data, res = await rate(client, shots, last["spec"], rend)
        cost += _cost(res)
        last["rating"], last["differences"] = _rating(data), list(data.get("differences") or [])[:20]
        last["cost"] += _cost(res)
        _save_round(out_dir, len(rounds_out) - 1, last, rend)
    kept = max(range(len(rounds_out)), key=lambda i: (rounds_out[i]["rating"] or -1, i))
    if out_dir:
        for i, r in enumerate(rounds_out):
            _save_round(out_dir, i, r, None)
    return {"rounds": rounds_out, "kept": kept, "views": views, "cost": cost}


def _save_round(out_dir: Path | None, i: int, r: dict, renders) -> None:
    if out_dir is None:
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"round{i}.json").write_text(json.dumps(
        {"round": i, "rating": r["rating"], "differences": r["differences"], "warnings": r["warnings"],
         "cost_usd": round(r["cost"], 6), "counts": S.counts(r["spec"]), "spec": S.dump(r["spec"])}, indent=1))
    for k, img in renders or []:
        if img is not None:
            img.save(out_dir / f"round{i}_view{k}.png")


def load_round(path: Path) -> tuple[S.BuildSpec, dict]:
    d = json.loads(path.read_text())
    spec, _ = S.validate(d["spec"])
    return spec, d


__all__ = ["Shot", "load_shot", "reconstruct", "call1", "to_spec", "renders_for", "load_round", "ModelError"]

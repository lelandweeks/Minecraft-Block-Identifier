"""Method F/G: identify one boxed block as material + shape.

1. Call 1 (shape + first guesses): a context view 3x the box size with the box outlined, and the tight
   crop upscaled with nearest-neighbour. The model returns the shape (fixed list) with a confidence, up
   to 3 material guesses and one sentence.
2. Material lookup (no API call, app/matlookup.py) on the tight crop; colour only when the box is not
   one face (very non-square, or call 1's shape is not a full cube).
3. Call 2 (material): the tight crop plus the options = lookup top 10 + the model's 3 guesses,
   de-duplicated, capped at 15. Each option is shown as its flat face texture (nearest-neighbour
   upscale) AND its 128x128 block picture. The model returns the top 3 materials with confidences and
   one sentence.
4. Final block = compose(material, shape) (app/shapes.py). If that combination does not exist, the
   material's base block is returned and marked unsure: "no <shape> exists for <material>".

PR #5 options (each a setting, all off by default = the merged pipeline): effort; a palette pass (one call per
screenshot listing up to 25 blocks the build likely uses, given to every box as a hint); the whole screenshot
(downscaled, box outlined) in call 1; more material options in call 2; the lookup shape filter; votes (several
independent runs per box, majority material and majority shape; see identify_box_voted).

F = Claude Haiku for both calls, G = Claude Sonnet for both calls. H and H2 (Haiku) skip call 2, or make it
only when the lookup is undecided; see MODELS. Method E (app/verify.py) is unchanged.
"""
from __future__ import annotations

import difflib
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

from app import assets, light, mask as fgmask, matlookup, memory as pmemory, shapes
from app.client import ModelClient, ModelError, ToolResult, image_block
from app.config import settings

MODELS = {"F": "claude-haiku-5-5", "G": "claude-sonnet-5-5", "H": "claude-haiku-5-5", "H2": "claude-haiku-5-5",
          "H3": "claude-haiku-5-5"}
# H:  material = the lookup's top material, shape = call 1's shape; no call 2.
# H2: as H, but when the lookup's top two materials are close (distance gap < settings.h2_close), call 2
#     decides between the lookup's top H2_OPTIONS materials.
# H3: if call 1's shape is a full cube and the foreground mask says the block fills at least H3_FILL of the box,
#     the masked lookup's top material decides (no call 2); otherwise call 2 decides among the lookup's top 10 plus
#     call 1's 3 guesses (as F). H3_FILL = "most of the box", fixed before any H3 result was seen.
H3_FILL = 0.75
H2_OPTIONS = 5
LOOKUP_K = 10
MODEL_GUESSES = 3
MAX_OPTIONS = 15
N_OPTIONS = 13          # merged default: lookup top 10 + the model's 3 guesses
PALETTE_MAX = 25
OVERVIEW_MAX = 768      # long side of the whole-screenshot view (context option)
CONTEXT_FACTOR = 3
CONTEXT_MIN, VIEW_MAX = 384, 768
CROP_MIN = 256
OUTLINE = (255, 0, 0)

SHAPE_HELP = """Shapes (pick exactly one):
- cube: a full block (also a full block seen from one face)
- stairs: a stair block (step profile, two heights)
- slab: a half-height block (bottom or top half of the space)
- wall: a stone-type wall post, thicker than a fence post, often with a raised centre
- fence: a thin wooden (or nether brick) post with bars sticking out when connected
- fence_gate: a gate between fence posts
- trapdoor: a thin square panel (flat on the floor or standing upright when open)
- door: a two-block-tall door
- pane: glass pane or iron/copper bars: a thin vertical sheet
- pillar: a log, wood, stem, basalt, quartz pillar or other block with distinct end and side faces
- other: anything else (signs, buttons, plants, carpets, rails, chests, beds, lanterns, ...)"""

# Item 3: one labelled example picture per shape (the local 128x128 block pictures, never committed), sent at
# the start of call 1's user message and cached with it. The guidance sentence addresses the two shape errors
# measured on the PR #3 shape wall (open trapdoors called cube, fence posts called pillar).
SHAPE_EXAMPLES = (("cube", "stone"), ("stairs", "oak_stairs"), ("slab", "oak_slab"), ("wall", "cobblestone_wall"),
                  ("fence", "oak_fence"), ("fence_gate", "oak_fence_gate"), ("trapdoor", "oak_trapdoor"),
                  ("door", "oak_door"), ("pane", "glass_pane"), ("pillar", "oak_log"), ("other", "lantern"))
SHAPE_GUIDANCE = ("Two common mistakes to avoid: an open trapdoor seen face-on is a thin panel standing upright, so "
                  "answer trapdoor and not cube even when it fills the box, and a fence post is a thin post about a "
                  "quarter of a block wide, much thinner than a pillar, which is a full block.")

MATERIAL_HELP = """A material is the base block whose texture a block uses, named by that base block's ID:
oak_stairs, oak_slab, oak_fence, oak_trapdoor, oak_door -> oak_planks; tuff_brick_stairs -> tuff_bricks;
stone_brick_wall -> stone_bricks; quartz_stairs -> quartz_block; glass_pane -> glass; white_carpet -> white_wool.
A full block that is not a variant is its own material (stone, oak_log, furnace)."""


@lru_cache(maxsize=1)
def _system_call1() -> list[dict]:
    text = ("You identify one Minecraft block in a screenshot. You get two images: (1) a context view "
            "with the block outlined by a red box, and (2) a close-up of exactly the boxed area. Judge the "
            "block's SHAPE from the context view (its outline, depth and silhouette against neighbours) and "
            "its MATERIAL from the texture.\n\n" + SHAPE_HELP + "\n\n" + MATERIAL_HELP +
            "\n\nGive up to 3 material guesses, most likely first, each with a 0-1 confidence, using ONLY "
            "IDs from this list of valid materials:\n" + ", ".join(shapes.materials()))
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


SYSTEM_CALL2 = [{"type": "text", "text": (
    "You identify the material of one Minecraft block from a close-up. A material is the base block whose "
    "texture the block uses (oak_stairs is made of oak_planks). You get the close-up and a list of option "
    "materials, each shown as its flat 16x16 texture enlarged and as a 3D block picture. Compare texture "
    "pattern and colour carefully; the in-game face is darker than the flat texture and may be shaded. "
    "Report the 3 most likely materials with a 0-1 confidence each (they need not sum to 1) and one "
    "sentence on why the top choice fits. Pick from the options when one matches.")}]

TOOL_CALL1 = {
    "name": "report_shape_and_guesses",
    "description": "Report the block's shape with a confidence, up to 3 material guesses and one sentence.",
    "input_schema": {
        "type": "object",
        "properties": {
            "shape": {"type": "string", "enum": list(shapes.SHAPES)},
            "shape_confidence": {"type": "number", "description": "0-1"},
            "materials": {"type": "array", "description": "Up to 3, most likely first.",
                          "items": {"type": "object",
                                    "properties": {"material": {"type": "string"}, "confidence": {"type": "number"}},
                                    "required": ["material", "confidence"], "additionalProperties": False}},
            "reason": {"type": "string", "description": "One sentence."},
        },
        "required": ["shape", "shape_confidence", "materials", "reason"],
        "additionalProperties": False,
    },
}

TOOL_CALL2 = {
    "name": "report_material",
    "description": "Report the 3 most likely materials with confidences and one sentence.",
    "input_schema": {
        "type": "object",
        "properties": {
            "top3": {"type": "array", "description": "Exactly 3 entries, most likely first.",
                     "items": {"type": "object",
                               "properties": {"material": {"type": "string"}, "confidence": {"type": "number"}},
                               "required": ["material", "confidence"], "additionalProperties": False}},
            "reason": {"type": "string", "description": "One sentence."},
        },
        "required": ["top3", "reason"],
        "additionalProperties": False,
    },
}


SYSTEM_PALETTE = [{"type": "text", "text": (
    "You look at one Minecraft screenshot of a build and list the blocks the build uses, so that a later step "
    "identifying single blocks has a list of likely candidates. List up to 25 block IDs (Minecraft IDs such as "
    "stone_brick_stairs, spruce_planks, cobblestone_wall), most used first, each with a few words on where in the "
    "build it is. Include stairs, slabs, walls, fences, trapdoors and doors as their own IDs. Ignore the sky, "
    "terrain far from the build, and items or mobs.")}]

TOOL_PALETTE = {
    "name": "report_palette",
    "description": "Report up to 25 block IDs the build likely uses, each with where it is.",
    "input_schema": {
        "type": "object",
        "properties": {
            "blocks": {"type": "array", "description": "Up to 25, most used first.",
                       "items": {"type": "object",
                                 "properties": {"block_id": {"type": "string"},
                                                "where": {"type": "string", "description": "A few words."}},
                                 "required": ["block_id", "where"], "additionalProperties": False}},
        },
        "required": ["blocks"],
        "additionalProperties": False,
    },
}


def palette_hint(palette: list[dict]) -> str:
    """The palette as a hint for the per-box calls (never a restriction)."""
    items = "; ".join(f"{b['block_id']} ({b['where']})" if b.get("where") else b["block_id"] for b in palette)
    return ("Blocks likely in this build, from one look at the whole screenshot. This is a hint, not a restriction: "
            "the boxed block may be something else. " + items)


def max_tokens_for(effort: str | None) -> int:
    """4096 as merged (medium); more room for thinking at higher effort."""
    return 4096 if effort in (None, "low", "medium") else 16000


# ---------- images ----------

def _fit(img: Image.Image, min_side: int, max_side: int) -> Image.Image:
    w, h = img.size
    if min(w, h) < min_side:
        f = min_side / min(w, h)
        if max(w, h) * f > max_side:
            f = max(1.0, max_side / max(w, h))
        img = img.resize((max(1, round(w * f)), max(1, round(h * f))), Image.NEAREST)
    if max(img.size) > max_side:
        f = max_side / max(img.size)
        img = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))), Image.LANCZOS)
    return img


def make_views(img: Image.Image, box: list[int]) -> tuple[Image.Image, Image.Image]:
    """(context view with the box outlined, tight crop upscaled). `box` = [x0, y0, x1, y1] in img pixels."""
    img = img.convert("RGB")
    W, H = img.size
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    crop = img.crop((x0, y0, x1, y1))
    bw, bh = x1 - x0, y1 - y0
    cx0 = max(0, x0 - bw * (CONTEXT_FACTOR - 1) // 2)
    cy0 = max(0, y0 - bh * (CONTEXT_FACTOR - 1) // 2)
    cx1 = min(W, cx0 + bw * CONTEXT_FACTOR)
    cy1 = min(H, cy0 + bh * CONTEXT_FACTOR)
    cx0, cy0 = max(0, cx1 - bw * CONTEXT_FACTOR), max(0, cy1 - bh * CONTEXT_FACTOR)
    ctx = img.crop((cx0, cy0, cx1, cy1))
    view = _fit(ctx, CONTEXT_MIN, VIEW_MAX)
    s = view.width / ctx.width
    d = ImageDraw.Draw(view)
    r = [(x0 - cx0) * s, (y0 - cy0) * s, (x1 - cx0) * s - 1, (y1 - cy0) * s - 1]
    t = max(3, round(view.width / 160))
    d.rectangle([r[0] - t - 1, r[1] - t - 1, r[2] + t + 1, r[3] + t + 1], outline=(255, 255, 255), width=1)
    d.rectangle([r[0] - t, r[1] - t, r[2] + t, r[3] + t], outline=OUTLINE, width=t)
    return view, _fit(crop, CROP_MIN, VIEW_MAX)


def make_overview(img: Image.Image, box: list[int]) -> Image.Image:
    """The whole screenshot, downscaled to OVERVIEW_MAX on its long side, with the box outlined."""
    img = img.convert("RGB")
    f = min(1.0, OVERVIEW_MAX / max(img.size))
    view = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))), Image.LANCZOS) if f < 1 else img.copy()
    x0, y0, x1, y1 = (v * f for v in box)
    t = max(2, round(view.width / 250))
    d = ImageDraw.Draw(view)
    d.rectangle([x0 - t - 1, y0 - t - 1, x1 + t, y1 + t], outline=(255, 255, 255), width=1)
    d.rectangle([x0 - t, y0 - t, x1 + t - 1, y1 + t - 1], outline=OUTLINE, width=t)
    return view


def face_image(material: str, face: str | None = None) -> Image.Image | None:
    """Flat face texture, nearest-neighbour to 128 px, transparency over grey. Default: the stored face."""
    if face is None:
        face = next((f["face"] for f in matlookup.index("all").faces if f["material"] == material), None)
        if face is None:
            return None
    path = settings.face_textures_dir / f"{face}.png"
    if not path.is_file():
        return None
    arr = matlookup._load_face(path).astype(np.uint8)
    img = Image.fromarray(arr, "RGBA").resize((128, 128), Image.NEAREST)
    bg = Image.new("RGBA", img.size, (128, 128, 128, 255))
    return Image.alpha_composite(bg, img).convert("RGB")


# ---------- parsing ----------

def to_material(raw: str) -> str | None:
    """Map a model-produced ID onto a valid material (block IDs map to their material)."""
    if not isinstance(raw, str):
        return None
    s = raw.strip().lower().removeprefix("minecraft:").replace(" ", "_").replace("-", "_")
    mats = set(shapes.materials())
    if s in mats:
        return s
    bid = assets.repair_id(s)
    if bid and shapes.material_of(bid):
        return shapes.material_of(bid)
    close = difflib.get_close_matches(s, sorted(mats), n=1, cutoff=0.85)
    return close[0] if close else None


def clean_materials(raw: list[dict], limit: int) -> list[dict]:
    out: list[dict] = []
    for item in raw or []:
        m = to_material(item.get("material", ""))
        if not m or any(o["material"] == m for o in out):
            continue
        try:
            c = min(1.0, max(0.0, float(item.get("confidence", 0))))
        except (TypeError, ValueError):
            c = 0.0
        out.append({"material": m, "confidence": c})
    out.sort(key=lambda o: -o["confidence"])
    return out[:limit]


def option_set(lookup_mats: list[str], model_mats: list[str], cap: int = MAX_OPTIONS,
               n_lookup: int = LOOKUP_K) -> list[str]:
    """Lookup top n_lookup + the model's 3 guesses, de-duplicated, capped (merged: top 10 + 3, cap 15, so nothing
    drops; with n options: top n-3 + 3, cap n)."""
    out: list[str] = []
    for m in lookup_mats[:n_lookup] + model_mats[:MODEL_GUESSES]:
        if m not in out:
            out.append(m)
    return out[:cap]


# ---------- calls ----------

@lru_cache(maxsize=1)
def shape_examples() -> tuple[dict, ...]:
    """Content blocks: one labelled example picture per shape, then the guidance sentence (cache breakpoint)."""
    out: list[dict] = [{"type": "text", "text": "Examples of each shape (one example block each; the materials vary in "
                                                "real screenshots):"}]
    for shape, block in SHAPE_EXAMPLES:
        pic = assets.reference_image(block, "render")
        if pic is None:
            raise ModelError(f"Shape example picture missing: {block}.png in BLOCK_RENDERS_DIR")
        out += [{"type": "text", "text": f"Example of shape '{shape}' ({block}):"}, image_block(pic)]
    out.append({"type": "text", "text": SHAPE_GUIDANCE, "cache_control": {"type": "ephemeral"}})
    return tuple(out)


async def palette_pass(client: ModelClient, img: Image.Image, model: str, effort: str | None = None
                       ) -> tuple[list[dict], ToolResult]:
    """One call per screenshot: up to 25 valid block IDs the build likely uses, each with where (cached on disk by
    request, so a screenshot is asked once). `img` must already carry the screenshot's lighting correction."""
    content = [{"type": "text", "text": "The screenshot:"}, image_block(img),
               {"type": "text", "text": "Which blocks does this build use?"}]
    res = await client.call_tool(system=SYSTEM_PALETTE, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_PALETTE, max_tokens=max_tokens_for(effort), model=model, effort=effort)
    out: list[dict] = []
    for b in res.data.get("blocks", []) or []:
        bid = assets.repair_id(str(b.get("block_id", "")))
        if bid and all(o["block_id"] != bid for o in out):
            out.append({"block_id": bid, "where": str(b.get("where", ""))[:60]})
    return out[:PALETTE_MAX], res


async def call1(client: ModelClient, view: Image.Image, crop: Image.Image, model: str,
                effort: str | None = None, examples: bool = True, overview: Image.Image | None = None,
                hint: str | None = None, sample: int = 0, mem: list[dict] | None = None) -> tuple[dict, ToolResult]:
    """`mem` = project-memory content blocks (app/memory.py), after the box's own images; None adds nothing."""
    content = [*(shape_examples() if examples else ()),
               *(({"type": "text", "text": "Whole screenshot (downscaled, block outlined in red):"},
                  image_block(overview)) if overview is not None else ()),
               {"type": "text", "text": "Context view (block outlined in red):"}, image_block(view),
               {"type": "text", "text": "Close-up of the boxed area:"}, image_block(crop),
               *(({"type": "text", "text": hint},) if hint else ()),
               *(mem or ()),
               {"type": "text", "text": "What shape is the outlined block, and what material is it made of?"}]
    res = await client.call_tool(system=_system_call1(), messages=[{"role": "user", "content": content}],
                                 tool=TOOL_CALL1, max_tokens=max_tokens_for(effort), model=model, effort=effort,
                                 sample=sample)
    d = res.data
    shape = d.get("shape") if d.get("shape") in shapes.SHAPES else "other"
    try:
        sc = min(1.0, max(0.0, float(d.get("shape_confidence", 0))))
    except (TypeError, ValueError):
        sc = 0.0
    return {"shape": shape, "shape_confidence": sc,
            "materials": clean_materials(d.get("materials", []), MODEL_GUESSES),
            "reason": str(d.get("reason", ""))[:300]}, res


async def call2(client: ModelClient, crop: Image.Image, options: list[str], faces: dict[str, str | None],
                shape: str, model: str, effort: str | None = None, hint: str | None = None,
                sample: int = 0, mem: list[dict] | None = None) -> tuple[dict, ToolResult]:
    content: list[dict] = [{"type": "text", "text": "Block to identify (close-up):"}, image_block(crop),
                           {"type": "text", "text": (f"Its shape was judged to be '{shape}'; judge only the material. "
                                                     "Options, each with its flat texture then its block picture:")}]
    for m in sorted(options):   # alphabetical, so neither source's ranking biases the choice
        content.append({"type": "text", "text": f"Option: {m}"})
        tex = face_image(m, faces.get(m))
        if tex is not None:
            content.append(image_block(tex))
        ren = assets.reference_image(m, "render")
        if ren is not None:
            content.append(image_block(ren))
    if hint:
        content.append({"type": "text", "text": hint})
    if mem:
        content += mem
    content.append({"type": "text", "text": "Which material is the block made of? Choose from the options."})
    res = await client.call_tool(system=SYSTEM_CALL2, messages=[{"role": "user", "content": content}],
                                 tool=TOOL_CALL2, max_tokens=max_tokens_for(effort), model=model, effort=effort,
                                 sample=sample)
    return {"top3": clean_materials(res.data.get("top3", []), 3), "reason": str(res.data.get("reason", ""))[:300]}, res


# ---------- unsure ----------

def unsure_rule(method: str, model: str | None = None, votes: int = 1) -> dict:
    """The unsure rule for a method run with a given model: "<method>@<model>@votes" (votes > 1) or "<method>@<model>"
    if configured, else the method's."""
    if votes > 1 and f"{method}@{model}@votes" in settings.unsure_fg:
        return settings.unsure_fg[f"{method}@{model}@votes"]
    return settings.unsure_fg.get(f"{method}@{model}") or settings.unsure_fg[method]


def material_gap(top3: list[dict]) -> float:
    """Top material's confidence minus the second's (0 when missing)."""
    c = [(m.get("confidence") or 0.0) for m in top3[:2]]
    return c[0] - (c[1] if len(c) > 1 else 0.0) if c else 0.0


def unsure_reasons_real(rule: dict, material_conf: float | None, shape_conf: float | None, gap: float,
                        in_palette: bool | None = None, agreement: int | None = None, votes: int = 1,
                        compose_reason: str = "") -> list[str]:
    """PR #5 rule, tuned with leave-one-screenshot-out on the 27 real-build development boxes (eval/UNSURE_REAL.md):
    any enabled signal fires. A threshold of 0 / False = signal off."""
    out = [compose_reason] if compose_reason else []
    if rule["t_material"] and (material_conf or 0.0) < rule["t_material"]:
        out.append(f"low material confidence ({material_conf or 0:.2f} < {rule['t_material']})")
    if rule["t_shape"] and (shape_conf or 0.0) < rule["t_shape"]:
        out.append(f"low shape confidence ({shape_conf or 0:.2f} < {rule['t_shape']})")
    if rule["t_gap"] and gap < rule["t_gap"]:
        out.append(f"the top two materials are close (confidence gap {gap:.2f} < {rule['t_gap']})")
    if rule.get("palette") and in_palette is False:
        out.append("the material is not in this screenshot's palette")
    if rule.get("agree") and agreement is not None and votes > 1 and agreement < rule["agree"]:
        out.append(f"only {agreement} of {votes} runs agree" if agreement > 1 else f"the {votes} runs disagree")
    return out


def unsure_reasons(method: str, material_conf: float | None, shape_conf: float | None, lookup_top: str | None,
                   lookup_dist: float | None, model_top: str | None, compose_reason: str = "",
                   rule: dict | None = None) -> list[str]:
    """Why this answer is unsure (empty = sure). Per-method rule tuned on fixture 01 (eval/UNSURE.md)."""
    r = rule or settings.unsure_fg[method]
    out = []
    if compose_reason:
        out.append(compose_reason)
    if material_conf is None or material_conf < r["t_material"]:
        out.append(f"low material confidence ({material_conf or 0:.2f} < {r['t_material']})")
    if shape_conf is None or shape_conf < r["t_shape"]:
        out.append(f"low shape confidence ({shape_conf or 0:.2f} < {r['t_shape']})")
    if r["disagree"] and lookup_top and model_top and lookup_top != model_top:
        out.append(f"the texture lookup prefers {lookup_top}")
    if r.get("t_dist") is not None and lookup_dist is not None and lookup_dist > r["t_dist"]:
        out.append(f"no close texture match (lookup distance {lookup_dist:.3f} > {r['t_dist']})")
    return out


# ---------- pipeline ----------

def _fresh(res: ToolResult) -> float:
    return 0.0 if res.cached else res.cost_usd


def lookup_gap(lk: dict) -> float | None:
    """Distance gap between the lookup's top two materials (small = undecided)."""
    t = lk["top"]
    return t[1]["distance"] - t[0]["distance"] if len(t) >= 2 else None


def unsure_reasons_h(shape_conf: float | None, gap: float | None, compose_reason: str = "",
                     rule: dict | None = None, method: str = "H") -> list[str]:
    """H/H2 flag: low shape confidence, or the lookup's top two materials are close (tuned, eval/UNSURE.md)."""
    r = rule or settings.unsure_fg[method]
    out = [compose_reason] if compose_reason else []
    if shape_conf is None or shape_conf < r["t_shape"]:
        out.append(f"low shape confidence ({shape_conf or 0:.2f} < {r['t_shape']})")
    if gap is not None and gap < r["t_gap"]:
        out.append(f"the texture lookup's top two materials are close (gap {gap:.3f} < {r['t_gap']})")
    return out


def too_dark(m: fgmask.Mask) -> str:
    """Unsure reason when the box's block pixels are still darker than light.DARK_LUMA after correction."""
    y = light.block_luma(m)
    return f"too dark (block brightness {y:.0f} < {light.DARK_LUMA:g} after correction)" if y < light.DARK_LUMA else ""


def unsure_reasons_h3(shape_conf: float | None, gap: float | None, lookup_decided: bool, lookup_top: str | None,
                      model_top: str | None, material_conf: float | None, compose_reason: str = "",
                      rule: dict | None = None) -> list[str]:
    """H3 flag (tuned on fixture 01, eval/UNSURE_V4.md): low shape confidence; when the lookup decided, its top two
    materials are close; when call 2 decided, it disagrees with the lookup or its confidence is low."""
    r = rule or settings.unsure_fg["H3"]
    out = [compose_reason] if compose_reason else []
    if shape_conf is None or shape_conf < r["t_shape"]:
        out.append(f"low shape confidence ({shape_conf or 0:.2f} < {r['t_shape']})")
    if lookup_decided:
        if gap is not None and gap < r["t_gap"]:
            out.append(f"the texture lookup's top two materials are close (gap {gap:.3f} < {r['t_gap']})")
    else:
        if r["disagree"] and lookup_top and model_top and lookup_top != model_top:
            out.append(f"the texture lookup prefers {lookup_top}")
        if material_conf is None or material_conf < r["t_material"]:
            out.append(f"low material confidence ({material_conf or 0:.2f} < {r['t_material']})")
    return out


async def identify_box(client: ModelClient, img: Image.Image, box: list[int], method: str = "F",
                       effort: str | None = None, close: float | None = None,
                       correction: light.Correction | None = None, mask: bool = True,
                       examples: bool = True, rot: bool | None = None,
                       model: str | None = None, palette: list[dict] | None = None, context: bool = False,
                       n_options: int = N_OPTIONS, shape_filter: bool = False,
                       sample: int = 0, palette_signal: list[str] | None = None,
                       memory: list[pmemory.Confirmed] | None = None, memory_n: int = pmemory.N_EXAMPLES,
                       memory_wording: str = pmemory.DEFAULT_WORDING, memory_gate: float | None | str = "default"
                       ) -> tuple[dict, dict]:
    """Run method F, G, H or H2 on one box. Returns (result, {"cost": new spend, "usage": [...], ...}).
    `close` overrides H2's closeness threshold (the eval uses infinity on fixture 01 to tune it).
    `correction` (app/light.py) is applied to the image before the lookup and before any image goes to the model;
    it must have been computed from the whole screenshot. mask=False runs the PR #3 (unmasked) lookup.
    examples=False leaves out call 1's labelled shape examples (the PR #3 call 1). rot sets whether the pattern score
    tries rotations and mirror images (None = matlookup.PARAMS). `model` replaces the method's own model
    (MODELS[method]) in every call; the app passes settings.app_model.
    PR #5 options: `palette` (from palette_pass on the same corrected screenshot) is given to both calls as a hint;
    `context` adds the whole screenshot to call 1; `n_options` material options in call 2 (lookup top n-3 + the
    model's 3); `shape_filter` (matlookup); `sample` > 0 = another independent answer (votes); `palette_signal` =
    the screenshot's palette block IDs, used only by an unsure rule with "palette": true (never sent to the model).
    `memory` = the project's confirmed blocks (app/memory.py): up to memory_n nearest by colour are shown to both
    calls and their materials join call 2's options. Empty or None = the request is unchanged (cache still hits).
    `memory_gate` = the similarity gate's cut-off ("default" = app/memory.py GATE_DISTANCE, None = no gate): only
    confirmations at most this far in colour are used; none left = the request is unchanged."""
    model = model or MODELS[method]
    rule = unsure_rule(method, model)
    corr = correction or light.Correction()
    img = corr.apply(img)
    view, crop_up = make_views(img, box)
    tight = img.convert("RGB").crop(tuple(int(round(v)) for v in box))
    fg = fgmask.foreground(tight)
    dark = too_dark(fg)
    hint = palette_hint(palette) if palette else None
    overview = make_overview(img, box) if context else None
    mem, mem_ex, mem_opts, mem_nearest = None, [], [], None
    gate = pmemory.GATE_DISTANCE if memory_gate == "default" else memory_gate
    usable = []
    if memory:
        target = pmemory.colour_feature(tight)
        usable = pmemory.gated(memory, target, gate)
        mem_ex = pmemory.choose_examples(usable, target, n=memory_n)
        mem_opts = pmemory.option_materials(usable, target, n=memory_n)
        mem_nearest = pmemory.nearest_block(memory, target)
        mem = pmemory.content(mem_ex, memory_wording) if mem_ex else None
    c1, r1 = await call1(client, view, crop_up, model, effort, examples, overview=overview, hint=hint, sample=sample,
                         mem=mem)
    n_lookup = LOOKUP_K if n_options == N_OPTIONS else n_options - MODEL_GUESSES
    lk = matlookup.lookup_materials(tight, k=max(LOOKUP_K, n_lookup), shape=c1["shape"], mask=mask,
                                    params=None if rot is None else {"dihedral": rot}, shape_filter=shape_filter)
    lk_mats = [x["material"] for x in lk["top"]]
    if not lk_mats:
        raise ModelError("The texture lookup returned no material.")
    faces = {x["material"]: x["face"] for x in lk["top"]}
    gap = lookup_gap(lk)
    calls, r2, c2 = [r1], None, None
    lookup_decides = method == "H3" and c1["shape"] in shapes.FULL and fg.fill >= H3_FILL
    if method in ("F", "G") or (method == "H3" and not lookup_decides):
        options = option_set(lk_mats, [m["material"] for m in c1["materials"]],
                             cap=MAX_OPTIONS if n_options == N_OPTIONS else n_options, n_lookup=n_lookup)
        options += [m for m in mem_opts if m not in options]   # confirmed materials: added beyond the cap
        c2, r2 = await call2(client, crop_up, options, faces, c1["shape"], model, effort, hint=hint, sample=sample,
                             mem=mem)
    elif method == "H3":
        options = lk_mats[:H2_OPTIONS]
    else:
        options = lk_mats[:H2_OPTIONS]
        threshold = settings.h2_close if close is None else close
        if method == "H2" and gap is not None and gap < threshold:
            c2, r2 = await call2(client, crop_up, options, faces, c1["shape"], model, effort, hint=hint, sample=sample)
    if r2 is not None:
        calls.append(r2)
        if not c2["top3"]:
            raise ModelError("The material call returned no valid material.")
        materials_top3, reason_material = c2["top3"], c2["reason"]
    else:   # H, H2 with a clear lookup winner, or H3 on a full cube: the lookup decides
        materials_top3 = [{"material": x["material"], "confidence": None, "distance": x["distance"]} for x in lk["top"][:3]]
        reason_material = (f"Texture lookup: best match {lk_mats[0]} (distance {lk['top'][0]['distance']:.3f}"
                           + (f", next {lk_mats[1]} at +{gap:.3f}" if gap is not None else "") + "); no material call.")
    mat = materials_top3[0]["material"]
    comp = shapes.compose(mat, c1["shape"])
    lk_entry = next((x for x in lk["top"] if x["material"] == mat), None)
    if rule.get("kind") == "real":
        pal_mats = {shapes.material_of(b) for b in (palette_signal or [])}
        reasons = unsure_reasons_real(rule, materials_top3[0]["confidence"], c1["shape_confidence"],
                                      material_gap(materials_top3), (mat in pal_mats) if palette_signal else None,
                                      compose_reason=comp["reason"])
        dark = ""   # the real-build rule was tuned without the too-dark flag
    elif method in ("F", "G"):
        reasons = unsure_reasons(method, materials_top3[0]["confidence"], c1["shape_confidence"], lk_mats[0],
                                 lk["top"][0]["distance"], mat, comp["reason"], rule=rule)
    elif method == "H3":
        reasons = unsure_reasons_h3(c1["shape_confidence"], gap, r2 is None, lk_mats[0], mat,
                                    materials_top3[0]["confidence"], comp["reason"], rule=rule)
    else:
        reasons = unsure_reasons_h(c1["shape_confidence"], gap, comp["reason"], rule=rule, method=method)
    if dark:
        reasons.append(dark)
    result = {
        "method": method, "model": model,
        "block_id": comp["block_id"], "exact": comp["exact"],
        "material": mat, "materials_top3": materials_top3, "material_call": r2 is not None,
        "shape": c1["shape"], "shape_confidence": c1["shape_confidence"],
        "reason_shape": c1["reason"], "reason_material": reason_material,
        "model_guesses": c1["materials"], "options": sorted(options), "lookup_gap": gap,
        "lookup": lk, "matched_face": lk_entry["face_label"] if lk_entry else None,
        "unsure": bool(reasons), "unsure_reasons": reasons,
        "in_palette": (mat in {shapes.material_of(b) for b in palette_signal}) if palette_signal else None,
        "correction": corr.to_json(), "block_luma": round(light.block_luma(fg), 2), "mask_fill": round(fg.fill, 3),
        "memory": {"examples": [c.block_id for c in mem_ex], "confirmed_materials": mem_opts,
                   "nearest_confirmed": mem_nearest, "gate": gate, "gated_out": len(memory) - len(usable),
                   "example_sources": [c.source for c in mem_ex],
                   "examples_other_build": [c.block_id for c in mem_ex if c.other_build]} if memory else None,
    }
    return result, {"cost": sum(_fresh(r) for r in calls), "usage": [r.usage for r in calls],
                    "cost_at_call": sum(r.cost_usd for r in calls), "cached": all(r.cached for r in calls)}


# ---------- votes ----------

def _majority(values: list, same=lambda a, b: a == b):
    """The value most runs gave (ties and all-different: the first run's)."""
    best, best_n = values[0], 0
    for v in values:
        n = sum(same(v, w) for w in values)
        if n > best_n:
            best, best_n = v, n
    return best


def vote(results: list[dict], rule: dict | None = None) -> dict:
    """Majority material and majority shape over independent runs of the same box; final block = their compose().
    Agreement = how many runs gave both the voted material and the voted shape (block_agreement: how many gave
    exactly the final block ID). Material top 3 = mean confidence over the runs (a run that did not list a material
    counts 0), the voted material first. rule {"kind": "agreement"} (the user's rule for the PR #5 default): unsure
    exactly when not every run agrees on both material and shape."""
    n = len(results)
    mat = _majority([r["material"] for r in results])
    shape = _majority([r["shape"] for r in results])
    comp = shapes.compose(mat, shape)
    agree = sum(r["material"] == mat and r["shape"] == shape for r in results)
    block_agree = sum(r["block_id"] == comp["block_id"] for r in results)
    conf: dict[str, float] = {}
    for r in results:
        for m in r["materials_top3"]:
            conf[m["material"]] = conf.get(m["material"], 0.0) + (m.get("confidence") or 0.0) / n
    top = sorted(conf, key=lambda m: (m != mat, -conf[m]))[:3]
    sc = [r["shape_confidence"] for r in results if r["shape"] == shape]
    out = {**results[0], "block_id": comp["block_id"], "exact": comp["exact"], "material": mat, "shape": shape,
           "materials_top3": [{"material": m, "confidence": round(conf[m], 4), "distance": None} for m in top],
           "shape_confidence": sum(sc) / len(sc), "votes": n, "agreement": agree, "block_agreement": block_agree,
           "runs": [{"block_id": r["block_id"], "material": r["material"], "shape": r["shape"]} for r in results]}
    if rule and rule.get("kind") == "agreement":
        reasons = [] if agree == n else [
            f"only {agree} of {n} runs agree on material and shape" if agree > 1
            else f"the {n} runs disagree on material or shape"]
    elif rule and rule.get("kind") == "real":
        reasons = unsure_reasons_real(rule, out["materials_top3"][0]["confidence"], out["shape_confidence"],
                                      material_gap(out["materials_top3"]), results[0].get("in_palette"), agree, n,
                                      comp["reason"])
    else:
        reasons = [x for x in results[0]["unsure_reasons"] if not x.startswith("no ")] + (
            [comp["reason"]] if comp["reason"] else [])
        if agree < n:
            reasons.append(f"only {agree} of {n} runs agree" if agree > 1 else f"the {n} runs disagree")
    out["unsure_reasons"], out["unsure"] = reasons, bool(reasons)
    return out


async def identify_box_voted(client: ModelClient, img: Image.Image, box: list[int], method: str = "F",
                             votes: int = 1, **kw) -> tuple[dict, dict]:
    """identify_box `votes` times (sample 0..votes-1: same request, independent answers) and vote. votes=1 is
    identify_box unchanged."""
    first = await identify_box(client, img, box, method, sample=0, **kw)
    if votes <= 1:
        return first
    import asyncio
    rest = await asyncio.gather(*(identify_box(client, img, box, method, sample=i, **kw) for i in range(1, votes)))
    runs = [first, *rest]
    res = vote([r for r, _ in runs], unsure_rule(method, kw.get("model") or MODELS[method], votes))
    cost = {"cost": sum(c["cost"] for _, c in runs), "usage": [u for _, c in runs for u in c["usage"]],
            "cost_at_call": sum(c["cost_at_call"] for _, c in runs), "cached": all(c["cached"] for _, c in runs)}
    return res, cost

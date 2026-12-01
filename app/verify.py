"""Step 2: verify one region against reference pictures of its candidates and look-alikes."""
from __future__ import annotations

import asyncio

from PIL import Image

from app import assets, lookup
from app.client import BudgetExceeded, ModelClient, ModelError, ToolResult, image_block
from app.config import settings
from app.regions import find_regions

SYSTEM = [{"type": "text", "text": (
    "You verify Minecraft block identifications. You get a crop of a screenshot showing one "
    "block type, and a list of option block IDs (sometimes with a labelled reference picture "
    "of each). Compare texture pattern, colour and shape carefully; many blocks differ only "
    "in small details. Report the 3 most likely block IDs with a 0-1 confidence each "
    "(they need not sum to 1) and one sentence on why the top choice fits."
)}]

TOOL = {
    "name": "report_identification",
    "description": "Report the top 3 block IDs for the region with confidences and a reason.",
    "input_schema": {
        "type": "object",
        "properties": {
            "top3": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "block_id": {"type": "string"},
                        "confidence": {"type": "number"},
                    },
                    "required": ["block_id", "confidence"],
                    "additionalProperties": False,
                },
                "description": "Exactly 3 entries, most likely first.",
            },
            "reason": {"type": "string", "description": "One sentence."},
        },
        "required": ["top3", "reason"],
        "additionalProperties": False,
    },
}

MIN_CROP_SIDE = 128


def crop_box(img: Image.Image, box: list[float]) -> Image.Image:
    """Crop a 0-1 box at the screenshot's own resolution."""
    W, H = img.size
    x0, y0, x1, y1 = box
    return img.convert("RGB").crop((int(x0 * W), int(y0 * H), max(int(x1 * W), int(x0 * W) + 1),
                                     max(int(y1 * H), int(y0 * H) + 1)))


def upscale_small(crop: Image.Image) -> Image.Image:
    """Upscale tiny crops with nearest-neighbour for the model (pixel art stays sharp)."""
    s = min(crop.size)
    if s < MIN_CROP_SIDE:
        f = MIN_CROP_SIDE / s
        crop = crop.resize((round(crop.width * f), round(crop.height * f)), Image.NEAREST)
    return crop


def crop_region(img: Image.Image, box: list[float]) -> Image.Image:
    return upscale_small(crop_box(img, box))


def build_content(crop: Image.Image, options: list[str], mode: str) -> list[dict]:
    content: list[dict] = [{"type": "text", "text": "Region to identify:"}, image_block(crop)]
    if mode in ("render", "texture"):
        kind = "3D block picture" if mode == "render" else "flat block texture"
        content.append({"type": "text", "text": f"Options, each with a reference {kind}:"})
        for bid in options:
            ref = assets.reference_image(bid, mode)
            content.append({"type": "text", "text": f"Option: {bid}"})
            if ref is not None:
                content.append(image_block(ref))
    else:
        content.append({"type": "text", "text": "Options: " + ", ".join(options)})
    content.append({"type": "text", "text": (
        "Which block is shown in the region? Pick from the options when one matches. Name a "
        "different valid Minecraft block ID only if none of the options match.")})
    return content


def clean_top3(raw: list[dict]) -> list[dict]:
    out: list[dict] = []
    for item in raw or []:
        bid = assets.repair_id(item.get("block_id", ""))
        if not bid or any(o["block_id"] == bid for o in out):
            continue
        try:
            conf = min(1.0, max(0.0, float(item.get("confidence", 0))))
        except (TypeError, ValueError):
            conf = 0.0
        out.append({"block_id": bid, "confidence": conf})
    out.sort(key=lambda o: -o["confidence"])
    return out[:3]


LOOKUP_CANDIDATES = 10
MODEL_CANDIDATES = 3
MAX_CANDIDATES = 12


def candidate_set(lookup_ids: list[str], model_ids: list[str], n_lookup: int = LOOKUP_CANDIDATES,
                  n_model: int = MODEL_CANDIDATES, cap: int = MAX_CANDIDATES) -> list[str]:
    """Texture-lookup top n_lookup plus the model's own top n_model guesses, de-duplicated, capped.
    Over the cap, the lowest-ranked lookup entries are dropped first, so the model's guesses always stay."""
    lk = [b for b in lookup_ids[:n_lookup] if assets.is_valid(b)]
    md = [b for b in model_ids[:n_model] if assets.is_valid(b)]
    out: list[str] = []
    for b in lk + md:
        if b not in out:
            out.append(b)
    while len(out) > cap:
        drop = next(b for b in reversed(out) if b not in md)
        out.remove(drop)
    return out


async def verify_region(client: ModelClient, crop: Image.Image, candidates: list[str], mode: str,
                        options: list[str] | None = None) -> tuple[dict, ToolResult]:
    """Step 2. `options` given = show exactly those; otherwise the v1 set (candidates + look-alikes)."""
    # Options are shown alphabetically so the ordering of either source does not bias step 2.
    options = sorted(options if options is not None else assets.select_references(candidates))
    res = await client.call_tool(
        system=SYSTEM,
        messages=[{"role": "user", "content": build_content(crop, options, mode)}],
        tool=TOOL,
        max_tokens=1024,
    )
    return {"top3": clean_top3(res.data.get("top3", [])),
            "reason": str(res.data.get("reason", ""))[:300],
            "options": options}, res


V1_UNSURE_THRESHOLD = 0.6  # the first run's untuned threshold, kept so A-C stay comparable


def is_unsure(step1_top: str | None, top3: list[dict], threshold: float | None = None) -> bool:
    """v1 rule: low confidence, or step 1 and step 2 disagree on the top block."""
    threshold = V1_UNSURE_THRESHOLD if threshold is None else threshold
    if not top3:
        return True
    return top3[0]["confidence"] < threshold or step1_top != top3[0]["block_id"]


def is_unsure_lookup(top3: list[dict], lookup_top: tuple[str, float] | None,
                     conf_threshold: float | None = None, dist_threshold: float | None = None) -> bool:
    """Condition E's rule: low confidence, or the best texture match is far, or the lookup's top match
    and the model's top match have different flat textures. Thresholds tuned on fixture 01."""
    tc = settings.unsure_threshold if conf_threshold is None else conf_threshold
    td = settings.lookup_distance_threshold if dist_threshold is None else dist_threshold
    if not top3 or lookup_top is None:
        return True
    lk_id, lk_dist = lookup_top
    return (top3[0]["confidence"] < tc or lk_dist > td
            or not lookup.same_texture(lk_id, top3[0]["block_id"]))


def _fresh_cost(res: ToolResult) -> float:
    return 0.0 if res.cached else res.cost_usd


async def identify_crop(client: ModelClient, crop: Image.Image, model_guesses: list[str] | None = None,
                        method: str | None = None) -> tuple[dict, float]:
    """Identify one crop with the app's method. Returns (result, cost of new API calls).

    E: texture lookup top 10 + Haiku's own top 3 (a step-1-style call on the crop, unless
       `model_guesses` already holds them), then Haiku chooses with 128x128 pictures.
    D: texture lookup only, no API call."""
    method = (method or settings.app_method).upper()
    crop = crop.convert("RGB")
    top = lookup.lookup(crop, k=LOOKUP_CANDIDATES)
    out = {"method": method, "lookup_top": [{"block_id": b, "distance": round(d, 3)} for b, d in top]}
    if method == "D":
        out.update(
            top3=[{"block_id": b, "confidence": None, "distance": round(d, 3)} for b, d in top[:3]],
            reason=f"Nearest flat texture by colour histogram (distance {top[0][1]:.0f}); no model call.",
            unsure=top[0][1] > settings.lookup_distance_threshold_d, options=[], model_guesses=[])
        return out, 0.0
    cost = 0.0
    model_crop = upscale_small(crop)
    if model_guesses is None:
        regions, _, s1 = await find_regions(client, model_crop, single_block=True)
        cost += _fresh_cost(s1)
        best = max(regions, key=lambda r: r["confidence"]) if regions else None
        model_guesses = best["candidates"] if best else []
    options = candidate_set([b for b, _ in top], model_guesses)
    v, res = await verify_region(client, model_crop, model_guesses, "render", options=options)
    cost += _fresh_cost(res)
    out.update(top3=v["top3"], reason=v["reason"], options=v["options"], model_guesses=model_guesses[:MODEL_CANDIDATES],
               unsure=is_unsure_lookup(v["top3"], top[0] if top else None))
    return out, cost


async def analyze(client: ModelClient, img: Image.Image, method: str | None = None) -> dict:
    """"Suggest regions": step 1 finds boxes on the whole screenshot, then every box is identified with
    the app's method. Each box's step-1 candidates serve as Haiku's own top 3 guesses."""
    method = (method or settings.app_method).upper()
    regions, dropped, step1 = await find_regions(client, img)

    async def one(r):
        if method in ("F", "G"):   # material + shape on the region's box in the full screenshot
            from app import pipeline
            W, H = img.size
            b = [r["box"][0] * W, r["box"][1] * H, r["box"][2] * W, r["box"][3] * H]
            res, c = await pipeline.identify_box(client, img, b, pipeline.MODELS[method])
            return res, c["cost"]
        return await identify_crop(client, crop_box(img, r["box"]), r["candidates"], method)

    results = await asyncio.gather(*(one(r) for r in regions), return_exceptions=True)
    cost = _fresh_cost(step1)
    out_regions, errors = [], []
    for i, (r, res) in enumerate(zip(regions, results)):
        if isinstance(res, BudgetExceeded):
            raise res
        if isinstance(res, Exception):
            errors.append(f"region {i}: {res}")
            continue
        ident, c = res
        cost += c
        out_regions.append({"id": i, "box": r["box"], "description": r["description"],
                            "step1_candidates": r["candidates"], "step1_confidence": r["confidence"], **ident})
    if regions and not out_regions:
        raise ModelError("Every region failed verification: " + "; ".join(errors[:3]))
    return {"width": img.width, "height": img.height, "method": method, "regions": out_regions,
            "dropped_regions": dropped, "errors": errors, "new_cost_usd": round(cost, 6)}

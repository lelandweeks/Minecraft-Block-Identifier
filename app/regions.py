"""Step 1: find regions of distinct block types in a screenshot (one call per image)."""
from __future__ import annotations

from PIL import Image

from app import assets
from app.client import ModelClient, ToolResult, image_block

MAX_CANDIDATES = 5
MAX_REGIONS = 60

INSTRUCTIONS = """You identify Minecraft blocks in screenshots.

Find the regions of the image that show placed blocks. Return ONE region per visibly
distinct block type per surface (a wall, floor, roof, etc.), not one region per placed
block: a floor made of 30 oak planks is one region. Different block types side by side
on the same surface are separate regions, even when they are mixed together.

Each box must contain mostly the one block type it names. Never draw one box around a
mix of different block types. If a block type appears in several separate patches on the
same surface, box its largest patch (it can be as small as one block). Cover every
surface you can see, including the ground and structures at the edges of the image.

For each region give:
- a tight box in 0-1 image coordinates (x0,y0 = top-left, x1,y1 = bottom-right; x is across, y is down)
- a short plain description of what you see
- up to 5 candidate block IDs, most likely first, chosen ONLY from the valid ID list below
- your confidence 0-1 that the first candidate is correct

Ignore the sky, UI/HUD, items in hand, mobs and entities. Use only IDs from the list."""

TOOL = {
    "name": "report_regions",
    "description": "Report every region of a distinct block type found in the image.",
    "input_schema": {
        "type": "object",
        "properties": {
            "regions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "x0": {"type": "number"},
                        "y0": {"type": "number"},
                        "x1": {"type": "number"},
                        "y1": {"type": "number"},
                        "description": {"type": "string"},
                        "candidates": {"type": "array", "items": {"type": "string"},
                                       "description": "Up to 5 valid block IDs, most likely first."},
                        "confidence": {"type": "number", "description": "0-1 confidence in the first candidate."},
                    },
                    "required": ["x0", "y0", "x1", "y1", "description", "candidates", "confidence"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["regions"],
        "additionalProperties": False,
    },
}


def system_blocks() -> list[dict]:
    """Instructions + the valid ID list. The ID list is cached (it is identical on every call)."""
    id_list = "VALID BLOCK IDS (" + str(len(assets.block_ids())) + "):\n" + "\n".join(assets.block_ids())
    return [
        {"type": "text", "text": INSTRUCTIONS},
        {"type": "text", "text": id_list, "cache_control": {"type": "ephemeral"}},
    ]


def _clamp01(v) -> float:
    try:
        return min(1.0, max(0.0, float(v)))
    except (TypeError, ValueError):
        return 0.0


def clean_regions(raw: list[dict]) -> tuple[list[dict], int]:
    """Validate boxes and IDs. Returns (regions, number dropped)."""
    out, dropped = [], 0
    for r in raw or []:
        x0, x1 = sorted((_clamp01(r.get("x0")), _clamp01(r.get("x1"))))
        y0, y1 = sorted((_clamp01(r.get("y0")), _clamp01(r.get("y1"))))
        cands = assets.clean_ids(r.get("candidates", []), MAX_CANDIDATES)
        if not cands or x1 - x0 < 0.005 or y1 - y0 < 0.005:
            dropped += 1
            continue
        out.append({
            "box": [x0, y0, x1, y1],
            "description": str(r.get("description", ""))[:200],
            "candidates": cands,
            "confidence": _clamp01(r.get("confidence")),
        })
        if len(out) >= MAX_REGIONS:
            break
    return out, dropped


async def find_regions(client: ModelClient, img: Image.Image, single_block: bool = False
                       ) -> tuple[list[dict], int, ToolResult]:
    """Run step 1. single_block=True is the eval variant: the image is one block tile."""
    text = ("This image is a crop of a single block face. Return exactly one region covering it."
            if single_block else "Find the block regions in this screenshot.")
    res = await client.call_tool(
        system=system_blocks(),
        messages=[{"role": "user", "content": [image_block(img), {"type": "text", "text": text}]}],
        tool=TOOL,
        max_tokens=8000,
    )
    regions, dropped = clean_regions(res.data.get("regions", []))
    return regions, dropped, res

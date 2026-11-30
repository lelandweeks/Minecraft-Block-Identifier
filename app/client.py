"""Model client: forced tool output, retry on rate limits, disk cache, spend tracking."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import random
import time
from dataclasses import dataclass
from pathlib import Path

import anthropic
from PIL import Image

from app.config import Settings, settings

# Claude Haiku 5.5 prices, USD per token, prompts <= 100k tokens
# (platform.claude.com/docs/en/about-claude/pricing, checked 2026-11-30).
PRICE_INPUT = 0.10 / 1e6
PRICE_CACHE_WRITE = 0.125 / 1e6  # 5-minute cache write
PRICE_CACHE_READ = 0.01 / 1e6
PRICE_OUTPUT = 0.50 / 1e6
LONG_PROMPT_TOKENS = 100_000  # every rate is 5x above this
LONG_PROMPT_MULTIPLIER = 5.0
MAX_PROMPT_ESTIMATE = 90_000  # refuse to send anything estimated near the 100k line

MAX_IMAGE_SIDE = 1568


class BudgetExceeded(RuntimeError):
    pass


class ModelError(RuntimeError):
    pass


# ---------- images ----------

def prepare_image(img: Image.Image) -> Image.Image:
    """RGB, long side capped so token cost is predictable."""
    img = img.convert("RGB")
    w, h = img.size
    scale = MAX_IMAGE_SIDE / max(w, h)
    if scale < 1:
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    return img


def image_block(img: Image.Image) -> dict:
    buf = io.BytesIO()
    prepare_image(img).save(buf, format="PNG")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png",
                   "data": base64.standard_b64encode(buf.getvalue()).decode()},
    }


def _estimate_tokens(payload: dict) -> int:
    """Conservative pre-send estimate: ~3 chars/token for text, w*h/750 per image."""
    total = 0

    def walk(node):
        nonlocal total
        if isinstance(node, dict):
            if node.get("type") == "image":
                data = base64.b64decode(node["source"]["data"])
                w, h = Image.open(io.BytesIO(data)).size
                total += int(w * h / 750) + 100
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            total += len(node) // 3 + 1

    walk({k: v for k, v in payload.items() if k != "model"})
    return total


# ---------- spend ----------

def usage_cost(u: dict) -> float:
    prompt = u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]
    mult = LONG_PROMPT_MULTIPLIER if prompt > LONG_PROMPT_TOKENS else 1.0
    return mult * (
        u["input_tokens"] * PRICE_INPUT
        + u["cache_creation_input_tokens"] * PRICE_CACHE_WRITE
        + u["cache_read_input_tokens"] * PRICE_CACHE_READ
        + u["output_tokens"] * PRICE_OUTPUT
    )


class SpendTracker:
    """Running total in cache/spend.json (re-read on each update so separate processes add up)."""

    FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

    def __init__(self, path: Path, ceiling: float):
        self.path = path
        self.ceiling = ceiling
        self._lock = asyncio.Lock()

    def read(self) -> dict:
        if self.path.is_file():
            return json.loads(self.path.read_text())
        return {"total_usd": 0.0, "calls": 0, **{f: 0 for f in self.FIELDS}}

    def check(self) -> None:
        total = self.read()["total_usd"]
        if total >= self.ceiling:
            raise BudgetExceeded(
                f"Spend ceiling reached: ${total:.4f} >= ${self.ceiling:.2f}. All API calls stopped."
            )

    async def add(self, usage: dict, cost: float) -> None:
        async with self._lock:
            data = self.read()
            data["total_usd"] = data["total_usd"] + cost
            data["calls"] += 1
            for f in self.FIELDS:
                data[f] += usage[f]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(self.path)

    def summary(self) -> str:
        d = self.read()
        return (f"[spend] total ${d['total_usd']:.4f} over {d['calls']} API calls "
                f"(in {d['input_tokens']:,}, out {d['output_tokens']:,}, "
                f"cache write {d['cache_creation_input_tokens']:,}, cache read {d['cache_read_input_tokens']:,})")


# ---------- client ----------

@dataclass
class ToolResult:
    data: dict
    usage: dict
    cost_usd: float  # what this call cost when it was made (0 is never assumed for cache hits)
    cached: bool


class ModelClient:
    def __init__(self, cfg: Settings = settings):
        self.cfg = cfg
        self.client = anthropic.AsyncAnthropic(api_key=Settings.api_key(), max_retries=0, timeout=120)
        self.sem = asyncio.Semaphore(cfg.max_concurrency)
        self.cache_dir = cfg.cache_dir / "responses"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.spend = SpendTracker(cfg.cache_dir / "spend.json", cfg.spend_ceiling_usd)

    async def call_tool(self, *, system: list[dict], messages: list[dict], tool: dict,
                        max_tokens: int = 2048) -> ToolResult:
        """Force a call to `tool` and return its parsed input. Cached on disk by request hash."""
        tool = {**tool, "strict": True}
        payload = {
            "model": self.cfg.model_id,
            "max_tokens": max_tokens,
            "system": system,
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool["name"]},
            "messages": messages,
        }
        # Key = hash of image bytes + prompt + model (the whole request body).
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        path = self.cache_dir / f"{key}.json"
        if path.is_file():
            hit = json.loads(path.read_text())
            return ToolResult(hit["data"], hit["usage"], hit["cost_usd"], cached=True)

        est = _estimate_tokens(payload)
        if est > MAX_PROMPT_ESTIMATE:
            raise ModelError(f"Prompt estimated at {est:,} tokens; refusing to send (limit 100,000).")

        async with self.sem:
            self.spend.check()
            resp = await self._create_with_retry(payload)

        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens or 0,
            "output_tokens": u.output_tokens or 0,
            "cache_creation_input_tokens": u.cache_creation_input_tokens or 0,
            "cache_read_input_tokens": u.cache_read_input_tokens or 0,
        }
        cost = usage_cost(usage)
        await self.spend.add(usage, cost)

        if resp.stop_reason == "refusal":
            raise ModelError("The model declined this request (stop_reason=refusal).")
        if resp.stop_reason == "max_tokens":
            raise ModelError("The model ran out of output tokens before finishing the tool call.")
        block = next((b for b in resp.content if b.type == "tool_use" and b.name == tool["name"]), None)
        if block is None:
            raise ModelError(f"No {tool['name']} tool call in the response (stop_reason={resp.stop_reason}).")
        data = block.input if isinstance(block.input, dict) else json.loads(block.input)

        path.write_text(json.dumps({"data": data, "usage": usage, "cost_usd": cost,
                                    "model": self.cfg.model_id, "created": time.time()}))
        return ToolResult(data, usage, cost, cached=False)

    async def _create_with_retry(self, payload: dict, attempts: int = 6):
        delay = 2.0
        for attempt in range(1, attempts + 1):
            try:
                return await self.client.messages.create(**payload)
            except anthropic.RateLimitError as e:
                if attempt == attempts:
                    raise ModelError("Rate limited too many times; giving up.") from e
                wait = float(e.response.headers.get("retry-after", delay))
            except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
                if attempt == attempts:
                    raise ModelError(f"API unavailable after {attempts} tries: {e}") from e
                wait = delay
            except anthropic.APIStatusError as e:
                if e.status_code == 529 and attempt < attempts:  # overloaded
                    wait = delay
                else:
                    raise ModelError(f"API error {e.status_code}: {e.message}") from e
            await asyncio.sleep(wait + random.uniform(0, 1))
            delay = min(delay * 2, 60)
        raise ModelError("unreachable")

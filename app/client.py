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

# USD per million tokens: (input, 5-minute cache write, cache read, output).
# platform.claude.com/docs/en/about-claude/pricing, checked 2026-11-30.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),   # prompts <= 100k tokens; every rate x5 above
    "claude-sonnet-5-5": (2.00, 2.50, 0.10, 10.00),  # no long-prompt surcharge
    # Checked 2026-12-01 (Claude API docs, models overview): Opus 5.5 is $4 / $20, cache reads $0.20, 5-minute
    # cache writes 1.25x input; same 1M context at one price.
    "claude-opus-5-5": (4.00, 5.00, 0.20, 20.00),
    # Checked 2026-12-01 (Claude API docs, models overview): Fable 5.2 is $8 / $40, cache reads $0.20, 5-minute
    # cache writes $10; 1M context; thinking always on, forced tool_choice rejected.
    "claude-fable-5-2": (8.00, 10.00, 0.20, 40.00),
}
LONG_PROMPT_TOKENS = 100_000
LONG_PROMPT_MULTIPLIER = {"claude-haiku-5-5": 5.0}
# Models that reject a forced tool_choice ({"type": "tool"}) with a 400: they get tool_choice "auto",
# strict: true and an instruction to call the tool; a reply without the tool call is an error.
NO_FORCED_TOOL = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"}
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

def usage_cost(u: dict, model: str = "claude-haiku-5-5") -> float:
    if model not in PRICES:
        raise ModelError(f"No price on record for {model}; add it to PRICES before calling it.")
    p_in, p_cw, p_cr, p_out = (x / 1e6 for x in PRICES[model])
    prompt = u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]
    mult = LONG_PROMPT_MULTIPLIER.get(model, 1.0) if prompt > LONG_PROMPT_TOKENS else 1.0
    return mult * (u["input_tokens"] * p_in + u["cache_creation_input_tokens"] * p_cw
                   + u["cache_read_input_tokens"] * p_cr + u["output_tokens"] * p_out)


class SpendTracker:
    """Running total in a ledger file (cache/spend_key2.json for evals, re-read on each update so separate processes add up), with a
    per-model split under "by_model". Ceilings: `ceiling` on the all-time total, `model_ceilings` on a
    model's all-time spend."""

    FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

    def __init__(self, path: Path, ceiling: float, model_ceilings: dict[str, float] | None = None):
        self.path = path
        self.ceiling = ceiling
        self.model_ceilings = model_ceilings or {}
        self._lock = asyncio.Lock()

    def read(self) -> dict:
        if self.path.is_file():
            data = json.loads(self.path.read_text())
        else:
            data = {"total_usd": 0.0, "calls": 0, **{f: 0 for f in self.FIELDS}}
        if "by_model" not in data:
            # Every call before the per-model split was Claude Haiku 5.5 (PRs #1 and #2 used no other model).
            data["by_model"] = {"claude-haiku-5-5": {"usd": data["total_usd"], "calls": data["calls"],
                                                     **{f: data[f] for f in self.FIELDS}}} if data["calls"] else {}
        return data

    def model_usd(self, model: str) -> float:
        return self.read()["by_model"].get(model, {}).get("usd", 0.0)

    def check(self, model: str | None = None) -> None:
        data = self.read()
        total = data["total_usd"]
        if total >= self.ceiling:
            raise BudgetExceeded(
                f"Spend ceiling reached: ${total:.4f} >= ${self.ceiling:.2f}. All API calls stopped."
            )
        if model in self.model_ceilings:
            m = data["by_model"].get(model, {}).get("usd", 0.0)
            if m >= self.model_ceilings[model]:
                raise BudgetExceeded(f"{model} spend ceiling reached: ${m:.4f} >= ${self.model_ceilings[model]:.2f}.")

    async def add(self, usage: dict, cost: float, model: str = "claude-haiku-5-5") -> None:
        async with self._lock:
            data = self.read()
            data["total_usd"] = data["total_usd"] + cost
            data["calls"] += 1
            for f in self.FIELDS:
                data[f] += usage[f]
            m = data["by_model"].setdefault(model, {"usd": 0.0, "calls": 0, **{f: 0 for f in self.FIELDS}})
            m["usd"] += cost
            m["calls"] += 1
            for f in self.FIELDS:
                m[f] += usage[f]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(self.path)

    def summary(self) -> str:
        d = self.read()
        split = ", ".join(f"{k} ${v['usd']:.4f}" for k, v in d["by_model"].items())
        return (f"[spend] total ${d['total_usd']:.4f} ({split}) over {d['calls']} API calls "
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
    def __init__(self, cfg: Settings = settings, ledger: str = "eval"):
        """ledger "eval" = cfg.spend_ledger with cfg.spend_ceiling_usd; "app" = cfg.app_ledger with
        cfg.app_ceiling_usd (the web app's own ledger and cap)."""
        self.cfg = cfg
        self.client = anthropic.AsyncAnthropic(api_key=Settings.api_key(), max_retries=0, timeout=120)
        self.sem = asyncio.Semaphore(cfg.max_concurrency)
        self.cache_dir = cfg.cache_dir / "responses"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if ledger == "app":
            self.spend = SpendTracker(cfg.app_ledger, cfg.app_ceiling_usd, {})
        else:
            self.spend = SpendTracker(cfg.spend_ledger, cfg.spend_ceiling_usd, cfg.model_ceilings)

    async def call_tool(self, *, system: list[dict], messages: list[dict], tool: dict,
                        max_tokens: int = 2048, model: str | None = None, effort: str | None = None,
                        sample: int = 0, stream: bool = False) -> ToolResult:
        """Make the model call `tool` and return its parsed input. Cached on disk by request hash.
        Forced tool_choice where the model allows it; otherwise auto + an instruction (NO_FORCED_TOOL).
        `sample` > 0 asks for another, independent answer to the same request (votes): it is part of the cache key
        only, never of the request, so the request itself is identical. `stream` = send it as a streaming request
        (for long outputs such as a build spec; not part of the cache key)."""
        model = model or self.cfg.model_id
        tool = {**tool, "strict": True}
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool["name"]},
            "messages": messages,
        }
        if effort:
            payload["output_config"] = {"effort": effort}
        if model in NO_FORCED_TOOL:
            payload["tool_choice"] = {"type": "auto"}
            payload["system"] = system + [{"type": "text", "text": (
                f"Always answer by calling the {tool['name']} tool exactly once. Do not reply with text only.")}]
        # Key = hash of image bytes + prompt + model (the whole request body).
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if sample:
            key = hashlib.sha256(f"{key}#sample{sample}".encode()).hexdigest()
        path = self.cache_dir / f"{key}.json"
        if path.is_file():
            hit = json.loads(path.read_text())
            return ToolResult(hit["data"], hit["usage"], hit["cost_usd"], cached=True)

        est = _estimate_tokens(payload)
        if est > MAX_PROMPT_ESTIMATE:
            raise ModelError(f"Prompt estimated at {est:,} tokens; refusing to send (limit 100,000).")

        async with self.sem:
            self.spend.check(model)
            resp = await self._create_with_retry(payload, stream=stream)

        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens or 0,
            "output_tokens": u.output_tokens or 0,
            "cache_creation_input_tokens": u.cache_creation_input_tokens or 0,
            "cache_read_input_tokens": u.cache_read_input_tokens or 0,
        }
        cost = usage_cost(usage, model)
        await self.spend.add(usage, cost, model)

        if resp.stop_reason == "refusal":
            raise ModelError("The model declined this request (stop_reason=refusal).")
        if resp.stop_reason == "max_tokens":
            raise ModelError("The model ran out of output tokens before finishing the tool call.")
        block = next((b for b in resp.content if b.type == "tool_use" and b.name == tool["name"]), None)
        if block is None:
            raise ModelError(f"No {tool['name']} tool call in the response (stop_reason={resp.stop_reason}).")
        data = block.input if isinstance(block.input, dict) else json.loads(block.input)

        path.write_text(json.dumps({"data": data, "usage": usage, "cost_usd": cost,
                                    "model": model, "created": time.time()}))
        return ToolResult(data, usage, cost, cached=False)

    async def _create_with_retry(self, payload: dict, attempts: int = 6, stream: bool = False):
        delay = 2.0
        for attempt in range(1, attempts + 1):
            try:
                if stream:
                    async with self.client.with_options(timeout=900).messages.stream(**payload) as s:
                        return await s.get_final_message()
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

"""Central configuration. Every value can be overridden by an environment variable.

Local asset roots point at files that already exist on the developer's machine.
They are read at runtime and never copied into this (public) repository.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Defaults for this Mac. Override with the env vars named in Settings.load().
BLOCKS_REPO = Path("/Users/leland/projects/blocks")
# The pictures and textures as of a fixed commit of the blocks repo (python -m app.pin_assets), used when present, so
# the requests (and so the disk cache) do not change when that repo moves on.
PINNED_DIR = REPO_ROOT / "cache" / "assets_pinned"
DEFAULT_RENDERS_DIR = str(PINNED_DIR / "renders") if (PINNED_DIR / "renders").is_dir() \
    else "/Users/leland/projects/blocks/apps/web/public/renders/block"
DEFAULT_TEXTURES_DIR = str(PINNED_DIR / "textures") if (PINNED_DIR / "textures").is_dir() \
    else "/Users/leland/projects/blocks/apps/web/public/textures/block"
DEFAULT_GROUNDTRUTH_DIR = "/Users/leland/projects/mc-blk-intelli/data/test_screenshots"
DEFAULT_FACE_TEXTURES_DIR = str(PINNED_DIR / "face") if (PINNED_DIR / "face").is_dir() \
    else "/Users/leland/projects/blocks/apps/web/public/textures/face"
DEFAULT_BLOCKS_JSON = "/Users/leland/projects/blocks/packages/palette-data/src/generated/blocks.json"

PLACEHOLDER_KEYS = {"", "your-key-here", "sk-ant-...", "changeme"}


class ConfigError(RuntimeError):
    """Raised with a human-readable message when configuration is unusable."""


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Real env vars win over the file."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    renders_dir: Path
    textures_dir: Path
    groundtruth_dir: Path
    face_textures_dir: Path  # every face texture (<face name>.png): oak_log_top, furnace_front, ...
    blocks_json: Path        # which faces each block has (palette-data blocks.json)
    model_id: str
    unsure_threshold: float          # flag when the top confidence is below this
    lookup_distance_threshold: float  # E: flag when the best texture-lookup distance is above this
    lookup_distance_threshold_d: float  # D (lookup only): same, for the lookup-only method
    app_model: str   # model for the app's method (APP_MODEL); "" = the method's own model (pipeline.MODELS)
    app_method: str  # "F" (material + shape, Haiku) | "G" (same, Sonnet) | "E" (old: lookup + Haiku) | "D" (lookup only)
    unsure_fg: dict  # F/G unsure rule per method: t_material, t_shape, disagree, t_dist (see eval/UNSURE.md)
    h2_close: float  # H2: make the material call when the lookup's top-two distance gap is below this
    click_crop_px: int  # default square crop side for a single click, in screenshot pixels
    max_concurrency: int
    max_references: int
    spend_ceiling_usd: float
    model_ceilings: dict  # model id -> ceiling on that model's all-time spend
    spend_ledger: Path    # the eval ledger (all-time spend under the current API key)
    app_ledger: Path      # the web app's own ledger
    app_ceiling_usd: float
    app_effort: str       # effort for every call of the app's method
    app_palette: bool     # palette pass: one call per screenshot when it is uploaded, shown in a panel
    app_palette_hint: bool  # also give the palette to every box's calls as a hint (item 2b of PR #5)
    app_context: bool     # whole screenshot (downscaled, box outlined) in the shape call
    app_options: int      # material options shown to call 2 (lookup top n-3 + the model's 3 guesses)
    app_shape_filter: bool  # drop lookup candidates whose shape is "other" when the box's shape is a building shape
    app_votes: int        # runs per box; majority answer for material and for shape
    app_memory: bool      # show the model the project's confirmed blocks (app/memory.py); none confirmed = no change
    app_demo: bool        # demo mode (app/demo.py): a box that overlaps the next scripted box snaps to it
    cache_dir: Path

    @classmethod
    def load(cls) -> "Settings":
        _load_dotenv(REPO_ROOT / ".env")
        env = os.environ.get
        # Default (PR #5): F with Claude Fable, effort medium, 3 votes (majority material and majority shape), no
        # palette hint, no whole-screenshot context, 13 options, no shape filter. Item 6's rule (best exact on the 27
        # development boxes under $0.25 per box, within 1 box the cheaper) picked one run (19 of 27, $0.038 per box;
        # the vote got 18 at $0.110); the user then chose 3 votes, before the held-out test, for the agreement flag
        # (unsure when the 3 runs do not all agree on material and shape; eval/REAL_DEV.md).
        # APP_MODEL replaces the method's own model (app/pipeline.py MODELS) for whatever APP_METHOD is set; an
        # empty APP_MODEL means the method's own model (Claude Haiku for F, H, H2, H3).
        method = env("APP_METHOD", "F").upper()
        if method not in ("D", "E", "F", "G", "H", "H2", "H3"):
            raise ConfigError(f"APP_METHOD must be D, E, F, G, H, H2 or H3 (got {method!r})")
        return cls(
            renders_dir=Path(env("BLOCK_RENDERS_DIR", DEFAULT_RENDERS_DIR)),
            textures_dir=Path(env("BLOCK_TEXTURES_DIR", DEFAULT_TEXTURES_DIR)),
            groundtruth_dir=Path(env("GROUNDTRUTH_DIR", DEFAULT_GROUNDTRUTH_DIR)),
            face_textures_dir=Path(env("FACE_TEXTURES_DIR", DEFAULT_FACE_TEXTURES_DIR)),
            blocks_json=Path(env("BLOCKS_JSON", DEFAULT_BLOCKS_JSON)),
            model_id=env("MODEL_ID", "claude-haiku-5-5"),
            # Both tuned on fixture 01 only (eval/unsure.py; numbers in eval/RESULTS.md).
            unsure_threshold=float(env("UNSURE_THRESHOLD", "0.55")),
            lookup_distance_threshold=float(env("LOOKUP_DISTANCE_THRESHOLD", "267.35")),
            lookup_distance_threshold_d=float(env("LOOKUP_DISTANCE_THRESHOLD_D", "104.06")),
            app_method=method,
            app_model=env("APP_MODEL", "claude-fable-5-2").strip(),
            # Tuned on fixture 01 only by eval/unsure_fg.py (eval/UNSURE.md). A threshold of 0 = signal off.
            unsure_fg={"F": {"t_material": 0.0, "t_shape": 0.0, "disagree": True, "t_dist": 0.2567},
                       "G": {"t_material": 0.55, "t_shape": 0.55, "disagree": True, "t_dist": 0.35015},
                       # H and H3: retuned in PR #4 on fixture 01 only, at the final settings (mask, auto-exposure,
                       # shape examples, no rotations) by eval/unsure_v4.py (eval/UNSURE_V4.md). PR #3's H rule was
                       # {"t_shape": 0.4, "t_gap": 0.1248} (eval/UNSURE.md).
                       "H": {"t_shape": 0.0, "t_gap": 0.1116},
                       "H2": {"t_shape": 0.4, "t_gap": 0.12935},
                       "H3": {"t_shape": 0.0, "t_gap": 0.1116, "disagree": False, "t_material": 0.65},
                       # A rule for one method + model ("<method>@<model>") wins over the method's rule. F with Sonnet
                       # is PR #3's G (same calls), so it uses G's rule. F with Opus has no tuned rule: F's (Haiku).
                       "F@claude-sonnet-5-5": {"t_material": 0.55, "t_shape": 0.55, "disagree": True, "t_dist": 0.35015},
                       # F with Fable: tuned on the 27 real-build development boxes by eval/unsure_real.py (all 27;
                       # leave-one-screenshot-out caught 4 of 8 wrong answers flagging 6 boxes single, 6 of 9
                       # flagging 7 voted: under the 75% target, see eval/UNSURE_REAL.md).
                       "F@claude-fable-5-2": {"kind": "real", "t_material": 0.0, "t_shape": 0.55, "t_gap": 0.15,
                                              "palette": False, "agree": 0},
                       # F with Fable, votes: the user's decision before the held-out test: unsure exactly when the
                       # runs do not all agree on both material and shape (no confidence signals). On the 27
                       # development boxes 3-of-3 agreement was right on 16 of 19 boxes, 2-of-3 on 2 of 8.
                       "F@claude-fable-5-2@votes": {"kind": "agreement"}},
            h2_close=float(env("H2_CLOSE", "0.0297")),   # tuned on fixture 01 by eval/h2_tune.py (eval/H2.md)
            click_crop_px=int(env("CLICK_CROP_PX", "64")),
            max_concurrency=int(env("MAX_CONCURRENCY", "6")),
            max_references=int(env("MAX_REFERENCES", "12")),
            # PR #5 runs on a new API key ($80 limit) with a new ledger, cache/spend_key2.json; cache/spend.json is
            # the first key's ledger, kept as history (PRs #1-#4: $5.0369). Ceiling for PR #5's evals: $25.
            # PR #9: $30 of new spend on the same key, on top of the $10.0265 this ledger held when PR #9 started.
            # PR #10: $8 of new spend on the key (both ledgers); this ledger held $33.5798 when it started.
            # PR #11 (3D model): $25 of new spend on the key (both ledgers); this ledger held $36.4174 and the app
            # ledger $1.5203 when it started. The eval ledger's ceiling is the start plus the whole $25; the stage
            # scripts also stop on the two ledgers together (eval/run_model3d.py).
            # PR #12 (corrections): $15 of new spend on both ledgers together (eval/budget12.py); this ledger held
            # $54.8479 and the app ledger $3.0936 when it started. The eval ledger's ceiling is the start plus $15.
            spend_ledger=Path(env("SPEND_LEDGER", str(REPO_ROOT / "cache" / "spend_key2.json"))),
            spend_ceiling_usd=float(env("SPEND_CEILING_USD", "69.8479")),
            model_ceilings={k: float(v) for k, v in (
                ("claude-haiku-5-5", env("HAIKU_CEILING_USD")), ("claude-sonnet-5-5", env("SONNET_CEILING_USD")),
                ("claude-opus-5-5", env("OPUS_CEILING_USD")), ("claude-fable-5-2", env("FABLE_CEILING_USD"))) if v},
            app_ledger=Path(env("APP_LEDGER", str(REPO_ROOT / "cache" / "app_spend.json"))),
            app_ceiling_usd=float(env("APP_CEILING_USD", "15")),
            app_effort=env("APP_EFFORT", "medium"),
            # The palette pass (about $0.04 per screenshot with Fable) is off by default since the compact page
            # (feat/ui-compact) no longer shows its panel; APP_PALETTE=1 still runs it on upload. Giving it to the
            # box calls as a hint cost Sonnet 4 of 27 boxes (eval/REAL_DEV.md), so the hint is off.
            app_palette=env("APP_PALETTE", "0") == "1",
            app_palette_hint=env("APP_PALETTE_HINT", "0") == "1",
            app_context=env("APP_CONTEXT", "0") == "1",
            app_options=int(env("APP_OPTIONS", "13")),
            app_shape_filter=env("APP_SHAPE_FILTER", "0") == "1",
            app_votes=int(env("APP_VOTES", "3")),
            # Project memory (PR #9): on by default. With no confirmed blocks the requests are byte-identical to the
            # merged pipeline, so cached answers still apply.
            app_memory=env("APP_MEMORY", "1") == "1",
            app_demo=env("APP_DEMO", "0") == "1",
            cache_dir=Path(env("CACHE_DIR", str(REPO_ROOT / "cache"))),
        )

    def require_assets(self) -> None:
        """Fail loudly if an asset folder is missing."""
        for name, var, path in (
            ("Block pictures (128x128 renders)", "BLOCK_RENDERS_DIR", self.renders_dir),
            ("Flat 16x16 textures", "BLOCK_TEXTURES_DIR", self.textures_dir),
        ):
            if not path.is_dir():
                raise ConfigError(
                    f"{name} folder not found: {path}\n"
                    f"Set {var} to the folder that holds <block_id>.png files."
                )

    def require_faces(self) -> None:
        if not self.face_textures_dir.is_dir():
            raise ConfigError(f"Face texture folder not found: {self.face_textures_dir}\n"
                              "Set FACE_TEXTURES_DIR to the folder that holds <face name>.png files.")
        if not self.blocks_json.is_file():
            raise ConfigError(f"blocks.json not found: {self.blocks_json}\n"
                              "Set BLOCKS_JSON to palette-data's generated blocks.json (it lists each block's faces).")

    def require_groundtruth(self) -> None:
        if not self.groundtruth_dir.is_dir():
            raise ConfigError(
                f"Ground-truth folder not found: {self.groundtruth_dir}\n"
                "Set GROUNDTRUTH_DIR to the folder with fixture_a3_groundtruth_0{1,2}.json."
            )

    @staticmethod
    def api_key() -> str:
        _load_dotenv(REPO_ROOT / ".env")
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if key in PLACEHOLDER_KEYS or key.lower().startswith("your"):
            raise ConfigError(
                "ANTHROPIC_API_KEY is missing or still the placeholder. "
                "Put a real key in .env (see .env.example)."
            )
        return key


settings = Settings.load()

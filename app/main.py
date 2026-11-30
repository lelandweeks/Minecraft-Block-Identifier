"""FastAPI app: upload a screenshot, get regions with top-3 guesses. Serves the static page."""
from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, UnidentifiedImageError

from app import assets
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import ConfigError, settings
from app.verify import analyze

STATIC = Path(__file__).parent / "static"
ALLOWED_TYPES = {"image/png", "image/jpeg", "image/jpg"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

app = FastAPI(title="Minecraft Block Identifier")
_client: ModelClient | None = None


def get_client() -> ModelClient:
    global _client
    if _client is None:
        _client = ModelClient()  # raises ConfigError if the API key is missing
    return _client


@app.on_event("startup")
def _check_config() -> None:
    settings.require_assets()
    assets.block_ids()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
def config() -> dict:
    return {"model": settings.model_id, "reference_mode": settings.reference_mode,
            "unsure_threshold": settings.unsure_threshold}


@app.get("/api/blocks/{block_id}.png")
def block_picture(block_id: str) -> FileResponse:
    """Serve a 128x128 reference picture straight from the local asset folder."""
    if not assets.is_valid(block_id):  # also blocks path traversal
        raise HTTPException(404, "Unknown block ID")
    return FileResponse(assets.render_path(block_id), media_type="image/png")


@app.post("/api/analyze")
async def analyze_upload(file: UploadFile = File(...)) -> JSONResponse:
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(400, "Please upload a PNG or JPG screenshot.")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "File is larger than 20 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "That file could not be read as an image.")
    try:
        result = await analyze(get_client(), img)
    except ConfigError as e:
        raise HTTPException(500, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, str(e))
    except ModelError as e:
        raise HTTPException(502, f"Model call failed: {e}")
    result["spend"] = get_client().spend.summary()
    return JSONResponse(result)

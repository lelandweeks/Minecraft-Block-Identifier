"""FastAPI app. Click (or drag) on a screenshot to identify that spot; "Suggest regions" runs the
automatic region finder. Serves the static page."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError

from app import (assets, demo, fixture, library, light, lookup, markers, matlookup, memory, pipeline, projects, realfix, recheck,
                 shapes, states)
from app.client import PRICES, BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError, settings
from app.verify import analyze, identify_crop

STATIC = Path(__file__).parent / "static"
ALLOWED_TYPES = {"image/png", "image/jpeg", "image/jpg"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

app = FastAPI(title="Minecraft Block Identifier")
app.mount("/static", StaticFiles(directory=STATIC), name="static")   # vendored three.js (app/static/vendor)
_client: ModelClient | None = None


def get_client() -> ModelClient:
    """The app's client: its own spend ledger and cap (APP_LEDGER, APP_CEILING_USD), separate from the evals'."""
    global _client
    if _client is None:
        _client = ModelClient(ledger="app")  # raises ConfigError if the API key is missing
    return _client


def spend_info() -> dict:
    """The app's spend against its cap (read from the ledger file, so it is right even before the first call)."""
    from app.client import SpendTracker
    tr = _client.spend if _client else SpendTracker(settings.app_ledger, settings.app_ceiling_usd)
    d = tr.read()
    return {"usd": round(d["total_usd"], 4), "cap_usd": tr.ceiling, "calls": d["calls"],
            "cap_reached": d["total_usd"] >= tr.ceiling,
            "by_model": {k: round(v["usd"], 4) for k, v in d.get("by_model", {}).items()}}


def _cap_message(e: BudgetExceeded) -> str:
    i = spend_info()
    return (f"The app's spending cap is reached: ${i['usd']:.2f} of ${i['cap_usd']:.2f}. No more model calls will "
            "be made. To continue, raise APP_CEILING_USD in .env and restart the server.")


@app.on_event("startup")
def _check_config() -> None:
    settings.require_assets()
    assets.block_ids()
    lookup.index()  # build or load cache/texture_features.npz now, not on the first click
    if settings.app_model and settings.app_model not in PRICES:
        raise ConfigError(f"APP_MODEL {settings.app_model!r} has no price on record; use one of {', '.join(PRICES)}.")
    if settings.app_method in pipeline.MODELS:
        idx = matlookup.index("all")    # material faces (cache/material_faces_all.npz)
        p = matlookup.PARAMS
        idx.bank(p["sub"], p["dihedral"])


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


def app_model() -> str:
    fg = settings.app_method in pipeline.MODELS
    return (settings.app_model or pipeline.MODELS[settings.app_method]) if fg else settings.model_id


@app.get("/api/spend")
def spend() -> dict:
    return spend_info()


@app.get("/api/config")
def config() -> dict:
    fg = settings.app_method in pipeline.MODELS
    model = app_model()
    return {"model": model, "method": settings.app_method, "effort": settings.app_effort,
            "votes": settings.app_votes, "palette": settings.app_palette, "palette_hint": settings.app_palette_hint,
            "context": settings.app_context, "options": settings.app_options, "shape_filter": settings.app_shape_filter,
            "unsure_fg": pipeline.unsure_rule(settings.app_method, model, settings.app_votes) if fg else None,
            "unsure_threshold": settings.unsure_threshold,
            "lookup_distance_threshold": (settings.lookup_distance_threshold_d if settings.app_method == "D"
                                          else settings.lookup_distance_threshold),
            "memory": settings.app_memory,
            "demo": demo.public_steps() if settings.app_demo else None,
            "demo_recheck": demo.public_recheck() if settings.app_demo else None,
            "likely_score": states.LIKELY_SCORE,   # "Likely right" from this top score up (app/states.py)
            "dark_luma": light.DARK_LUMA,   # the page flags a box whose block_luma is below this as too dark
            "recheck_run_usd": recheck.run_usd(), "recheck_part_votes": recheck.PART_VOTES}


@app.get("/api/blocks/{block_id}.png")
def block_picture(block_id: str) -> FileResponse:
    """Serve a 128x128 reference picture straight from the local asset folder."""
    if not assets.is_valid(block_id):  # also blocks path traversal
        raise HTTPException(404, "Unknown block ID")
    return FileResponse(assets.render_path(block_id), media_type="image/png")


@app.get("/api/textures/{block_id}.png")
def block_texture(block_id: str) -> Response:
    """A block's flat texture (first frame of an animated strip), read from the local asset folder at runtime; the
    3D view draws blocks with it. Falls back to the block's material's texture."""
    if not assets.is_valid(block_id):
        raise HTTPException(404, "Unknown block ID")
    data = _texture_png(block_id)
    if data is None:
        raise HTTPException(404, "No texture for this block")
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@lru_cache(maxsize=512)
def _texture_png(block_id: str) -> bytes | None:
    for bid in (block_id, shapes.material_of(block_id)):
        if bid and assets.texture_path(bid).is_file():
            img = assets._first_frame(Image.open(assets.texture_path(bid)).convert("RGBA"))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
    return None


async def _read_image(file: UploadFile) -> Image.Image:
    return await _read_image_bytes(await file.read(), file.content_type)


async def _read_image_bytes(data: bytes, content_type: str | None) -> Image.Image:
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(400, "Please upload a PNG or JPG image.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "File is larger than 20 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "That file could not be read as an image.")
    if min(img.size) < 4:
        raise HTTPException(400, "That area is too small to identify (under 4 pixels).")
    return img


async def _run(coro):
    try:
        return await coro
    except ConfigError as e:
        raise HTTPException(500, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, _cap_message(e))
    except ModelError as e:
        raise HTTPException(502, f"Model call failed: {e}")


@app.post("/api/identify")
async def identify_upload(file: UploadFile = File(...)) -> JSONResponse:
    """Identify one crop (the browser cuts it from the screenshot at full resolution)."""
    img = await _read_image(file)
    method = settings.app_method if settings.app_method in ("D", "E") else "E"   # F/G use /api/identify_box
    client = get_client() if method == "E" else None
    result, cost = await _run(identify_crop(client, img, method=method))
    result["new_cost_usd"] = round(cost, 6)
    result["crop_size"] = list(img.size)
    if client:
        result["spend"] = client.spend.summary()
    return JSONResponse(result)


def _box(img: Image.Image, box: str) -> list[float]:
    try:
        b = [float(v) for v in json.loads(box)]
        assert len(b) == 4 and b[2] - b[0] >= 4 and b[3] - b[1] >= 4
    except (ValueError, TypeError, AssertionError):
        raise HTTPException(400, "box must be [x0, y0, x1, y1] with each side at least 4 pixels.")
    return [max(0, b[0]), max(0, b[1]), min(img.width, b[2]), min(img.height, b[3])]


def _correction(raw: str) -> light.Correction:
    try:
        return light.Correction.from_json(json.loads(raw) if raw else None)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "correction must be {gain, factors: [r, g, b]} within the allowed range.")


@app.post("/api/exposure")
async def exposure(file: UploadFile = File(...)) -> dict:
    """Auto-exposure for the WHOLE screenshot (app/light.py): the page sends the full screenshot once after upload
    and then sends the returned gain with every box, so every box of a screenshot gets the same gain."""
    img = await _read_image(file)
    return {"gain": round(light.exposure_gain(img), 4), "bright_end": round(light.bright_end(img), 1),
            "target": light.TARGET, "percentile": light.PERCENTILE, "dark_luma": light.DARK_LUMA}


@app.post("/api/calibrate")
async def calibrate(file: UploadFile = File(...), box: str = Form(...), block_id: str = Form(...),
                    gain: float = Form(1.0)) -> dict:
    """One-click calibration: `file` = a region of the screenshot, `box` = the marked block inside it, `block_id` =
    its true block. Returns per-channel factors for the whole screenshot (applied on top of the auto gain)."""
    img = await _read_image(file)
    if not assets.is_valid(block_id):
        raise HTTPException(400, f"Unknown block ID {block_id!r}.")
    if not 1.0 <= gain <= light.GAIN_MAX:
        raise HTTPException(400, "gain out of range")
    b = _box(img, box)
    try:
        corr = light.calibration(img, b, block_id, gain=gain)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"correction": corr.to_json()}


@app.get("/api/block_ids")
def block_ids() -> list[str]:
    return list(assets.block_ids())


# ---------- screenshots: uploaded once, kept in memory by content hash ----------

_shots: dict[str, dict] = {}
MAX_SHOTS = 20


async def _palette(shot: dict) -> None:
    """Palette pass once per screenshot (settings.app_palette), on the auto-exposed screenshot."""
    if not settings.app_palette or "palette" in shot:
        return
    img = light.Correction(shot["gain"]).apply(shot["img"])
    try:
        pal, res = await pipeline.palette_pass(get_client(), img, app_model(), settings.app_effort)
        shot["palette"], shot["palette_cost"] = pal, res.cost_usd if not res.cached else 0.0
    except BudgetExceeded as e:
        shot["palette"], shot["palette_error"] = [], _cap_message(e)
    except (ModelError, ConfigError) as e:
        shot["palette"], shot["palette_error"] = [], f"Palette pass failed: {e}"


@app.post("/api/screenshot")
async def screenshot(file: UploadFile = File(...)) -> dict:
    """Upload the whole screenshot once. Returns its id, the auto-exposure for the whole screenshot (app/light.py)
    and, when the palette pass is on, the blocks the build likely uses. Every box is then sent as (id, box)."""
    data = await file.read()
    img = (await _read_image_bytes(data, file.content_type)).convert("RGB")
    sid = hashlib.sha256(data).hexdigest()[:16]
    if sid not in _shots:
        if len(_shots) >= MAX_SHOTS:
            _shots.pop(next(iter(_shots)))
        _shots[sid] = {"img": img, "gain": light.exposure_gain(img)}
    shot = _shots[sid]
    await _palette(shot)
    return {"id": sid, "size": list(img.size), "gain": round(shot["gain"], 4),
            "bright_end": round(light.bright_end(img), 1), "target": light.TARGET, "dark_luma": light.DARK_LUMA,
            "palette": shot.get("palette"), "palette_error": shot.get("palette_error"),
            "palette_cost_usd": round(shot.get("palette_cost", 0.0), 6), "spend": spend_info()}


@app.post("/api/identify_box")
async def identify_box(box: str = Form(...), screenshot_id: str = Form(""), file: UploadFile | None = File(None),
                       method: str = Form(""), correction: str = Form(""), memory_json: str = Form("", alias="memory"),
                       votes: int = Form(0), whole_build: str | None = Form(None), use_library: str = Form("", alias="library"),
                       project_name: str = Form("", alias="project")) -> JSONResponse:
    """Method F/G/H/H2/H3: material + shape, with the app's settings (model, effort, votes, palette hint, whole-
    screenshot context, options, shape filter). Preferred: `screenshot_id` from /api/screenshot and `box` = JSON
    [x0, y0, x1, y1] in the whole screenshot. Older form: `file` = a region of the screenshot and `box` inside it
    (no whole-screenshot context, no palette). `correction` = JSON {gain, factors, calibrated_with}; without a
    calibration the server uses its own auto-exposure gain for the whole screenshot. `memory` = JSON list of the
    project's confirmed blocks [{block_id, crop (PNG data URL of the raw screenshot pixels), correction (that
    screenshot's)}]; used only when APP_MEMORY is on (app/memory.py). `votes` (1 to APP_VOTES) = fewer runs (a 3D
    part's re-check uses 1, like the build). `whole_build` (sent for a 3D part, may be empty) = the reconstruction's own
    block: the answer then carries the part's new options and state by the 3D model's rule (app/recheck.py).
    `library` = "1" (the sharing switch is on): the corrections library's entries from other projects than `project`
    are added after the project's own confirmed blocks (app/library.py)."""
    m = (method or settings.app_method).upper()
    if m not in pipeline.MODELS:
        raise HTTPException(400, f"identify_box runs method {', '.join(pipeline.MODELS)}, not {m!r}.")
    shot = _shots.get(screenshot_id) if screenshot_id else None
    if screenshot_id and shot is None:
        raise HTTPException(410, "The server no longer has this screenshot; upload it again.")
    if shot is not None:
        img = shot["img"]
        corr = _correction(correction)
        if not corr.calibrated_with:
            corr = light.Correction(shot["gain"])
    elif file is not None:
        img, corr = await _read_image(file), _correction(correction)
    else:
        raise HTTPException(400, "Send screenshot_id (from /api/screenshot) or a file.")
    b = _box(img, box)
    confirmed = _memory(memory_json) if settings.app_memory else []
    if settings.app_memory and use_library == "1":
        confirmed += library.confirmed(exclude_source=project_name)
    if not 0 <= votes <= settings.app_votes:
        raise HTTPException(400, f"votes must be 1 to {settings.app_votes}.")
    client = get_client()
    result, cost = await _run(app_identify(client, img, b, corr, m, shot, confirmed, votes=votes or None))
    result["new_cost_usd"] = round(cost["cost"], 6)
    result["box_size"] = [round(b[2] - b[0]), round(b[3] - b[1])]
    result["spend"] = client.spend.summary()
    result["app_spend"] = spend_info()
    result["top3_blocks"] = top3_blocks(result)
    if whole_build is not None:
        result["part"] = part_recheck(result, whole_build.removeprefix("minecraft:") or None)
    return JSONResponse(result)


def part_recheck(result: dict, whole_build: str | None) -> dict:
    """A 3D part's new options and state after a re-check, by the 3D model's rule (app/model3d/view.py)."""
    from app.model3d import view
    t3 = result["top3_blocks"]
    dark = result["block_luma"] < light.DARK_LUMA
    g = {"source": "identify", "block_id": result["block_id"], "fallback_block_id": whole_build, "top3": t3,
         "state": states.state_of(t3[0]["confidence"] if t3 else None, result.get("agreement", 1),
                                  result.get("votes", 1), dark)}
    return {"options": view.guess_options(g), "state": view.guess_state(g),
            "score": t3[0]["confidence"] if t3 else None, "whole_build": whole_build}


def app_identify(client, img, b, corr, method: str, shot: dict | None, confirmed: list[memory.Confirmed],
                 votes: int | None = None):
    """The app's identification with the app's settings: one place, so app/demo_warm.py sends the same requests."""
    pal = (shot or {}).get("palette") or None
    return pipeline.identify_box_voted(
        client, img, b, method, votes=votes or settings.app_votes, effort=settings.app_effort, correction=corr,
        model=settings.app_model or None, palette=pal if settings.app_palette_hint else None,
        context=settings.app_context and shot is not None, n_options=settings.app_options,
        shape_filter=settings.app_shape_filter, palette_signal=[x["block_id"] for x in pal] if pal else None,
        memory=confirmed or None)


def shot_correction(shot: dict, raw: dict | None) -> light.Correction:
    """A screenshot's correction: the page's calibration if there is one, else the server's auto-exposure gain."""
    corr = light.Correction.from_json(raw or None)
    return corr if corr.calibrated_with else light.Correction(shot["gain"])


def confirmed_crop(img: Image.Image, corr: light.Correction, box: list[float]) -> Image.Image:
    """A confirmed block's crop as the model sees it (the same cut as eval/run_learning.py)."""
    return corr.apply(img).crop(tuple(int(round(v)) for v in box))


MAX_MEMORY = 500


def _memory(raw: str) -> list[memory.Confirmed]:
    """The project's confirmed blocks as sent by the page. When the server still holds the block's screenshot
    (screenshot_id + box), the crop is cut from it, so the request does not depend on how the browser re-encoded the
    pixels; otherwise the page's crop is used. Each crop gets its own screenshot's correction."""
    if not raw:
        return []
    try:
        items = json.loads(raw)
        assert isinstance(items, list)
    except (ValueError, AssertionError):
        raise HTTPException(400, "memory must be a JSON list.")
    out = []
    for it in items[-MAX_MEMORY:]:
        bid = str(it.get("block_id", "")).removeprefix("minecraft:")
        if not assets.is_valid(bid):
            continue
        shot = _shots.get(str(it.get("screenshot_id", "")))
        try:
            if shot is not None and it.get("box"):
                crop = confirmed_crop(shot["img"], shot_correction(shot, it.get("correction")), _box(shot["img"], json.dumps(it["box"])))
            else:
                crop = light.Correction.from_json(it.get("correction") or None).apply(memory.decode_crop(str(it.get("crop", ""))))
        except (ValueError, TypeError, AttributeError, OSError, UnidentifiedImageError):
            raise HTTPException(400, f"memory: the crop for {bid} could not be read.")
        if min(crop.size) < 4:
            continue
        out.append(memory.Confirmed(bid, crop, str(it.get("screenshot", ""))))
    return out


def top3_blocks(r: dict) -> list[dict]:
    """The 3 most likely final blocks: each of the material top 3 with the shape (votes: the voted shape).
    Confidence = material confidence x shape confidence."""
    out = []
    for mm in r["materials_top3"]:
        comp = shapes.compose(mm["material"], r["shape"])
        if any(o["block_id"] == comp["block_id"] for o in out):
            continue
        c = mm.get("confidence")
        out.append({"block_id": comp["block_id"], "material": mm["material"], "shape": r["shape"], "exact": comp["exact"],
                    "confidence": None if c is None else round(c * (r.get("shape_confidence") or 0.0), 4)})
    return out[:3]


@app.post("/api/analyze")
async def analyze_upload(file: UploadFile = File(...)) -> JSONResponse:
    """"Suggest regions": automatic region finder over the whole screenshot."""
    img = await _read_image(file)
    result = await _run(analyze(get_client(), img))
    result["spend"] = get_client().spend.summary()
    return JSONResponse(result)


# ---------- projects: saved only on "Save project" (samples/projects/, git-ignored) ----------

@app.post("/api/project/save")
async def project_save(name: str = Form(...), project: str = Form(...),
                       shots: list[UploadFile] = File(default=[]), share: str = Form("")) -> dict:
    """Write the project the page holds: `project` = its JSON (screenshots listed by key); `shots` = screenshot files
    named <key> (only those not saved under this name before need to be sent). `share` = "1" (the sharing switch is
    on): the project's confirmed blocks also go into the corrections library, replacing its earlier entries."""
    try:
        data = json.loads(project)
        assert isinstance(data, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, "project must be a JSON object.")
    files = []
    for f in shots:
        b = await f.read()
        if len(b) > MAX_UPLOAD_BYTES:
            raise HTTPException(400, "A screenshot is larger than 20 MB.")
        files.append((Path(f.filename or "").stem, f.content_type, b))
    try:
        out = projects.save(name, data, files)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if share == "1":
        out["library"] = library.add_project(out["name"], data, lambda k: projects.shot_path(out["name"], k))
    return out


@app.get("/api/projects")
def project_list() -> list[dict]:
    return projects.list_all()


@app.get("/api/project/{name}")
def project_open(name: str) -> dict:
    try:
        return projects.load(name)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/project/{name}/shot/{key}")
def project_shot(name: str, key: str) -> FileResponse:
    try:
        return FileResponse(projects.shot_path(name, key))
    except ValueError as e:
        raise HTTPException(404, str(e))


# ---------- 3D model of the build (app/model3d) ----------

@app.get("/api/model/plan")
def model_plan(keys: str = "") -> dict:
    """Before "Build model": whether demo mode will replay a saved build for these screenshots, else the projected
    cost of a live build and the room left under the app's cap."""
    from app.model3d import view
    ks = [k for k in keys.split(",") if k]
    saved = view.match_saved(ks) if settings.app_demo else None
    info = spend_info()
    return {"saved": saved, "demo": settings.app_demo, "n_screenshots": len(ks),
            "projected_usd": 0.0 if saved else view.projected_usd(len(ks)),
            "room_usd": round(info["cap_usd"] - info["usd"], 2), "caption": view.CAPTION}


@app.get("/api/model/whole_build")
def model_whole_build(keys: str = "", parts: int = 0) -> dict:
    """The reconstruction's own block per part, for a model saved in a project before parts carried it (the re-check
    needs it for the part's state). null when no saved build matches the project's screenshots."""
    from app.model3d import view
    return {"blocks": view.whole_build_blocks([k for k in keys.split(",") if k], parts)}


@app.post("/api/model/build")
async def model_build(keys: str = Form(...)) -> dict:
    """Start building the 3D model for the project's screenshots (ids from /api/screenshot, in the project's order).
    Returns a job; poll /api/model/job/<id> for progress and the model."""
    from app.model3d import jobs, view
    try:
        ks = [str(k) for k in json.loads(keys)]
    except ValueError:
        raise HTTPException(400, "keys must be a JSON list of screenshot ids.")
    if not ks:
        raise HTTPException(400, "The project has no screenshots.")
    saved = view.match_saved(ks) if settings.app_demo else None
    if saved:
        job = jobs.new_job("replay")
        asyncio.create_task(jobs.replay_saved(job, saved))
        return jobs.public(job)
    missing = [k for k in ks if k not in _shots]
    if missing:
        raise HTTPException(410, "The server no longer has some screenshots; upload them again.")
    try:
        client = get_client()
    except ConfigError as e:
        raise HTTPException(500, str(e))
    job = jobs.new_job("live")
    asyncio.create_task(jobs.run_live(job, client, [_shots[k] for k in ks], ks))
    return jobs.public(job)


@app.get("/api/model/job/{job_id}")
def model_job(job_id: str) -> dict:
    from app.model3d import jobs
    job = jobs.JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "No such job (the server may have restarted).")
    out = jobs.public(job)
    out["app_spend"] = spend_info()
    return out


# ---------- corrections library (app/library.py): samples/library/, git-ignored; nothing leaves the machine ----------

@app.get("/api/library")
def library_list() -> dict:
    es = library.entries()
    return {"entries": es, "projects": sorted({e["source"] for e in es})}


@app.get("/api/library/{entry_id}.png")
def library_crop(entry_id: str) -> FileResponse:
    try:
        return FileResponse(library.crop_path(entry_id), media_type="image/png")
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete("/api/library/{entry_id}")
def library_delete(entry_id: str) -> dict:
    try:
        return {"left": library.delete(entry_id)}
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete("/api/library")
def library_delete_all() -> dict:
    return {"deleted": library.delete_all()}


# ---------- /evals: every result in the project, read from the committed result files (no model calls) ----------

@app.get("/evals")
def evals_page() -> FileResponse:
    return FileResponse(STATIC / "evals.html")


@app.get("/api/evals")
def evals_data() -> dict:
    from eval import summary
    return {"lead": summary.lead(), "charts": summary.charts(), "reports": summary.reports()}


# ---------- /talk: the presentation page (app/static/talk.html, talk.js; text in talk.json). No model calls ----------

@app.get("/talk")
def talk_page() -> FileResponse:
    return FileResponse(STATIC / "talk.html")


@app.get("/talk/notes")
def talk_notes_page() -> FileResponse:
    return FileResponse(STATIC / "talk_notes.html")


@app.get("/api/talk/model/{build}")
def talk_model(build: str) -> dict:
    """A saved 3D model (samples/model3d/<build>/model.json, git-ignored) for the talk's scenes. 404 when it is not
    on this machine; the page then draws a plain block."""
    from app.model3d import view
    if build not in view.saved_builds():
        raise HTTPException(404, "No saved model with this name.")
    try:
        return view.saved_model(build)
    except Exception:   # a saved file this version cannot read: the page falls back to a plain block
        raise HTTPException(404, "The saved model could not be read.")


TALK_IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}


@app.get("/api/talk/original/{slide_id}")
def talk_original(slide_id: str) -> FileResponse:
    """The screenshot of the real build shown beside the 3D model on a slide: the file talk.json names in that
    slide's scene ("original": {"image": ...}, relative to the repository), read at runtime from samples/ or the
    projects folder. Both are git-ignored: the screenshot is the builder's work and is never committed. 404 when it
    is missing or anywhere else; the page then shows the model alone."""
    deck = json.loads((STATIC / "talk.json").read_text())
    slide = next((s for s in deck.get("slides", []) if s.get("id") == slide_id), None)
    rel = (((slide or {}).get("scene") or {}).get("original") or {}).get("image")
    if not isinstance(rel, str) or not rel:
        raise HTTPException(404, "This slide names no screenshot.")
    path = (REPO_ROOT / rel).resolve()
    roots = [(REPO_ROOT / "samples").resolve(), projects.PROJECTS_DIR.resolve()]
    if path.suffix.lower() not in TALK_IMAGE_TYPES or not any(path.is_relative_to(r) for r in roots) or not path.is_file():
        raise HTTPException(404, "The screenshot is not on this machine.")
    return FileResponse(path, headers={"Cache-Control": "no-store"})


# ---------- shape-wall fixture page ----------

@app.get("/fixture")
def fixture_page() -> FileResponse:
    return FileResponse(STATIC / "fixture.html")


@app.get("/api/fixture/layout")
def fixture_layout() -> dict:
    lay = fixture.layout()
    return {"marker_click_order": lay["marker_click_order"], "n_cells": lay["n_cells"]}


def _clicks(raw: dict) -> dict[str, list[float]]:
    order = fixture.layout()["marker_click_order"]
    try:
        return {n: [float(raw[n][0]), float(raw[n][1])] for n in order}
    except (KeyError, TypeError, ValueError, IndexError):
        raise HTTPException(400, f"Need one [x, y] click for each marker: {', '.join(order)}.")


@app.post("/api/fixture/preview")
def fixture_preview(payload: dict = Body(...)) -> dict:
    clicks = _clicks(payload.get("clicks") or {})
    return {"cells": fixture.cell_boxes(clicks, int(payload["width"]), int(payload["height"]))}


@app.post("/api/fixture/snap")
async def fixture_snap(file: UploadFile = File(...), clicks: str = Form(...)) -> dict:
    """Move each marker click to the centre of that marker's front face (app/markers.py)."""
    img = await _read_image(file)
    try:
        return markers.refine(img, _clicks(json.loads(clicks)))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/fixture/save")
async def fixture_save(file: UploadFile = File(...), clicks: str = Form(...), name: str = Form(...),
                       clicked: str = Form("")) -> dict:
    """Write samples/fixture_<name>.json. The screenshot is referenced in samples/ (git-ignored): reused if
    an identical file with the uploaded name is already there, otherwise written next to the fixture."""
    data = await file.read()
    img = await _read_image_bytes(data, file.content_type)
    try:
        out = fixture.fixture_path(name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    fixture.SAMPLES_DIR.mkdir(exist_ok=True)
    fname = Path(file.filename or f"{name}.png").name
    shot = fixture.SAMPLES_DIR / fname
    if not (shot.is_file() and hashlib.sha256(shot.read_bytes()).digest() == hashlib.sha256(data).digest()):
        if shot.is_file():
            shot = fixture.SAMPLES_DIR / f"{name}_screenshot{Path(fname).suffix or '.png'}"
        shot.write_bytes(data)
    payload = fixture.fixture_payload(str(shot.relative_to(fixture.REPO_ROOT)), _clicks(json.loads(clicks)),
                                      img.width, img.height)
    if clicked:   # the raw clicks, when the page snapped them to the markers' front faces
        payload["markers_clicked_px"] = _clicks(json.loads(clicked))
    out.write_text(json.dumps(payload, indent=1) + "\n")
    return {"path": str(out.relative_to(fixture.REPO_ROOT)), "n_cells": len(payload["cells"]),
            "screenshot": payload["screenshot"]}


# ---------- real-build scored test (/score): labelling only, no model calls ----------

@app.get("/score")
def score_page() -> FileResponse:
    return FileResponse(STATIC / "score.html")


@app.post("/api/score/upload")
async def score_upload(file: UploadFile = File(...)) -> dict:
    """Store the screenshot in samples/ (git-ignored) and return its fixture name and any labels saved before."""
    data = await file.read()
    img = await _read_image_bytes(data, file.content_type)
    try:
        return realfix.store_screenshot(data, file.filename or "screenshot.png", img.size)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/score/save")
def score_save(payload: dict = Body(...)) -> dict:
    """Write samples/fixture_real_<name>.json from the labelled boxes. No model calls."""
    try:
        return realfix.save(payload)
    except ValueError as e:
        raise HTTPException(400, str(e))

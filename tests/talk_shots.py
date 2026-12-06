"""Screenshots and the text-fit check for the presentation page (/talk). No model calls.

    python3.11 -m tests.talk_shots                 # starts the app itself
    python3.11 -m tests.talk_shots --url http://127.0.0.1:8000   # uses a running app

For 1920x1080 and 1280x720 it opens every slide with all of its steps shown, saves
samples/talk/<width>x<height>/slide_<nn>.png (samples/ is git-ignored) and checks that
  - no text leaves the 16:9 stage, is cut off, or overlaps other text, and the page does not scroll;
  - every line of text is at least 7:1 against what is behind it (measured on a shot with the text made
    invisible: each pixel inside the text's line box against the text color; the lowest is printed);
  - the backdrop changes what is behind text by at most 15% (1.15:1 contrast, pixel by pixel, backdrop on vs off);
  - no backdrop pixel shows where the slide draws anything (its scene, bars, labels or text): a backdrop-only shot
    must be the page color wherever a backdrop-off shot is not;
  - the backdrop is one horizon band: in the backdrop-only shot nothing but the clouds differs from the page color
    above the band's top, and that top is at least 40 px (at 1080p) below the lowest pixel the slide draws;
  - the terrain stays inside the band;
  - the mountain layers, farthest lightest, are each at least 1.08:1 from the background and from the next layer.
It prints, per slide, the band's height or "thin glow".
The clock is frozen for the shots so that every shot of a slide shows the same frame. Exit code 1 when a check
fails. tests/test_talk.py runs the same checks."""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from app.config import REPO_ROOT

SIZES = ((1920, 1080), (1280, 720))
OUT = REPO_ROOT / "samples" / "talk"
# the page background, as talk.json sets it
BG = np.array([int(json.loads((REPO_ROOT / "app" / "static" / "talk.json").read_text())["background"][i:i + 2], 16)
               for i in (1, 3, 5)])
MIN_LAYER_CONTRAST = 1.08
MIN_TEXT_CONTRAST = 7.0
MAX_BACKDROP_UNDER_TEXT = 1.15
MIN_GAP = 40          # px at 1080p between the lowest content and the band

# Runs in the page: problems with the text of the slide that is showing.
CHECK_JS = """
() => {
  const out = [], stage = document.getElementById("stage").getBoundingClientRect();
  const de = document.documentElement;
  if (de.scrollWidth > innerWidth || de.scrollHeight > innerHeight) out.push("the page scrolls");
  const cur = document.querySelector(".slide.cur");
  const els = [...cur.querySelectorAll("h1, .line, .caption, .figcap, .credit, .footer, .lbl, .plabel")]
    .filter((e) => parseFloat(getComputedStyle(e).opacity) > 0.05 && e.textContent.trim() && e.getClientRects().length);
  const name = (e) => JSON.stringify(e.textContent.trim().slice(0, 40));
  const rects = els.map((e) => e.getBoundingClientRect());
  els.forEach((e, i) => {
    const r = rects[i];
    if (r.left < stage.left - 1 || r.top < stage.top - 1 || r.right > stage.right + 1 || r.bottom > stage.bottom + 1)
      out.push(`${name(e)} leaves the slide`);
    if (e.scrollWidth > e.clientWidth + 1) out.push(`${name(e)} is cut off`);
    for (let j = 0; j < i; j++) {
      const q = rects[j];
      if (r.left < q.right - 1 && q.left < r.right - 1 && r.top < q.bottom - 1 && q.top < r.bottom - 1)
        out.push(`${name(e)} overlaps ${name(els[j])}`);
    }
  });
  return out;
}
"""


# Runs in the page: every run of text on the slide that is showing (and the slide number), in viewport px, with its
# color. Line boxes of the text nodes themselves, so a bullet square or a bar beside the text is not part of it.
TEXT_JS = """
() => {
  const cur = document.querySelector(".slide.cur"), stage = document.getElementById("stage"), out = [];
  const opacity = (e) => { let o = 1; for (let a = e; a && a !== stage.parentElement; a = a.parentElement)
    o *= parseFloat(getComputedStyle(a).opacity); return o; };
  const r = document.createRange();
  for (const e of [...cur.querySelectorAll("*"), document.getElementById("hud")]) {
    const nodes = [...e.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim());
    if (!nodes.length || opacity(e) < 0.5 || getComputedStyle(e).visibility === "hidden") continue;
    const color = getComputedStyle(e).color.match(/[\\d.]+/g).slice(0, 3).map(Number);
    for (const n of nodes) {
      r.selectNodeContents(n);
      for (const q of r.getClientRects()) if (q.width > 1 && q.height > 1)
        out.push({ text: n.textContent.trim().slice(0, 40), color, box: [q.left, q.top, q.right, q.bottom],
                   hud: e.id === "hud" });
    }
  }
  return out;
}
"""


def _png(pg) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(pg.screenshot())).convert("RGB")).astype(np.int16)


def _lum(rgb: np.ndarray) -> np.ndarray:
    """WCAG relative luminance of sRGB pixels (..., 3) in 0..255."""
    c = rgb / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c @ np.array([0.2126, 0.7152, 0.0722])


def _ratio(a, b):
    return (np.maximum(a, b) + 0.05) / (np.minimum(a, b) + 0.05)


def _cut(img, box):
    """The pixels whose centers lie inside box (viewport px)."""
    h, w = img.shape[:2]
    x0, y0 = max(0, round(box[0])), max(0, round(box[1]))
    x1, y1 = min(w, round(box[2])), min(h, round(box[3]))
    return (slice(y0, y1), slice(x0, x1)) if x1 > x0 and y1 > y0 else None


def backdrop_checks(pg, label: str, stats: dict) -> list[str]:
    """The contrast, backdrop-under-text, overlap and terrain-height checks for the slide that is showing."""
    out = []
    texts = pg.evaluate(TEXT_JS)
    pg.evaluate("window.talk.view({ text: false })")
    behind = _png(pg)                                   # everything but the text
    pg.evaluate("window.talk.view({ text: false, backdrop: false })")
    behind_plain = _png(pg)                             # the same without the backdrop
    pg.evaluate("window.talk.view({ backdrop: false })")
    content = _png(pg)                                  # the slide alone
    pg.evaluate("window.talk.view({ content: false })")
    back = _png(pg)                                     # the backdrop alone
    info = pg.evaluate("window.talk.backdrop()")
    pg.evaluate("window.talk.view({})")

    lb, lp = _lum(behind), _lum(behind_plain)
    for t in texts:
        sl = _cut(behind, t["box"])
        if sl is None:
            continue
        lt = _lum(np.array(t["color"], dtype=float))
        c = float(_ratio(lb[sl], lt).min())
        if c < stats["min_contrast"][0]:
            stats["min_contrast"] = (c, f"{label}: {t['text']!r}")
        if c < MIN_TEXT_CONTRAST:
            out.append(f"{label}: {t['text']!r} is {c:.2f}:1 against what is behind it (needs {MIN_TEXT_CONTRAST}:1)")
        d = float(_ratio(lb[sl], lp[sl]).max())
        stats["max_under_text"] = max(stats["max_under_text"], d)
        if d > MAX_BACKDROP_UNDER_TEXT:
            out.append(f"{label}: the backdrop behind {t['text']!r} is {d:.2f}:1 against the plain page "
                       f"(at most {MAX_BACKDROP_UNDER_TEXT})")

    drawn = (np.abs(content - BG).max(axis=2) > 10)     # where the slide draws anything
    for t in texts:                                     # the slide number has its own solid background
        if t["hud"] and (sl := _cut(drawn, t["box"])) is not None:
            drawn[sl[0].start - 12:sl[0].stop + 12, sl[1].start - 16:sl[1].stop + 16] = False
    shows = (np.abs(back - BG).max(axis=2) > 6)         # where the backdrop is not the page color
    n = int((drawn & shows).sum())
    stats["overlap_px"] += n
    if n:
        ys, xs = np.nonzero(drawn & shows)
        out.append(f"{label}: the backdrop shows behind the slide's content at {n} px "
                   f"(x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()})")
    # one band: nothing but the clouds above its top, and its top well under the content
    h, w = back.shape[:2]
    scale = h / 1080
    others = shows.copy()
    for c in info["clouds"]:
        others[max(0, int(c[1]) - 2):int(np.ceil(c[3])) + 2, max(0, int(c[0]) - 2):int(np.ceil(c[2])) + 2] = False
    top = int(np.floor(info["band_top"])) - 1
    n_above = int(others[:max(0, top)].sum())
    if n_above:
        ys, xs = np.nonzero(others[:top])
        out.append(f"{label}: {n_above} backdrop px above the band's top (y {top}), at x {xs.min()}-{xs.max()}, "
                   f"y {ys.min()}-{ys.max()}")
    rows = np.nonzero(others.any(axis=1))[0]
    hud = np.zeros_like(drawn)
    for t in texts:
        if t["hud"] and (sl := _cut(drawn, t["box"])) is not None:
            hud[sl[0].start - 12:sl[0].stop + 12, sl[1].start - 16:sl[1].stop + 16] = True
    content_rows = np.nonzero((np.abs(content - BG).max(axis=2) > 10) & ~hud)[0]
    if len(rows) and len(content_rows):
        gap = (rows.min() - content_rows.max()) / scale
        stats["min_gap"] = min(stats["min_gap"], gap)
        if gap < MIN_GAP:
            out.append(f"{label}: the backdrop starts {gap:.0f} px under the lowest content (at least {MIN_GAP})")
    if info["terrain_top"] is not None and info["terrain_top"] < info["band_top"] - 0.5:
        out.append(f"{label}: terrain reaches y {info['terrain_top']:.0f}, above the band's top {info['band_top']:.0f}")
    stats["bands"].setdefault(label.split(" slide ")[1], {})[label.split(" ")[0]] = (
        f"band {info['band_px']:.0f} px" if info["mode"] == "band" else
        "thin glow" if info["mode"] == "thin" else info["mode"])
    return out


def layer_checks(pal: dict, stats: dict) -> list[str]:
    """Mountain colors: far to near, each darker than the one before and at least 1.08:1 from the background and
    from its neighbor."""
    rgb = lambda c: np.array([(c >> 16) & 255, (c >> 8) & 255, c & 255], dtype=float)
    bg, layers = _lum(rgb(pal["background"])), [_lum(rgb(c)) for c in pal["mountains"]]
    vs_bg = [float(_ratio(m, bg)) for m in layers]
    vs_next = [float(_ratio(a, b)) for a, b in zip(layers, layers[1:])]
    stats["layers"] = (vs_bg, vs_next)
    out = []
    if any(a <= b for a, b in zip(layers, layers[1:])):
        out.append("mountain layers: the farthest is not the lightest, then each darker")
    out += [f"mountain layer {k + 1} is {c:.3f}:1 from the background (at least {MIN_LAYER_CONTRAST})"
            for k, c in enumerate(vs_bg) if c < MIN_LAYER_CONTRAST]
    out += [f"mountain layers {k + 1} and {k + 2} are {c:.3f}:1 apart (at least {MIN_LAYER_CONTRAST})"
            for k, c in enumerate(vs_next) if c < MIN_LAYER_CONTRAST]
    return out


def launch(pw):
    """Chrome when installed; else the browser at TALK_CHROME; else Playwright's own Chromium."""
    args = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    path = os.environ.get("TALK_CHROME")
    if path:
        return pw.chromium.launch(executable_path=path, args=args)
    try:
        return pw.chromium.launch(channel="chrome", args=args)
    except Exception:
        return pw.chromium.launch(args=args)


def run(browser, url: str, out: Path | None = OUT, stats: dict | None = None) -> list[str]:
    """Every slide at every size; returns the problems found (empty = every check passed). stats, when given, gets
    the lowest text contrast, the largest backdrop change behind text, the overlap and the tallest terrain."""
    problems = []
    if stats is None:
        stats = {}
    stats.update(min_contrast=(99.0, ""), max_under_text=1.0, overlap_px=0, min_gap=9999.0, bands={}, layers=None)
    for w, h in SIZES:
        pg = browser.new_page(viewport={"width": w, "height": h})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url + "/talk")
        pg.wait_for_function("window.talk && window.talk.count > 0", timeout=30000)
        pg.wait_for_load_state("networkidle")
        n = pg.evaluate("window.talk.count")
        pg.evaluate("window.talk.freeze(12)")       # the same frame in every shot of a slide
        for i in range(n):
            pg.evaluate(f"window.talk.go({i})")     # all steps shown, no animation
            pg.wait_for_timeout(2200)               # the texture change on slide 9 and the fades
            for p in pg.evaluate(CHECK_JS):
                problems.append(f"{w}x{h} slide {i + 1}: {p}")
            if out is not None:
                d = out / f"{w}x{h}"
                d.mkdir(parents=True, exist_ok=True)
                pg.screenshot(path=str(d / f"slide_{i + 1:02d}.png"))
            problems += backdrop_checks(pg, f"{w}x{h} slide {i + 1}", stats)
            if stats["layers"] is None:
                problems += layer_checks(pg.evaluate("window.talk.backdrop().palette"), stats)
        problems += [f"{w}x{h}: page error: {e}" for e in errors]
        pg.close()
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="", help="a running app; without it the script starts one")
    a = ap.parse_args()
    stats: dict = {}
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = launch(pw)
        try:
            if a.url:
                problems = run(browser, a.url.rstrip("/"), stats=stats)
            else:
                import tempfile
                from tests.browser_util import app_server
                with tempfile.TemporaryDirectory() as tmp, app_server(Path(tmp) / "projects", Path(tmp)) as url:
                    problems = run(browser, url, stats=stats)
        finally:
            browser.close()
    print(f"Screenshots: {OUT}/<width>x<height>/slide_<nn>.png")
    print(f"Lowest text contrast: {stats['min_contrast'][0]:.2f}:1 ({stats['min_contrast'][1]})")
    print(f"Largest backdrop change behind text: {stats['max_under_text']:.3f}:1 (at most {MAX_BACKDROP_UNDER_TEXT})")
    print(f"Backdrop pixels behind slide content: {stats['overlap_px']}")
    if stats["layers"]:
        vs_bg, vs_next = stats["layers"]
        print("Mountain layers (far to near) against the background: " + ", ".join(f"{c:.2f}:1" for c in vs_bg)
              + "; between neighbors: " + ", ".join(f"{c:.2f}:1" for c in vs_next))
    print(f"Smallest gap between content and backdrop: {stats['min_gap']:.0f} px at 1080p (at least {MIN_GAP})")
    for k, v in sorted(stats["bands"].items(), key=lambda kv: int(kv[0])):
        print(f"  slide {int(k):2d}: " + ", ".join(f"{size} {what}" for size, what in v.items()))
    print("\n".join(problems) if problems else "Every check passed on every slide at both sizes.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

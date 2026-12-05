"""Screenshots and the text-fit check for the presentation page (/talk). No model calls.

    python3.11 -m tests.talk_shots                 # starts the app itself
    python3.11 -m tests.talk_shots --url http://127.0.0.1:8000   # uses a running app

For 1920x1080 and 1280x720 it opens every slide with all of its steps shown, saves
samples/talk/<width>x<height>/slide_<nn>.png (samples/ is git-ignored) and checks that no text leaves the 16:9
stage, is cut off, or overlaps other text, and that the page does not scroll. Exit code 1 when a check fails.
tests/test_talk.py runs the same check."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from app.config import REPO_ROOT

SIZES = ((1920, 1080), (1280, 720))
OUT = REPO_ROOT / "samples" / "talk"

# Runs in the page: problems with the text of the slide that is showing.
CHECK_JS = """
() => {
  const out = [], stage = document.getElementById("stage").getBoundingClientRect();
  const de = document.documentElement;
  if (de.scrollWidth > innerWidth || de.scrollHeight > innerHeight) out.push("the page scrolls");
  const cur = document.querySelector(".slide.cur");
  const els = [...cur.querySelectorAll("h1, .line, .caption, .figcap, .credit, .footer, .lbl")]
    .filter((e) => parseFloat(getComputedStyle(e).opacity) > 0.05 && e.textContent.trim());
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


def run(browser, url: str, out: Path | None = OUT) -> list[str]:
    """Every slide at every size; returns the problems found (empty = all text fits)."""
    problems = []
    for w, h in SIZES:
        pg = browser.new_page(viewport={"width": w, "height": h})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url + "/talk")
        pg.wait_for_function("window.talk && window.talk.count > 0", timeout=30000)
        pg.wait_for_load_state("networkidle")
        n = pg.evaluate("window.talk.count")
        for i in range(n):
            pg.evaluate(f"window.talk.go({i})")     # all steps shown, no animation
            pg.wait_for_timeout(2200)               # the texture change on slide 9 and the fades
            for p in pg.evaluate(CHECK_JS):
                problems.append(f"{w}x{h} slide {i + 1}: {p}")
            if out is not None:
                d = out / f"{w}x{h}"
                d.mkdir(parents=True, exist_ok=True)
                pg.screenshot(path=str(d / f"slide_{i + 1:02d}.png"))
        problems += [f"{w}x{h}: page error: {e}" for e in errors]
        pg.close()
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="", help="a running app; without it the script starts one")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = launch(pw)
        try:
            if a.url:
                problems = run(browser, a.url.rstrip("/"))
            else:
                import tempfile
                from tests.browser_util import app_server
                with tempfile.TemporaryDirectory() as tmp, app_server(Path(tmp) / "projects", Path(tmp)) as url:
                    problems = run(browser, url)
        finally:
            browser.close()
    print(f"Screenshots: {OUT}/<width>x<height>/slide_<nn>.png")
    print("\n".join(problems) if problems else "All text fits on every slide at both sizes.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

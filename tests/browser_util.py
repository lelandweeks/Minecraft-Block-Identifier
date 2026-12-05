"""Shared by the browser tests: the app on a free port with projects in a temporary folder and a $0 cap (no model
call can be made), and Chrome through Playwright. Tests skip when samples/projects/cherry_house, Playwright or Chrome
is absent."""
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from app.config import REPO_ROOT

CHERRY = REPO_ROOT / "samples" / "projects" / "cherry_house"
needs_cherry = pytest.mark.skipif(not (CHERRY / "project.json").is_file(), reason="samples/projects/cherry_house absent")


def copy_cherry(tmp_path):
    d = tmp_path / "projects"
    shutil.copytree(CHERRY, d / "cherry_house")
    return d


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def app_server(projects_dir, tmp_path, **env_extra):
    port = _free_port()
    env = {**os.environ, "PROJECTS_DIR": str(projects_dir), "APP_LEDGER": str(tmp_path / "ledger.json"),
           "APP_CEILING_USD": "0", "APP_DEMO": "0", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9", **env_extra}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=REPO_ROOT,
                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(url + "/api/projects", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("the app did not start")
        yield url
    finally:
        srv.terminate()
        srv.wait(10)


@contextlib.contextmanager
def chrome():
    sync_api = pytest.importorskip("playwright.sync_api")
    pw = sync_api.sync_playwright().start()
    try:
        try:
            browser = pw.chromium.launch(channel="chrome", args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:   # no Chrome on this machine
            pytest.skip(f"no browser: {e}")
        yield browser
        browser.close()
    finally:
        pw.stop()


def open_project(pg, name):
    pg.click("#openProj")
    pg.click(f'.plist button.row[data-name="{name}"]')
    pg.wait_for_function("project.shots.length > 0 && markers.length > 0", timeout=20000)
    assert pg.inner_text("#error") == ""

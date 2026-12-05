"""Pin the block pictures and textures this project sends to the model, so the disk cache stays valid.

Every identify request contains block pictures (call 1's shape examples, call 2's options) read from the local
asset folders of the separate `blocks` repo. When that repo moves to a commit with re-rendered pictures, every
request changes and no cached answer matches (it happened on 2026-12-05: commit 861b2c3a re-rendered 61 pictures,
oak_door among them, a shape example in every call 1). This copies the three folders as they were at PIN, read from
the blocks repo's git history (its working tree is not touched), into cache/assets_pinned/ (git-ignored: Mojang
assets are never committed). app/config.py uses the copy when it exists; BLOCK_RENDERS_DIR, BLOCK_TEXTURES_DIR and
FACE_TEXTURES_DIR still override it.

    python -m app.pin_assets
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tarfile

from app.config import BLOCKS_REPO, PINNED_DIR

PIN = "47dc5a5507489385280b961fc3399f6bc28a1e76"   # the blocks commit before 861b2c3a: what PRs #2-#11 ran with
FOLDERS = {"renders": "apps/web/public/renders/block", "textures": "apps/web/public/textures/block",
           "face": "apps/web/public/textures/face"}


def main() -> int:
    tmp = PINNED_DIR.with_name(PINNED_DIR.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    for name, path in FOLDERS.items():
        data = subprocess.run(["git", "-C", str(BLOCKS_REPO), "archive", "--format=tar", PIN, path],
                              check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp / "x", filter="data")
        (tmp / "x" / path).rename(tmp / name)
        print(f"{name}: {sum(1 for _ in (tmp / name).iterdir())} files")
    shutil.rmtree(tmp / "x")
    shutil.rmtree(PINNED_DIR, ignore_errors=True)
    tmp.rename(PINNED_DIR)
    print(f"Pinned at {PIN[:10]} in {PINNED_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

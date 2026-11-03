"""Record the emulator screen read-only, e.g. an in-game replay, for later analysis.

    python -m crharness.record OUT_DIR [--fps 4] [--max-s 420]

Waits until the screen leaves the home screen, saves half-resolution JPEG frames named by
time offset (e.g. 012.250.jpg) until it has been back on the home screen for 3 s, then
writes index.json with each frame's time and screen type. Never touches the game.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2

from . import vision as V
from .coach import connect_read_only


def load_frame(path: Path | str):
    """A recorded frame as RGB, like the live capture."""
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crharness.record")
    ap.add_argument("out")
    ap.add_argument("--fps", type=float, default=4.0)
    ap.add_argument("--max-s", type=float, default=420.0)
    ap.add_argument("--wait-s", type=float, default=1800.0, help="how long to wait for a non-home screen")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cr = connect_read_only()

    deadline = time.time() + args.wait_s
    while V.classify_screen(cr.frame(), cr.layout) == "home":
        if time.time() > deadline:
            print("no replay opened")
            return 1
        time.sleep(0.5)

    t0, period, index, home_since = time.time(), 1.0 / args.fps, [], None
    print("recording", flush=True)
    while time.time() - t0 < args.max_s:
        tick = time.time()
        img = cr.frame()
        screen = V.classify_screen(img, cr.layout)
        if screen == "home":
            home_since = home_since or tick
            if tick - home_since >= 3.0:
                break
        else:
            home_since = None
            name = f"{tick - t0:07.3f}.jpg"
            half = cv2.resize(img, (img.shape[1] // 2, img.shape[0] // 2))
            # frames are RGB; OpenCV writes BGR (load with load_frame to get RGB back)
            cv2.imwrite(str(out / name), cv2.cvtColor(half, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
            index.append({"t": round(tick - t0, 3), "file": name, "screen": screen})
        time.sleep(max(0.0, period - (time.time() - tick)))
    (out / "index.json").write_text(json.dumps(index, indent=0))
    print(f"saved {len(index)} frames over {time.time() - t0:.0f} s to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""MCP server that lets an LLM agent see and play any game: a Windows window or an Android app.

Run:  python -m gameharness serve [--profile NAME | --window TITLE | --exe NAME | --android SERIAL | --mumu N]
"""

from __future__ import annotations

import json
import os
import threading
import time

from mcp.server.mcpserver import Image, MCPServer

from .backends import HarnessError, list_targets as _list_targets
from .harness import GameHarness, connect as _connect, to_jpeg
from .profile import list_profiles

SETTLE_MS = int(os.environ.get("GH_SETTLE_MS", "250"))

INSTRUCTIONS = """
You can see and control a game: a Windows window or an Android app.

Start: `list_targets` shows open windows, Android devices and saved profiles. `connect` to
one (by profile name, window title, exe name, or Android serial). The connect result
carries the game's profile: notes, named keys and points, and saved image templates. Read
the notes; they are what you (or someone) learned about this game before.

COORDINATES are pixels in the screenshot `look` returns (the "view"), origin top-left.
Every tool takes and returns view coordinates. `look(grid=True)` labels lines every 50-100
px; `zoom(x, y, w, h)` shows a region at full resolution for small text, with grid labels
still in view coordinates.

ACTIONS: click, drag, hover, scroll, press (keys like "w", "space", "ctrl+s", "shift+f5",
or a profile key name), key_down/key_up (hold to walk), type_text, mouse_move (relative,
for turning a 3D camera). Action tools return a fresh screenshot unless look_after=False.

TIMING: the game keeps running while you think, and each of your turns takes seconds. Batch
anything time-sensitive into one `sequence` call: e.g. [{"down": "w"}, {"wait": 1.5},
{"press": "space"}, {"up": "w"}]. Use wait_for_change / wait_for_still / wait_for_image
instead of guessing how long loading or animations take.

LEARNING: when you find something reusable, save it in the profile so it is there next
time: `remember_point` (a button position), `remember_key` (what a key does),
`save_template` + `find_image` (an icon or button you can locate wherever it moves),
`set_notes` (controls, goals, menus, what worked). Keep notes concise and current.
"""

mcp = MCPServer("game", instructions=INSTRUCTIONS)

_h: GameHarness | None = None
_lock = threading.Lock()


def _harness() -> GameHarness:
    global _h
    with _lock:
        if _h is None:
            start = _startup_target()
            if start is None:
                raise HarnessError("not connected; call list_targets, then connect")
            _h = _connect(**start)
        return _h


def _startup_target() -> dict | None:
    if os.environ.get("GH_PROFILE"):
        return {"profile": os.environ["GH_PROFILE"]}
    if os.environ.get("GH_TARGET"):
        return {"target": json.loads(os.environ["GH_TARGET"])}
    return None


def _shot(note: str = "", grid: bool = False) -> list:
    img = _harness().look(grid=grid)
    return [Image(data=to_jpeg(img), format="jpeg"), f"{note}{' | ' if note else ''}view {img.width}x{img.height}"]


def _after(note: str, look_after: bool) -> list | dict:
    if not look_after:
        return {"ok": True, "done": note}
    time.sleep(SETTLE_MS / 1000)
    return _shot(note)


# ------------------------------------------------------------------ session

@mcp.tool()
def list_targets() -> dict:
    """Open windows (title, exe, size), Android devices on adb, and saved game profiles."""
    t = _list_targets()
    t["windows"] = [w for w in t["windows"] if (w["width"] > 1 and w["height"] > 1) or w["minimized"]]
    t["profiles"] = list_profiles()
    return t


@mcp.tool()
def connect(profile: str | None = None, window_title: str | None = None, exe: str | None = None,
            android_serial: str | None = None, mumu_instance: int | None = None,
            package: str | None = None, capture: str | None = None) -> dict:
    """Attach to a game. Give a saved profile name, or a window (title substring and/or exe
    name), or an Android device (adb serial, or MuMu instance number) plus optionally the
    app package to launch. capture: auto (default), printwindow or screen (window only)."""
    global _h
    if window_title or exe:
        target = {"type": "window", "title": window_title, "exe": exe}
        if capture:
            target["capture"] = capture
    elif android_serial or mumu_instance is not None:
        target = {"type": "android", "serial": android_serial, "instance": mumu_instance or 0}
        if package:
            target["package"] = package
    else:
        target = None
    if not target and not profile:
        raise HarnessError("give a profile, a window_title/exe, or an android_serial/mumu_instance")
    with _lock:
        if _h is not None:
            _h.close()
            _h = None
        _h = _connect(target=target, profile=profile)
    return _h.describe()


@mcp.tool()
def status() -> dict:
    """The connected target, view size and the game's profile (notes, keys, points, templates)."""
    return _harness().describe()


# --------------------------------------------------------------- perception

@mcp.tool(structured_output=False)
def look(grid: bool = False) -> list:
    """Screenshot of the game. grid=True overlays labelled coordinate lines."""
    return _shot(grid=grid)


@mcp.tool(structured_output=False)
def zoom(x: float, y: float, w: float, h: float, grid: bool = True) -> list:
    """Region (x, y, w, h) of the view at full resolution, for small text and detail.
    Grid labels stay in view coordinates."""
    img = _harness().zoom(x, y, w, h, grid=grid)
    return [Image(data=to_jpeg(img, 90), format="jpeg"), f"zoom of ({x}, {y}, {w}, {h})"]


@mcp.tool()
def find_image(name: str, threshold: float = 0.85) -> dict:
    """Where a saved template appears on screen now: centres (x, y) and sizes in view
    coordinates, best match first. Lower threshold (e.g. 0.75) if it misses."""
    return {"matches": _harness().find(name, threshold)}


# ------------------------------------------------------------------ actions

@mcp.tool(structured_output=False)
def click(x: float | None = None, y: float | None = None, point: str | None = None, button: str = "left",
          count: int = 1, hold_ms: int = 0, look_after: bool = True):
    """Click at (x, y), or at a named profile point. button: left/right/middle; count=2
    double-clicks; hold_ms > 0 is a long press."""
    g = _harness()
    if point:
        x, y = g.point(point)
    if x is None or y is None:
        raise HarnessError("give x and y, or a point name")
    g.click(x, y, button, count, hold_ms)
    return _after(f"clicked {x:.0f},{y:.0f}", look_after)


@mcp.tool(structured_output=False)
def click_image(name: str, threshold: float = 0.85, button: str = "left", look_after: bool = True):
    """Find a saved template and click the best match."""
    g = _harness()
    hits = g.find(name, threshold)
    if not hits:
        return {"ok": False, "reason": f"{name!r} not on screen (threshold {threshold})"}
    g.click(hits[0]["x"], hits[0]["y"], button)
    return _after(f"clicked {name} at {hits[0]['x']},{hits[0]['y']} (score {hits[0]['score']})", look_after)


@mcp.tool(structured_output=False)
def drag(x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300, button: str = "left",
         look_after: bool = True):
    """Press at (x1, y1), move to (x2, y2) over duration_ms, release. Also swipes on Android."""
    _harness().drag(x1, y1, x2, y2, duration_ms, button)
    return _after(f"dragged {x1:.0f},{y1:.0f} -> {x2:.0f},{y2:.0f}", look_after)


@mcp.tool(structured_output=False)
def hover(x: float, y: float, look_after: bool = True):
    """Move the mouse pointer to (x, y) without clicking (tooltips, hover menus). Windows only."""
    _harness().hover(x, y)
    return _after(f"hovering {x:.0f},{y:.0f}", look_after)


@mcp.tool(structured_output=False)
def scroll(x: float, y: float, amount: int = -3, look_after: bool = True):
    """Scroll at (x, y): negative scrolls down, positive up, in wheel notches."""
    _harness().scroll(x, y, amount)
    return _after(f"scrolled {amount}", look_after)


@mcp.tool(structured_output=False)
def press(keys: str, hold_ms: int = 60, repeat: int = 1, look_after: bool = True):
    """Press a key or chord: "e", "space", "enter", "esc", "ctrl+s", "shift+tab", "f5", "up",
    or a profile key name. hold_ms holds it down (e.g. 800 to walk a bit). On Android: back,
    home, enter, letters, digits, arrows."""
    _harness().press(keys, hold_ms, repeat)
    return _after(f"pressed {keys}", look_after)


@mcp.tool()
def key_down(keys: str) -> dict:
    """Hold a key (or chord) down until key_up or release_keys. Windows only."""
    _harness().key_down(keys)
    return {"held": keys}


@mcp.tool()
def key_up(keys: str) -> dict:
    """Release keys held with key_down."""
    _harness().key_up(keys)
    return {"released": keys}


@mcp.tool()
def release_keys() -> dict:
    """Release every key held with key_down."""
    _harness().backend.release_all()
    return {"ok": True}


@mcp.tool(structured_output=False)
def type_text(text: str, look_after: bool = True):
    """Type literal text into whatever has focus (names, chat boxes, search fields)."""
    _harness().type_text(text)
    return _after(f"typed {len(text)} chars", look_after)


@mcp.tool(structured_output=False)
def mouse_move(dx: int, dy: int, duration_ms: int = 150, look_after: bool = True):
    """Relative mouse motion in raw counts, spread over duration_ms: turns the camera in
    mouse-look games (+dx right, +dy down). Calibrate: try 200 and see how far it turns."""
    _harness().mouse_move(dx, dy, duration_ms)
    return _after(f"moved mouse {dx},{dy}", look_after)


@mcp.tool(structured_output=False)
def sequence(steps: list[dict], look_after: bool = True):
    """Run actions back to back with no round trip, for anything timing-sensitive. Steps:
    {"click": [x, y] | "point", "button", "count", "hold_ms"}, {"drag": [x1, y1, x2, y2], "duration_ms"},
    {"hover": [x, y]}, {"press": "keys", "hold_ms", "repeat"}, {"down": "keys"}, {"up": "keys"},
    {"type": "text"}, {"scroll": [x, y, amount]}, {"move": [dx, dy], "duration_ms"}, {"wait": seconds}.
    Keys still held at the end are released."""
    done = _harness().run(steps)
    return _after(f"ran {len(done)} steps", look_after)


@mcp.tool(structured_output=False)
def wait(seconds: float = 1.0, look_after: bool = True):
    """Let the game run for up to 30 s."""
    time.sleep(max(0.0, min(seconds, 30.0)))
    return _shot(f"waited {seconds}s") if look_after else {"ok": True}


@mcp.tool()
def wait_for_change(timeout: float = 5.0, threshold: float = 0.02, x: float | None = None, y: float | None = None,
                    w: float | None = None, h: float | None = None) -> dict:
    """Block (max 60 s) until the screen, or region (x, y, w, h), changes: a menu opened,
    a turn ended. threshold is the share of pixels that must change."""
    region = (x, y, w, h) if None not in (x, y, w, h) else None
    return _harness().wait_for_change(min(timeout, 60.0), threshold, region)


@mcp.tool()
def wait_for_still(timeout: float = 10.0, quiet_s: float = 0.5) -> dict:
    """Block (max 60 s) until the screen stops changing for quiet_s: loading or an animation finished."""
    return _harness().wait_for_still(min(timeout, 60.0), quiet_s)


@mcp.tool()
def wait_for_image(name: str, timeout: float = 10.0, threshold: float = 0.85, gone: bool = False) -> dict:
    """Block (max 60 s) until a saved template appears (or, gone=True, disappears)."""
    return _harness().wait_for_image(name, min(timeout, 60.0), threshold, gone)


@mcp.tool()
def launch_app(package: str) -> dict:
    """Android: start an installed app by package name (e.g. com.example.game)."""
    b = _harness().backend
    if not hasattr(b, "launch"):
        raise HarnessError("launch_app is for Android targets")
    b.launch(package)
    return {"launched": package}


# ----------------------------------------------------------------- learning

@mcp.tool()
def save_template(name: str, x: float, y: float, w: float, h: float) -> dict:
    """Save region (x, y, w, h) of the current view as an image template named `name`, so
    find_image / click_image / wait_for_image can locate it later. Crop tightly around
    something distinctive that does not animate."""
    return _harness().save_template(name, x, y, w, h)


@mcp.tool()
def forget_template(name: str) -> dict:
    """Delete a saved template."""
    return {"removed": _harness().forget_template(name)}


@mcp.tool()
def remember_point(name: str, x: float, y: float) -> dict:
    """Save a named position (stored relative to the view size) for click(point=name)."""
    return _harness().set_point(name, x, y)


@mcp.tool()
def remember_key(action: str, keys: str) -> dict:
    """Save what a key does, e.g. remember_key("jump", "space"); then press("jump") works."""
    return _harness().set_key(action, keys)


@mcp.tool()
def set_notes(notes: str) -> dict:
    """Replace the game's notes (controls, goals, menus, tactics that worked). Shown on connect."""
    return _harness().set_notes(notes)


def main() -> None:
    try:
        mcp.run("stdio")
    finally:
        if _h is not None:
            _h.close()


if __name__ == "__main__":
    main()

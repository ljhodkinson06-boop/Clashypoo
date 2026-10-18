"""GameHarness: one backend plus the agent-facing view of it.

Agents work in the *view* frame: the screenshot `look` returns, scaled so its longest
side is at most `max_side` pixels. Every coordinate a caller passes in is in that frame
and is converted to backend pixels here, and every coordinate returned is in it too.
"""

from __future__ import annotations

import io
import json
import time
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import keys as K
from .backends import Backend, HarnessError
from .profile import Profile

DEFAULT_MAX_SIDE = 1280


@dataclass
class Match:
    x: int
    y: int
    w: int
    h: int
    score: float

    def to_dict(self) -> dict:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "score": round(self.score, 3)}


def change_fraction(a: np.ndarray, b: np.ndarray) -> float:
    """Share of pixels that visibly differ between two frames (compared at low resolution)."""
    size = (160, max(1, round(160 * a.shape[0] / a.shape[1])))
    ga = cv2.cvtColor(cv2.resize(a, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    gb = cv2.cvtColor(cv2.resize(b, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    return float((cv2.absdiff(ga, gb) > 24).mean())


def match_template(frame: np.ndarray, tpl: np.ndarray, threshold: float, limit: int = 20) -> list[Match]:
    """All places tpl appears in frame with normalised correlation >= threshold, best first,
    overlapping hits removed. Coordinates are tpl centres in frame pixels."""
    th, tw = tpl.shape[:2]
    if th > frame.shape[0] or tw > frame.shape[1]:
        return []
    if tpl.reshape(-1, tpl.shape[-1]).std(axis=0).max() < 3:
        # Correlation is undefined for a flat template (a solid button): it "matches" every
        # flat patch. Compare colours instead.
        res = 1.0 - cv2.matchTemplate(frame, tpl, cv2.TM_SQDIFF_NORMED)
    else:
        res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
    res = np.nan_to_num(res, nan=0.0)  # flat image regions give NaN
    ys, xs = np.where(res >= threshold)
    order = np.argsort(-res[ys, xs])
    found: list[Match] = []
    for i in order:
        x, y = int(xs[i]), int(ys[i])
        if any(abs(x - m.x) < tw / 2 and abs(y - m.y) < th / 2 for m in found):
            continue
        found.append(Match(x, y, tw, th, float(res[y, x])))
        if len(found) >= limit:
            break
    return [Match(m.x + tw // 2, m.y + th // 2, tw, th, m.score) for m in found]


def draw_grid(img: Image.Image, step: int) -> Image.Image:
    """Overlay labelled lines every `step` pixels so an agent can read off coordinates."""
    base = img.convert("RGBA")
    over = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    w, h = base.size
    for x in range(step, w, step):
        d.line([(x, 0), (x, h)], fill=(255, 0, 255, 110), width=1)
        d.rectangle([x + 1, 1, x + 7 * len(str(x)) + 3, 12], fill=(0, 0, 0, 160))
        d.text((x + 3, 1), str(x), fill=(255, 255, 255, 255))
    for y in range(step, h, step):
        d.line([(0, y), (w, y)], fill=(255, 0, 255, 110), width=1)
        d.rectangle([1, y + 1, 7 * len(str(y)) + 3, y + 12], fill=(0, 0, 0, 160))
        d.text((3, y + 1), str(y), fill=(255, 255, 255, 255))
    return Image.alpha_composite(base, over).convert("RGB")


def to_jpeg(img: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


class GameHarness:
    def __init__(self, backend: Backend, profile: Profile | None = None, max_side: int | None = None):
        self.backend = backend
        self.profile = profile or Profile.scratch(backend.describe().get("title") or backend.kind, {})
        self.max_side = max_side or self.profile.max_side or DEFAULT_MAX_SIDE
        self.last_frame: np.ndarray | None = None

    # ------------------------------------------------------------ frames
    @property
    def scale(self) -> float:
        """View pixels per backend pixel."""
        w, h = self.backend.size()
        return min(1.0, self.max_side / max(w, h, 1))

    def view_size(self) -> tuple[int, int]:
        w, h = self.backend.size()
        s = self.scale
        return round(w * s), round(h * s)

    def to_backend(self, x: float, y: float) -> tuple[float, float]:
        s = self.scale
        return x / s, y / s

    def to_view(self, x: float, y: float) -> tuple[int, int]:
        s = self.scale
        return round(x * s), round(y * s)

    def frame(self) -> np.ndarray:
        self.last_frame = self.backend.screenshot()
        return self.last_frame

    def look(self, grid: bool | int = False) -> Image.Image:
        """The current frame at view scale, optionally with a coordinate grid (True or a step in px)."""
        frame = self.frame()
        img = Image.fromarray(frame)
        vw, vh = self.view_size()
        if img.size != (vw, vh):
            img = img.resize((vw, vh), Image.LANCZOS)
        if grid:
            step = grid if isinstance(grid, int) and grid > 1 else (100 if max(vw, vh) >= 800 else 50)
            img = draw_grid(img, step)
        return img

    def zoom(self, x: float, y: float, w: float, h: float, grid: bool = False) -> Image.Image:
        """A region of the view at full backend resolution (up to 4x), for reading small text.

        Grid labels on the zoomed image are in view coordinates, so they can be clicked directly.
        """
        frame = self.frame()
        x0, y0 = self.to_backend(x, y)
        x1, y1 = self.to_backend(x + w, y + h)
        fh, fw = frame.shape[:2]
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        x1, y1 = min(fw, int(np.ceil(x1))), min(fh, int(np.ceil(y1)))
        if x1 <= x0 or y1 <= y0:
            raise HarnessError("zoom region is empty or off-screen")
        crop = Image.fromarray(frame[y0:y1, x0:x1])
        up = min(4.0, 1024 / max(crop.size))
        if up > 1:
            crop = crop.resize((round(crop.width * up), round(crop.height * up)), Image.LANCZOS)
        if grid:
            crop = self._zoom_grid(crop, x, y, w, h)
        return crop

    @staticmethod
    def _zoom_grid(img: Image.Image, x: float, y: float, w: float, h: float) -> Image.Image:
        base = img.convert("RGBA")
        over = Image.new("RGBA", base.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(over)
        sx, sy = base.width / w, base.height / h
        step = max(5, int(round(max(w, h) / 10 / 5)) * 5)
        for vx in range(int(np.ceil(x / step)) * step, int(x + w), step):
            px = (vx - x) * sx
            d.line([(px, 0), (px, base.height)], fill=(255, 0, 255, 110))
            d.text((px + 3, 1), str(vx), fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
        for vy in range(int(np.ceil(y / step)) * step, int(y + h), step):
            py = (vy - y) * sy
            d.line([(0, py), (base.width, py)], fill=(255, 0, 255, 110))
            d.text((3, py + 1), str(vy), fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
        return Image.alpha_composite(base, over).convert("RGB")

    # ----------------------------------------------------------- actions
    def keys_for(self, spec: str) -> list[str]:
        """A key spec, or the name of one of the profile's key actions."""
        return K.parse(self.profile.keys.get(spec, spec))

    def point(self, name: str) -> tuple[int, int]:
        """A named profile point in view coordinates."""
        if name not in self.profile.points:
            raise HarnessError(f"no point {name!r}; known: {', '.join(self.profile.points) or 'none'}")
        fx, fy = self.profile.points[name]
        vw, vh = self.view_size()
        return round(fx * vw), round(fy * vh)

    def click(self, x: float, y: float, button: str = "left", count: int = 1, hold_ms: int = 0) -> None:
        self.backend.click(*self.to_backend(x, y), button=button, count=count, hold_ms=hold_ms)

    def drag(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300, button: str = "left") -> None:
        self.backend.drag(*self.to_backend(x1, y1), *self.to_backend(x2, y2), duration_ms=duration_ms, button=button)

    def hover(self, x: float, y: float) -> None:
        self.backend.mouse_to(*self.to_backend(x, y))

    def scroll(self, x: float, y: float, amount: int) -> None:
        self.backend.scroll(*self.to_backend(x, y), amount)

    def press(self, spec: str, hold_ms: int = 60, repeat: int = 1) -> None:
        keys = self.keys_for(spec)
        for i in range(max(1, repeat)):
            self.backend.press(keys, hold_ms)
            if i + 1 < repeat:
                time.sleep(0.05)

    def key_down(self, spec: str) -> None:
        self.backend.key_down(self.keys_for(spec))

    def key_up(self, spec: str) -> None:
        self.backend.key_up(self.keys_for(spec))

    def type_text(self, text: str) -> None:
        self.backend.type_text(text)

    def mouse_move(self, dx: int, dy: int, duration_ms: int = 0) -> None:
        """Relative motion in raw mouse counts, spread over duration_ms (camera turns)."""
        steps = max(1, duration_ms // 10)
        done_x = done_y = 0
        for i in range(1, steps + 1):
            tx, ty = round(dx * i / steps), round(dy * i / steps)
            if tx != done_x or ty != done_y:
                self.backend.mouse_move(tx - done_x, ty - done_y)
            done_x, done_y = tx, ty
            if steps > 1:
                time.sleep(duration_ms / 1000 / steps)

    def run(self, steps: list[dict]) -> list[str]:
        """Run a list of actions back to back, with no agent round trip between them.

        Keys held with "down" and not released are released at the end. Stops at the
        first failing step and reports which.
        """
        done: list[str] = []
        try:
            for i, step in enumerate(steps):
                try:
                    done.append(self._step(step))
                except (HarnessError, ValueError, KeyError, TypeError) as e:
                    raise HarnessError(f"step {i} {step}: {e}; completed: {done}") from e
        finally:
            self.backend.release_all()
        return done

    def _step(self, s: dict) -> str:
        opts = {k: s[k] for k in ("button", "count", "hold_ms", "duration_ms", "repeat") if k in s}
        if "click" in s:
            x, y = self.point(s["click"]) if isinstance(s["click"], str) else s["click"]
            self.click(x, y, **{k: v for k, v in opts.items() if k in ("button", "count", "hold_ms")})
            return f"click {x},{y}"
        if "drag" in s:
            self.drag(*s["drag"], **{k: v for k, v in opts.items() if k in ("button", "duration_ms")})
            return f"drag {s['drag']}"
        if "hover" in s:
            x, y = self.point(s["hover"]) if isinstance(s["hover"], str) else s["hover"]
            self.hover(x, y)
            return f"hover {x},{y}"
        if "press" in s:
            self.press(s["press"], **{k: v for k, v in opts.items() if k in ("hold_ms", "repeat")})
            return f"press {s['press']}"
        if "down" in s:
            self.key_down(s["down"])
            return f"down {s['down']}"
        if "up" in s:
            self.key_up(s["up"])
            return f"up {s['up']}"
        if "type" in s:
            self.type_text(s["type"])
            return f"type {len(s['type'])} chars"
        if "scroll" in s:
            self.scroll(*s["scroll"])
            return f"scroll {s['scroll']}"
        if "move" in s:
            self.mouse_move(*s["move"], duration_ms=int(s.get("duration_ms", 0)))
            return f"move {s['move']}"
        if "wait" in s:
            time.sleep(max(0.0, min(float(s["wait"]), 30.0)))
            return f"wait {s['wait']}"
        raise HarnessError("unknown step; use one of click, drag, hover, press, down, up, type, scroll, move, wait")

    # --------------------------------------------------------- waiting
    def wait_for_change(self, timeout: float = 5.0, threshold: float = 0.02,
                        region: tuple[float, float, float, float] | None = None) -> dict:
        """Block until the frame (or a view-frame region x, y, w, h) changes by `threshold`."""
        crop = self._cropper(region)
        before = crop(self.frame())
        start = time.time()
        frac = 0.0
        while time.time() - start < timeout:
            time.sleep(0.1)
            frac = change_fraction(before, crop(self.frame()))
            if frac >= threshold:
                return {"changed": True, "after_s": round(time.time() - start, 2), "fraction": round(frac, 3)}
        return {"changed": False, "after_s": round(time.time() - start, 2), "fraction": round(frac, 3)}

    def wait_for_still(self, timeout: float = 10.0, quiet_s: float = 0.5, threshold: float = 0.005) -> dict:
        """Block until the screen stops changing for quiet_s (animations/loading finished)."""
        start = time.time()
        prev = self.frame()
        still_since = time.time()
        while time.time() - start < timeout:
            time.sleep(0.1)
            cur = self.frame()
            if change_fraction(prev, cur) >= threshold:
                still_since = time.time()
            prev = cur
            if time.time() - still_since >= quiet_s:
                return {"still": True, "after_s": round(time.time() - start, 2)}
        return {"still": False, "after_s": round(time.time() - start, 2)}

    def _cropper(self, region):
        if region is None:
            return lambda f: f
        x, y, w, h = region
        x0, y0 = (int(v) for v in self.to_backend(x, y))
        x1, y1 = (int(np.ceil(v)) for v in self.to_backend(x + w, y + h))
        return lambda f: f[max(0, y0):y1, max(0, x0):x1]

    # ------------------------------------------------------- templates
    def _index_path(self):
        return self.profile.templates_dir / "index.json"

    def _index(self) -> dict:
        p = self._index_path()
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def save_template(self, name: str, x: float, y: float, w: float, h: float) -> dict:
        """Remember a view-frame region of the current screen (a button, an icon) as `name`."""
        if not name or any(c in name for c in '\\/:*?"<>|'):
            raise HarnessError(f"bad template name {name!r}")
        frame = self.frame()
        tpl = self._cropper((x, y, w, h))(frame)
        if tpl.size == 0 or min(tpl.shape[:2]) < 4:
            raise HarnessError("template region is too small or off-screen")
        d = self.profile.templates_dir
        d.mkdir(parents=True, exist_ok=True)
        Image.fromarray(tpl).save(d / f"{name}.png")
        idx = self._index()
        fh, fw = frame.shape[:2]
        idx[name] = {"frame": [fw, fh]}
        self._index_path().write_text(json.dumps(idx, indent=2) + "\n", encoding="utf-8")
        return {"name": name, "size": [tpl.shape[1], tpl.shape[0]], "folder": str(d)}

    def list_templates(self) -> list[str]:
        d = self.profile.templates_dir
        return sorted(p.stem for p in d.glob("*.png")) if d.is_dir() else []

    def forget_template(self, name: str) -> bool:
        p = self.profile.templates_dir / f"{name}.png"
        if not p.is_file():
            return False
        p.unlink()
        idx = self._index()
        if idx.pop(name, None) is not None:
            self._index_path().write_text(json.dumps(idx, indent=2) + "\n", encoding="utf-8")
        return True

    def _template(self, name: str, frame: np.ndarray) -> np.ndarray:
        p = self.profile.templates_dir / f"{name}.png"
        if not p.is_file():
            raise HarnessError(f"no template {name!r}; known: {', '.join(self.list_templates()) or 'none'}")
        tpl = np.asarray(Image.open(p).convert("RGB"))
        saved = self._index().get(name, {}).get("frame")
        if saved and saved[0] != frame.shape[1]:
            f = frame.shape[1] / saved[0]  # window was resized since the template was taken
            tpl = cv2.resize(tpl, (max(1, round(tpl.shape[1] * f)), max(1, round(tpl.shape[0] * f))),
                             interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
        return tpl

    def find(self, name: str, threshold: float = 0.85, region=None, frame: np.ndarray | None = None) -> list[dict]:
        """Where template `name` is on screen, best first, as view-frame centres and sizes."""
        frame = self.frame() if frame is None else frame
        tpl = self._template(name, frame)
        ox = oy = 0
        if region is not None:
            x0, y0 = (max(0, int(v)) for v in self.to_backend(region[0], region[1]))
            frame = self._cropper(region)(frame)
            ox, oy = x0, y0
        s = self.scale
        return [
            {"x": round((m.x + ox) * s), "y": round((m.y + oy) * s), "w": round(m.w * s), "h": round(m.h * s),
             "score": round(m.score, 3)}
            for m in match_template(frame, tpl, threshold)
        ]

    def wait_for_image(self, name: str, timeout: float = 10.0, threshold: float = 0.85, gone: bool = False) -> dict:
        """Block until template `name` appears (or, with gone=True, disappears)."""
        start = time.time()
        while True:
            hits = self.find(name, threshold)
            if bool(hits) != gone:
                return {"ok": True, "after_s": round(time.time() - start, 2), "matches": hits[:5]}
            if time.time() - start >= timeout:
                return {"ok": False, "after_s": round(time.time() - start, 2), "matches": hits[:5]}
            time.sleep(0.15)

    # ---------------------------------------------------------- profile
    def set_point(self, name: str, x: float, y: float) -> dict:
        vw, vh = self.view_size()
        self.profile.points[name] = [round(x / vw, 4), round(y / vh, 4)]
        return {"saved": str(self.profile.save()), "point": name}

    def set_key(self, action: str, spec: str) -> dict:
        K.parse(spec)
        self.profile.keys[action] = spec
        return {"saved": str(self.profile.save()), "key": action}

    def set_notes(self, notes: str) -> dict:
        self.profile.notes = notes
        return {"saved": str(self.profile.save())}

    def describe(self) -> dict:
        vw, vh = self.view_size()
        return {
            "target": self.backend.describe(),
            "view": [vw, vh],
            "profile": self.profile.name,
            "profile_saved": bool(self.profile.folder),
            "notes": self.profile.notes,
            "keys": self.profile.keys,
            "points": list(self.profile.points),
            "templates": self.list_templates(),
        }

    def close(self) -> None:
        self.backend.close()


def _default_name(backend: Backend) -> str:
    d = backend.describe()
    if d.get("exe"):
        return d["exe"].rsplit(".", 1)[0]
    return d.get("package") or d.get("title") or d.get("serial") or backend.kind


def connect(target: dict | None = None, profile: str | Profile | None = None, max_side: int | None = None) -> GameHarness:
    """Open a target and attach its profile.

    With a profile, its saved target is used unless `target` overrides it. Without one, a
    profile already saved for this game (by exe or package name) is picked up, so what an
    agent learned last time is there again; otherwise a new one starts unsaved.
    """
    from .backends import open_target
    from .profile import profiles_root, slug

    prof = Profile.load(profile) if isinstance(profile, (str, bytes)) or hasattr(profile, "__fspath__") else profile
    target = target or (prof.target if prof else None)
    if not target:
        raise HarnessError("no target: pass one, or a profile that has one")
    backend = open_target(target)
    if prof is None:
        name = _default_name(backend)
        existing = profiles_root() / slug(name) / "profile.json"
        prof = Profile.load(existing) if existing.is_file() else Profile.scratch(name, dict(target))
    elif not prof.target:
        prof.target = dict(target)
    return GameHarness(backend, prof, max_side)

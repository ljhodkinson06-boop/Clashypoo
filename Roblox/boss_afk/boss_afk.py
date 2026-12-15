"""AFK dodger for the Roblox "Shadow of The World" guardian fight.

The boss names every attack in a red banner under its health bar:
    BARRAGE - GET BEHIND IT!   DASH STRIKE - SIDESTEP!   TIME STOP - MOVE!   SLAM - STEP BACK!
This script watches only that banner (template matching on screen pixels) and the VICTORY
popup's green CLAIM button. It keeps the character moving the whole time, so the game keeps
counting your damage, runs a dodge as soon as a banner appears, and walks back to where you
started afterwards.

Nothing is injected into Roblox. It reads the screen and presses W/A/S/D like a keyboard.
Keys only go out while the Roblox window is in front: alt-tab away and it lets go of everything.

Hotkeys:  F6 = pause / resume     F7 = quit
Run:      python boss_afk.py               (or "Run Boss AFK.bat"): walk a circle, hold M1, claim
          python boss_afk.py --dodge       (old mode: read the attack banners and dodge)
          python boss_afk.py --try slam    (runs one dodge 3 s after you click into Roblox)
          python boss_afk.py --watch       (only prints what it sees, presses nothing)
"""

from __future__ import annotations

import argparse
import ctypes
import json
import random
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
SNAP_DIR = HERE / "arena_check"
ATTACKS = ("barrage", "dash", "timestop", "slam")
NAMES = {"barrage": "BARRAGE", "dash": "DASH STRIKE", "timestop": "TIME STOP", "slam": "SLAM"}

DEFAULT_CONFIG = {
    "latency_ms": 289,
    "dodges": {
        "barrage": {"legs": [["side", 0.55], ["w", 1.0], ["other", 0.55]], "wiggle": "ad", "hold_extra": 0.4},
        "dash": {"legs": [["side", 0.9]], "wiggle": "ws", "hold_extra": 0.3},
        "timestop": {"legs": [], "wiggle": "fast", "hold_extra": 0.5},
        "slam": {"legs": [["s", 1.1]], "wiggle": "ad", "hold_extra": 0.4},
    },
    "attack": {
        "enabled": True,
        "clicks_per_second": 8,
        "hold_ms": 30,
        "aim": [0.5, 0.45],
        "while_dodging": False,
    },
    "arena": {
        "enabled": True,
        "feet": [0.48, 0.57],
        "centre_deadzone": 0.25,
        "check_every": 0.25,
    },
    "circle": {
        "shape": "square",
        "step": 0.4,
        "clockwise": True,
        "correct": False,
        "correct_gain": 2.5,
        "correct_deadzone": 0.03,
        "max_correction": 0.4,
    },
    "idle_step": 0.3,
    "home_tolerance": 0.25,
    "claim_check_every": 0.5,
    "match_threshold": 0.72,
    "ui_scale": None,
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        for k, v in user.items():
            if k == "dodges":
                for a, d in v.items():
                    cfg["dodges"].setdefault(a, {}).update(d)
            elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            elif not k.startswith("_"):
                cfg[k] = v
    return cfg


def save_ui_scale(scale: float) -> None:
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    data["ui_scale"] = round(scale, 3)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ============================================================== vision (pure, testable)

def redness(bgr: np.ndarray) -> np.ndarray:
    """How much red beats green/blue. The banner text lights up; purple/orange VFX mostly don't."""
    f = bgr.astype(np.int16)
    return np.clip(f[..., 2] - np.maximum(f[..., 1], f[..., 0]), 0, 255).astype(np.uint8)


# Where to look, as fractions of the game window (generous so any UI scale fits).
BANNER_BOX = (0.25, 0.03, 0.75, 0.20)   # x0, y0, x1, y1
CLAIM_BOX = (0.33, 0.52, 0.67, 0.82)


def crop(img: np.ndarray, box) -> np.ndarray:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    return img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]


class BannerReader:
    """Finds which attack banner is showing. Templates were cut from a 1280x720 recording."""

    LOCK = 0.9   # a match this sure fixes the banner size for good

    def __init__(self, threshold: float = 0.85, ui_scale: float | None = None):
        self.threshold = threshold
        self.tpl = {a: redness(cv2.imread(str(HERE / "templates" / f"{a}.png"))) for a in ATTACKS}
        self.scale = ui_scale          # banner size relative to the templates, once known
        self.just_locked = False
        self._turn = 0

    def _candidates(self, win_h: int) -> list[float]:
        if self.scale:
            return [self.scale]
        guess = win_h / 720  # UI that scales with the window: the usual case, checked every time
        others = [guess * k for k in (0.9, 1.1, 0.8, 1.25, 0.7)] + [0.75, 1.0, 1.25, 1.5, 1.75, 2.0]
        others = [s for s in others if 0.4 <= s <= 3.0 and abs(s - guess) > 0.02]
        # Until the size is known, try the guess plus two other sizes per frame, in rotation,
        # so a frame never takes long.
        self._turn = (self._turn + 2) % len(others)
        return [guess, others[self._turn], others[(self._turn + 1) % len(others)]]

    def read(self, band_bgr: np.ndarray, win_h: int) -> tuple[str | None, float]:
        best, best_s, best_scale = None, 0.0, None
        for s in self._candidates(win_h):
            # Shrink the screen to the templates' size instead of growing the templates: cheaper.
            small = band_bgr if abs(s - 1) < 0.02 else cv2.resize(
                band_bgr, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_LINEAR)
            band = redness(small)
            for a, t in self.tpl.items():
                if t.shape[0] > band.shape[0] or t.shape[1] > band.shape[1]:
                    continue
                score = float(cv2.matchTemplate(band, t, cv2.TM_CCOEFF_NORMED).max())
                if score > best_s:
                    best, best_s, best_scale = a, score, s
        if self.scale is None and best_s >= self.LOCK:
            self.scale, self.just_locked = best_scale, True
        return (best, best_s) if best_s >= self.threshold else (None, best_s)


def find_claim(region_bgr: np.ndarray) -> tuple[int, int] | None:
    """Centre (in region pixels) of the big green CLAIM button, or None."""
    f = region_bgr.astype(np.int16)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    m = ((g > 170) & (g - r > 50) & (g - b > 70)).astype(np.uint8)
    n, _, stats, cents = cv2.connectedComponentsWithStats(m, connectivity=8)
    h = region_bgr.shape[0]
    for i in range(1, n):
        x, y, w, hh, area = stats[i]
        if hh >= 0.08 * h and w >= 2.5 * hh and area >= 0.6 * w * hh:
            return int(cents[i][0]), int(cents[i][1])
    return None


# Screen parts that are HUD, never floor (fractions of the window). The sun circle can't be
# seen through them, so their edges are never used to place it.
HUD_BOXES = (
    (0.00, 0.00, 1.00, 0.09),   # top bar, boss name / health
    (0.00, 0.41, 0.115, 0.60),  # STORE / REBIRTH / AWARDS / INDEX
    (0.87, 0.40, 1.00, 0.56),   # event panels on the right
    (0.80, 0.72, 1.00, 0.86),   # notifications, bottom right
    (0.00, 0.84, 1.00, 1.00),   # currency, BACKPACK / AURA / TELEPORT, HP bar
    (0.41, 0.40, 0.59, 0.455),  # "DIVINE CHOSEN" title over your head: gold with a dark outline
    (0.79, 0.09, 1.00, 0.31),   # player list (Tab), when it's open
)
# Your own character (the camera keeps it here). Treated like HUD: it hides the floor.
BODY_BOX = (0.43, 0.38, 0.57, 0.78)
VISION_W, VISION_H = 640, 360
CORE_TO_DISC = 4.0   # the sun circle is this many times as wide as the yellow sun in its middle


def _box_mask(W: int, H: int, boxes) -> np.ndarray:
    m = np.zeros((H, W), bool)
    for x0, y0, x1, y1 in boxes:
        m[int(y0 * H):int(np.ceil(y1 * H)), int(x0 * W):int(np.ceil(x1 * W))] = True
    return m


_UNSEEN = {}


def unseen_mask(W: int, H: int) -> np.ndarray:
    if (W, H) not in _UNSEEN:
        _UNSEEN[(W, H)] = _box_mask(W, H, HUD_BOXES + (BODY_BOX,))
    return _UNSEEN[(W, H)]


def sun_masks(small_bgr: np.ndarray):
    """Colour classes at vision size. The sun circle is dark brown/black with bright yellow rays
    and a yellow sun in the middle; the floor is grey stone."""
    hsv = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2HSV)
    h, s, v = (hsv[..., i].astype(np.int16) for i in range(3))
    dark = (v < 40) | ((h <= 30) & (s > 120) & (v < 90))      # the disc's dark brown / black
    gold = (h >= 17) & (h <= 35) & (s > 115) & (v >= 140)     # bright yellow sun and rays
    floor = (s < 95) & (v >= 70) & (v <= 240)                 # grey stone tiles
    hide = unseen_mask(small_bgr.shape[1], small_bgr.shape[0])
    return dark & ~hide, gold & ~hide, floor & ~hide, hide, v < 35


def _brown(dark: np.ndarray, black: np.ndarray, where: np.ndarray) -> float:
    """Share of the dark pixels that are dark brown rather than pure black. The circle is
    brown (the boss standing on it adds some black); outlined UI text, like the title over
    your head that follows the camera's zoom, is nearly all black."""
    d = dark & where
    n = int(d.sum())
    return float((d & ~black).sum()) / n if n else 0.0


def _fit_ellipse(pts: np.ndarray):
    """Ellipse through edge points, refitted twice without the worst-fitting points (so a few
    stray points where VFX or the boss touch the edge don't drag it)."""
    for _ in range(3):
        if len(pts) < 8:
            return None, pts
        (cx, cy), (d1, d2), ang = cv2.fitEllipse(pts.astype(np.float32))
        if min(d1, d2) < 1 or not np.isfinite([cx, cy, d1, d2]).all():
            return None, pts
        u, v = _ellipse_uv(pts[:, 0], pts[:, 1], ((cx, cy), (d1, d2), ang))
        res = np.abs(np.hypot(u, v) - 1)
        keep = res < max(0.12, float(np.percentile(res, 80)))
        if keep.all():
            break
        pts = pts[keep]
    return ((cx, cy), (d1, d2), ang), pts


def _ellipse_uv(x, y, ell):
    """Coordinates in units of the ellipse's radii (u*u + v*v = 1 on its outline)."""
    (cx, cy), (d1, d2), ang = ell
    t = np.deg2rad(ang)
    x, y = x - cx, y - cy
    return (x * np.cos(t) + y * np.sin(t)) / (d1 / 2), (-x * np.sin(t) + y * np.cos(t)) / (d2 / 2)


def _axes(ell):
    """Long and short half-axis of a fitted ellipse, and its tilt (0 = lying flat)."""
    (_, _), (d1, d2), ang = ell
    a, b, tilt = d1 / 2, d2 / 2, ang % 180
    if a < b:
        a, b, tilt = b, a, (tilt + 90) % 180
    return a, b, min(tilt, 180 - tilt)


def _window(ell, k: float, W: int, H: int):
    (cx, cy), _, _ = ell
    a, b, _ = _axes(ell)
    X0, X1 = max(0, int(cx - k * a) - 1), min(W, int(cx + k * a) + 2)
    Y0, Y1 = max(0, int(cy - k * b) - 2), min(H, int(cy + k * b) + 3)
    if X1 - X0 < 3 or Y1 - Y0 < 3:
        return None
    yy, xx = np.mgrid[Y0:Y1, X0:X1]
    u, v = _ellipse_uv(xx.astype(np.float32), yy.astype(np.float32), ell)
    return (slice(Y0, Y1), slice(X0, X1)), u * u + v * v


def _find_core(dark, gold, floor, hide, black, feet):
    """The yellow sun in the middle of the circle: a solid, flat yellow ellipse with the
    circle's dark brown (and its rays) all round it. Rays are thin, so they don't pass."""
    H, W = dark.shape
    n, lab, st, ce = cv2.connectedComponentsWithStats(gold.astype(np.uint8), connectivity=8)
    best, best_score = None, 0.0
    for i in range(1, n):
        x, y, w, h, area = st[i]
        # A solid flat ellipse fills ~0.79 of its box (less once blurred); a slanted ray ~0.3.
        if area < 10 or h < 2 or not (1.5 <= w / h <= 9) or area < 0.45 * w * h:
            continue
        cx, cy = ce[i]
        if _is_title(cx / W, cy / H, w / 2 / W, feet):
            continue
        ell = ((cx, cy), (float(w), float(h)), 0.0)
        win = _window(ell, 2.8, W, H)
        if win is None:
            continue
        sl, r2 = win
        seen = ~hide[sl]
        ring = (r2 >= 1.6) & (r2 <= 6.5) & seen
        if ring.sum() < 12:
            continue
        d = float(dark[sl][ring].mean())
        dg = float((dark[sl] | gold[sl])[ring].mean())
        if d < 0.4 or dg < 0.7:            # torches, lit walls, VFX: not wrapped in dark brown
            continue
        if _brown(dark[sl], black[sl], ring) < 0.45:   # gold text with a black outline
            continue
        # The circle itself lies in grey floor: some floor shows just past its edge, where
        # the temple walls behind the arena have none.
        win = _window(ell, CORE_TO_DISC * 1.9, W, H)
        sl, r2 = win
        outer = (r2 >= (CORE_TO_DISC * 1.15) ** 2) & (r2 <= (CORE_TO_DISC * 1.9) ** 2) & ~hide[sl]
        if outer.sum() < 12 or floor[sl][outer].mean() < 0.3:
            continue
        score = area * d
        if score > best_score:
            best, best_score = (ell, round(d, 2)), score
    return best


# "On the circle" means within this share of its measured radius: the size estimate can run
# large (rays, boss in the way), so this keeps "on it" from reaching past the rim.
ON_CIRCLE = 0.7
RAY_REACH = 0.95     # the long rays stop this far out from the middle, as a share of the radius


def _find_rays(dark, gold, hide, trace: list | None = None):
    """The circle's yellow rays: thick gold spokes on the dark disc, all pointing at its
    middle. Lines on the floor stay straight in perspective, so where the rays' lines meet is
    the middle exactly, even when the boss stands on it and hides the sun. Needs 3+ rays that
    agree. Returns (centre, outer ends of the rays) or None."""
    H, W = dark.shape
    n, lab, st, ce = cv2.connectedComponentsWithStats(gold.astype(np.uint8), connectivity=8)
    rays = []   # (middle point, unit direction, length)
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 8 or max(w, h) < 8:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        pts = np.column_stack([xs + x, ys + y]).astype(np.float32)
        c = pts.mean(0)
        ev, evec = np.linalg.eigh(np.cov((pts - c).T))
        if ev[1] <= 0 or ev[0] / ev[1] > 0.12:          # not a straight bar
            continue
        d = evec[:, 1]
        length = float(np.sqrt(12 * ev[1]))
        thick = float(np.sqrt(12 * max(ev[0], 0.0)))
        if length < 8 or length > 0.6 * W:
            continue
        # Dark disc on both sides of the bar (VFX beams and lit walls have none).
        nrm = np.array([-d[1], d[0]])
        off = thick / 2 + 3
        hits = tot = 0
        for t in np.linspace(-0.4, 0.4, 5) * length:
            for sgn in (-1, 1):
                px, py = (c + d * t + nrm * off * sgn).astype(int)
                if 0 <= px < W and 0 <= py < H and not hide[py, px]:
                    tot += 1
                    hits += bool(dark[py, px])
        if tot < 4 or hits / tot < 0.6:
            continue
        rays.append((c, d, length))
    if trace is not None:
        trace.append({"rays": len(rays)})
    if len(rays) < 3:
        return None

    def fits(X, r):
        c, d, length = r
        v = X - c
        along = float(v @ d)
        dist = abs(float(v[0] * d[1] - v[1] * d[0]))
        # On the ray's line, and beyond its inner end (the middle isn't on the ray itself).
        return dist <= max(2.5, 0.05 * abs(along)) and abs(along) >= 0.45 * length

    best, best_w = None, 0.0
    for p in range(len(rays)):
        for q in range(p + 1, len(rays)):
            (c1, d1, _), (c2, d2, _) = rays[p], rays[q]
            det = d1[0] * (-d2[1]) - (-d2[0]) * d1[1]
            if abs(det) < 0.2:                            # nearly parallel: no clear crossing
                continue
            t = np.linalg.solve(np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]]), c2 - c1)
            X = c1 + t[0] * d1
            inl = [r for r in rays if fits(X, r)]
            wsum = sum(r[2] for r in inl)
            if len(inl) >= 3 and wsum > best_w:
                best, best_w = inl, wsum
    if best is None:
        return None
    # Least-squares crossing point of the agreeing rays.
    A = np.zeros((2, 2)); bvec = np.zeros(2)
    for c, d, _ in best:
        P = np.eye(2) - np.outer(d, d)
        A += P; bvec += P @ c
    X = np.linalg.solve(A, bvec)
    ends = []
    for c, d, length in best:
        e1, e2 = c + d * length / 2, c - d * length / 2
        ends.append(e1 if np.linalg.norm(e1 - X) > np.linalg.norm(e2 - X) else e2)
    if trace is not None:
        trace.append({"rays_agreeing": len(best), "centre": X.round(1).tolist()})
    return X, np.array(ends)


def _radii_from_rays(X, ends, aspect: float | None):
    """The circle's half-width and half-height from where its rays end: an upright ellipse
    round the middle through the ray ends, grown so the furthest end sits at RAY_REACH."""
    v = ends - X
    a = b = None
    if len(v) >= 3:
        M = np.column_stack([v[:, 0] ** 2, v[:, 1] ** 2])
        sol, *_ = np.linalg.lstsq(M, np.ones(len(v)), rcond=None)
        if sol[0] > 0 and sol[1] > 0:
            a, b = 1 / np.sqrt(sol[0]), 1 / np.sqrt(sol[1])
            if not (1.3 <= a / b <= 20):
                a = b = None
    if a is None:
        k = aspect or 0.35                               # typical squash for this camera
        r = np.sqrt(v[:, 0] ** 2 + (v[:, 1] / k) ** 2).max()
        a, b = r, r * k
    reach = np.sqrt((v[:, 0] / a) ** 2 + (v[:, 1] / b) ** 2).max()
    return float(a * reach / RAY_REACH), float(b * reach / RAY_REACH)


def _radii_by_scan(cx: float, cy: float, floor, hide):
    """The circle's half-width and half-height measured directly: walk out from the middle in
    24 directions until grey floor starts (its rim), then fit an upright ellipse round the
    middle through those rim points. Directions that run into the HUD or off the screen first
    are skipped, and the worst-fitting ones (where the boss stood in the way) are dropped.
    None when too few directions reach the rim."""
    H, W = floor.shape
    pts = []
    for t in np.linspace(0, 2 * np.pi, 24, endpoint=False):
        dx, dy = np.cos(t), np.sin(t)
        run = 0
        for r in range(2, 2 * W):
            x, y = int(round(cx + dx * r)), int(round(cy + dy * r))
            if not (0 <= x < W and 0 <= y < H) or hide[y, x]:
                break
            if floor[y, x]:
                run += 1
                if run == 3:
                    pts.append((dx * (r - 2), dy * (r - 2)))
                    break
            else:
                run = 0
    if len(pts) < 5:
        return None
    v = np.array(pts, dtype=np.float64)
    keep = np.ones(len(v), bool)
    for _ in range(3):
        M = np.column_stack([v[keep, 0] ** 2, v[keep, 1] ** 2])
        if keep.sum() < 5 or np.linalg.matrix_rank(M) < 2:
            return None
        sol, *_ = np.linalg.lstsq(M, np.ones(keep.sum()), rcond=None)
        if sol[0] <= 0 or sol[1] <= 0:
            return None
        res = np.abs(np.sqrt(v[:, 0] ** 2 * sol[0] + v[:, 1] ** 2 * sol[1]) - 1)
        new = res <= max(0.15, float(np.percentile(res[keep], 70)))
        if (new == keep).all():
            break
        keep = new
    a, b = 1 / np.sqrt(sol[0]), 1 / np.sqrt(sol[1])
    if not (1.3 <= a / b <= 20):
        return None
    return float(a), float(b)


def _is_title(x: float, y: float, half_w: float, feet) -> bool:
    """Small and centred just above your character: the gold-on-black title over your head
    (it moves up and down with the camera's zoom, so a fixed HUD box doesn't always cover it)."""
    return abs(x - feet[0]) < 0.08 and feet[1] - 0.25 < y < feet[1] - 0.05 and half_w < 0.06


def _find_disc(dark, gold, floor, hide, black, feet, trace: list | None = None):
    """The whole dark circle, fitted from the parts of its outline that border grey floor (so
    the boss standing on it, VFX, your character or the HUD covering part of it don't drag
    the fit). Used when the yellow sun in its middle is hidden or too far away to see.
    trace, if given, collects every candidate and why it was dropped (for tuning)."""
    H, W = dark.shape
    disc = (dark | gold).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(disc, connectivity=8)
    near_floor = cv2.dilate(floor.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    best, best_score = None, 0.0

    def note(i, why, **m):
        if trace is not None:
            trace.append({"box": tuple(int(v) for v in st[i][:4]), "why": why,
                          **{k: round(float(v), 2) for k, v in m.items()}})

    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 40 or w < 14 or w > 0.95 * W:
            continue
        comp = lab[y:y + h, x:x + w] == i
        if dark[y:y + h, x:x + w][comp].mean() < 0.25:   # slam AoE, VFX rings: no dark body
            note(i, "no dark body")
            continue
        er = cv2.erode(comp.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        edge = comp & ~er.astype(bool) & near_floor[y:y + h, x:x + w]
        ey, ex = np.nonzero(edge)
        if len(ex) < 12:
            note(i, "no floor edge")
            continue
        ell, used = _fit_ellipse(np.column_stack([ex + x, ey + y]).astype(np.float32))
        if ell is None:
            note(i, "no fit")
            continue
        a, b, tilt = _axes(ell)
        cx, cy = ell[0]
        if a / b < 2.2 or tilt > 25 or b < 2 or a > 0.5 * W:   # must lie flat on the floor
            note(i, "not flat", a=a, b=b, tilt=tilt, cx=cx, cy=cy)
            continue
        win = _window(ell, 1.7, W, H)
        if win is None:
            continue
        sl, r2 = win
        seen = ~hide[sl]
        mine = lab[sl] == i
        inner = (r2 <= 0.8) & seen
        ring = (r2 >= 1.3) & (r2 <= 2.6) & seen
        if inner.sum() < 15 or ring.sum() < 15:
            note(i, "hidden", cx=cx, cy=cy)
            continue
        m = dict(cx=cx, cy=cy, a=a, b=b,
                 fill=mine[inner].mean(),                         # hollow rings / lines fail
                 brown=_brown(dark[sl], black[sl], inner),        # black-outlined text fails
                 gold=gold[sl][inner].mean(),                     # plain dark lines, seams fail
                 floor=floor[sl][ring].mean(),                    # walls and torches fail
                 spill=mine[r2 > 1.6].sum() / area)               # corner of something bigger
        angs = np.arctan2((used[:, 1] - cy) / b, (used[:, 0] - cx) / a)
        m["spread"] = len(np.unique(np.floor((angs + np.pi) / (np.pi / 8)))) / 16
        why = ("hollow" if m["fill"] < 0.45 else "black, like text" if m["brown"] < 0.45
               else "no gold" if m["gold"] < 0.08 else "not on floor" if m["floor"] < 0.4
               else "spills over" if m["spill"] > 0.4 else "edge too short" if m["spread"] < 0.25
               else "title over your head" if _is_title(cx / W, cy / H, a / W, feet) else "ok")
        note(i, why, **m)
        if why != "ok":
            continue
        q = m["fill"] * m["spread"] * m["floor"]
        if a * q > best_score:                 # the biggest good one (area grows when it merges)
            best, best_score = (ell, round(q, 2)), a * q
    return best


def find_circle(frame_bgr: np.ndarray, feet=(0.48, 0.57), debug: dict | None = None) -> dict | None:
    """The arena's centre: the sun circle (dark disc with yellow rays) where the boss spawns.

    Its middle comes from the yellow sun at its centre when that's visible, else from fitting
    the circle's outline. Returns, for that middle relative to your character's feet:
      dx, dy   fractions of the window (dx > 0: to the right; dy < 0: further ahead)
      nx, ny   in circle radii: the same meaning near and far, unlike screen fractions
      inside   whether your feet are on the circle
      how      "sun" or "outline": which of the two placed it
    None when it can't be seen (behind the camera, or hidden by the time-stop grey)."""
    W, H = VISION_W, VISION_H
    small = cv2.resize(frame_bgr, (W, H), interpolation=cv2.INTER_AREA)
    dark, gold, floor, hide, black = sun_masks(small)
    core = _find_core(dark, gold, floor, hide, black, feet)
    trace = None if debug is None else debug.setdefault("trace", [])
    disc = _find_disc(dark, gold, floor, hide, black, feet, trace)
    rays = _find_rays(dark, gold, hide, trace)
    if debug is not None:
        debug.update(small=small, dark=dark, gold=gold, floor=floor, core=core, disc=disc, rays=rays)
    # The middle: the yellow sun if it's visible, else where the rays meet, else the outline.
    if core:
        (cx, cy), (cw, ch), _ = core[0]
        how, quality = "sun", core[1]
    elif rays:
        cx, cy = rays[0]
        how, quality = "rays", round(min(1.0, len(rays[1]) / 6), 2)
    elif disc:
        (cx, cy) = disc[0][0]
        how, quality = "outline", disc[1]
    else:
        return None
    # The size (for "am I on it" and distances in radii): measured out to the rim from this
    # middle, else from the outline when it fits round it, else the rays, else the sun's size.
    a = b = None
    if disc:
        u, v = _ellipse_uv(np.float32(cx), np.float32(cy), disc[0])
        if u * u + v * v < 0.35:
            a, b, _ = _axes(disc[0])
    if a is None and rays and np.hypot(rays[0][0] - cx, rays[0][1] - cy) < 0.05 * W:
        aspect = (core[0][1][1] / core[0][1][0]) if core else None
        a, b = _radii_from_rays(np.array([cx, cy]), rays[1], aspect)
    if a is None and core:
        a, b = CORE_TO_DISC * cw / 2, CORE_TO_DISC * ch / 2
    if a is None:
        return None
    fx, fy = feet[0] * W, feet[1] * H
    nx, ny = (cx - fx) / a, (cy - fy) / b
    return {"dx": float(cx / W - feet[0]), "dy": float(cy / H - feet[1]),
            "nx": float(nx), "ny": float(ny), "inside": bool(nx * nx + ny * ny <= ON_CIRCLE ** 2),
            "centre": (float(cx / W), float(cy / H)), "size": (float(2 * a / W), float(2 * b / H)),
            "how": how, "quality": float(quality)}


def draw_circle_debug(frame_bgr: np.ndarray, circle: dict | None, feet=(0.48, 0.57)) -> np.ndarray:
    """The frame with what the arena finder saw drawn on it, for checking and tuning."""
    out = frame_bgr.copy()
    H, W = out.shape[:2]
    for x0, y0, x1, y1 in HUD_BOXES:
        cv2.rectangle(out, (int(x0 * W), int(y0 * H)), (int(x1 * W), int(y1 * H)), (90, 90, 90), 1)
    f = (int(feet[0] * W), int(feet[1] * H))
    cv2.drawMarker(out, f, (255, 255, 0), cv2.MARKER_CROSS, 24, 2)
    if circle:
        c = (int(circle["centre"][0] * W), int(circle["centre"][1] * H))
        ax = (int(circle["size"][0] * W / 2), int(circle["size"][1] * H / 2))
        col = (0, 255, 0) if circle["inside"] else (0, 140, 255)
        cv2.ellipse(out, c, ax, 0, 0, 360, col, 2)
        cv2.drawMarker(out, c, col, cv2.MARKER_TILTED_CROSS, 22, 2)
        cv2.line(out, f, c, col, 1)
        txt = (f"{'ON' if circle['inside'] else 'OFF'} circle  centre {circle['nx']:+.1f},{circle['ny']:+.1f} radii"
               f"  {circle['how']} q={circle['quality']}")
    else:
        txt = "circle not in view"
    cv2.putText(out, txt, (12, int(0.12 * H)), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * W / 1280, (0, 0, 0), 4)
    cv2.putText(out, txt, (12, int(0.12 * H)), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * W / 1280, (255, 255, 255), 1)
    return out


# ============================================================== movement brain (pure, testable)

AXIS = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}


def velocity(keys: frozenset) -> tuple[float, float]:
    vx = sum(AXIS[k][0] for k in keys if k in AXIS)
    vy = sum(AXIS[k][1] for k in keys if k in AXIS)
    n = (vx * vx + vy * vy) ** 0.5
    return (vx / n, vy / n) if n else (0.0, 0.0)


def _far(a: dict, b: dict) -> bool:
    """Two sightings that can't both be the same circle a moment apart."""
    (ax, ay), (bx, by) = a["centre"], b["centre"]
    return abs(ax - bx) > 0.12 or abs(ay - by) > 0.1


def _median_sighting(cs: list[dict]) -> dict:
    out = dict(cs[-1])
    for k in ("dx", "dy", "nx", "ny"):
        out[k] = float(np.median([c[k] for c in cs]))
    out["centre"] = tuple(float(np.median([c["centre"][i] for c in cs])) for i in (0, 1))
    out["inside"] = out["nx"] ** 2 + out["ny"] ** 2 <= ON_CIRCLE ** 2
    return out


class Brain:
    """Decides which movement keys are held. Position is dead-reckoned in 'seconds of walking'
    in the camera's frame (x = right, y = forward), with home at (0, 0). With no mouse input the
    Roblox camera does not turn, so W/A/S/D keep meaning the same world directions."""

    def __init__(self, cfg: dict, log=print):
        self.cfg, self.log = cfg, log
        self.lag = cfg["latency_ms"] / 1000 * 1.2   # extra time to stay safe: server sees us late
        self.x = self.y = 0.0
        self.legs: list[tuple[frozenset, float]] = []
        self.leg_end = 0.0
        self.keys: frozenset = frozenset()
        self.dodging: str | None = None
        self.hold_until = 0.0
        self.wiggle = "ad"
        self.flip = False
        self.in_leg = False   # running one of a dodge's escape moves right now
        self.vision: dict | None = None   # find_circle() results, smoothed
        self.vision_at = -1e9
        self.recent: list[tuple[float, dict]] = []   # the last few sightings
        self.pending: dict | None = None  # a sighting far from the others, waiting for a 2nd
        self.circle_seen_at = None        # last time the circle was in view at all
        self.search_used = 0.0            # seconds spent backing up to look for it

    def see(self, circle: dict | None, now: float) -> None:
        """Take one look's result. One look on its own can be thrown by VFX, so the brain
        steers by the median of the last few, and a sighting that jumps somewhere else is only
        believed once the next look agrees with it. One missed look (a flash, the boss in the
        way) doesn't forget the circle: that takes ~0.45 s without seeing it."""
        if circle is None:
            return
        self.recent = [(t, c) for t, c in self.recent if now - t < 0.6][-3:]
        if self.recent and _far(circle, self.vision or self.recent[-1][1]):
            if self.pending is None or _far(circle, self.pending):
                self.pending = circle             # wait for a second look to confirm
                return
            self.recent = []                      # confirmed: the old place was wrong
        self.pending = None
        self.recent.append((now, circle))
        self.vision, self.vision_at = _median_sighting([c for _, c in self.recent]), now
        self.circle_seen_at = now
        self.search_used = 0.0
        if self.vision["inside"]:
            self.x = self.y = 0.0   # standing on the circle: that's home, forget old drift

    def _seen(self, now: float) -> dict | None:
        return self.vision if now - self.vision_at < 0.45 else None

    def _side(self, now: float) -> str:
        v = self._seen(now)
        if v and abs(v["nx"]) > 0.25:
            return "d" if v["nx"] > 0 else "a"  # dodge toward the middle of the arena
        if abs(self.x) > 0.2:
            return "a" if self.x > 0 else "d"   # dodge toward home
        return random.choice("ad")

    def on_attack(self, attack: str, now: float) -> None:
        d = self.cfg["dodges"][attack]
        side = self._side(now)
        other = "d" if side == "a" else "a"
        legs = []
        for keys, secs in d["legs"]:
            ks = frozenset(k.strip() for k in keys.replace("side", side).replace("other", other).split("+"))
            legs.append((ks, float(secs)))
        self.legs = legs
        self.leg_end = now
        self.dodging = attack
        self.wiggle = d.get("wiggle", "ad")
        self.hold_extra = float(d.get("hold_extra", 0.4)) + self.lag
        self.hold_until = float("inf")  # until the banner goes away
        self.log(f"{NAMES[attack]} -> " + (", ".join(f"{'+'.join(sorted(k))} {s:.2f}s" for k, s in legs) or "keep moving"))

    def on_banner_gone(self, now: float) -> None:
        if self.dodging and self.hold_until == float("inf"):
            self.hold_until = now + self.hold_extra

    def update(self, now: float, dt: float) -> frozenset:
        vx, vy = velocity(self.keys)
        self.x += vx * dt
        self.y += vy * dt

        if now < self.leg_end:
            return self.keys
        if self.legs:
            self.keys, secs = self.legs.pop(0)
            self.leg_end = now + secs
            self.in_leg = True
            return self.keys
        self.in_leg = False
        if self.dodging and now < self.hold_until:
            fast = self.wiggle == "fast"
            return self._step(now, self._wiggle_keys(), 0.15 if fast else None)
        if self.dodging:
            self.log(f"  {NAMES[self.dodging]} over, heading back")
            self.dodging = None
        return self._step(now, self._idle_keys(now))

    def _step(self, now: float, keys: frozenset, secs: float | None = None) -> frozenset:
        self.keys = keys
        self.leg_end = now + (secs if secs is not None else self.cfg["idle_step"])
        return keys

    def _wiggle_keys(self) -> frozenset:
        self.flip = not self.flip
        if self.wiggle == "ws":
            return frozenset("w" if self.flip else "s")
        return frozenset("a" if self.flip else "d")   # "ad" and "fast"

    def _idle_keys(self, now: float) -> frozenset:
        """Always moving: strafe left/right around home, and walk back if we drifted.
        'Back' comes from the arena circle when it's in view, else from dead reckoning."""
        tol = self.cfg["home_tolerance"]
        dead = self.cfg["arena"]["centre_deadzone"]
        keys = set()
        v = self._seen(now)
        if v and self.cfg["arena"]["enabled"]:
            # Steer back whenever the middle is more than the deadzone away, on the circle or
            # not: the circle's size estimate can run large, so "on it" alone isn't trusted.
            if True:
                # nx/ny are in circle radii, so "how far off" means the same near and far.
                if v["nx"] > dead:
                    keys.add("d")
                elif v["nx"] < -dead:
                    keys.add("a")
                if v["ny"] < -dead:
                    keys.add("w")
                elif v["ny"] > dead:
                    keys.add("s")
                if keys and not self.dodging:
                    self._note_return(now)
        elif (self.cfg["arena"]["enabled"] and self.circle_seen_at is not None
              and now - self.circle_seen_at > 2 and self.search_used < 3.0):
            # Circle out of view for a while: most likely we ran past it and it's behind the
            # camera. Back up to bring it into view (at most 3 s per loss, so a game where it's
            # never recognised can't walk us off).
            self.search_used += self.cfg["idle_step"]
            keys.add("s")
        elif self.y > tol:
            keys.add("s")
        elif self.y < -tol:
            keys.add("w")
        if self.x > tol:
            keys.add("a")
        elif self.x < -tol:
            keys.add("d")
        if not keys or keys <= {"w", "s"}:
            self.flip = not self.flip
            keys.add("a" if self.flip else "d")
        return frozenset(keys)

    def _note_return(self, now: float, _last=[0.0]) -> None:
        if now - _last[0] > 3:
            self.log("  off the arena circle: walking back to it")
        _last[0] = now


class Clicker:
    """Left-click attacks at a steady rate, without blocking the loop. The click functions are
    passed in, so the timing can be tested without a mouse."""

    def __init__(self, cfg: dict, down, up, aim=None):
        a = cfg["attack"]
        self.on = bool(a["enabled"])
        self.gap = 1 / max(0.5, float(a["clicks_per_second"]))
        self.hold = max(0.01, a["hold_ms"] / 1000)
        self.down_fn, self.up_fn, self.aim_fn = down, up, aim
        self.is_down = False
        self.up_at = self.next = 0.0

    def update(self, now: float, allowed: bool) -> None:
        if self.is_down:
            if now >= self.up_at:
                self.up_fn()
                self.is_down = False
            return
        if self.on and allowed and now >= self.next:
            if self.aim_fn:
                self.aim_fn()
            self.down_fn()
            self.is_down = True
            self.up_at = now + self.hold
            self.next = now + self.gap

    def release(self) -> None:
        if self.is_down:
            self.up_fn()
            self.is_down = False


# ============================================================== Windows: screen, keys, mouse

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        user32.SetProcessDPIAware()

    INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
    KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x2, 0x8
    SCAN = {"w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20, "space": 0x39}
    VK_F6, VK_F7 = 0x75, 0x76

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def _send(*ev):
        arr = (INPUT * len(ev))(*ev)
        user32.SendInput(len(ev), arr, ctypes.sizeof(INPUT))

    def _key(name: str, up: bool) -> "INPUT":
        return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, SCAN[name], KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0), 0, 0))

    def _mouse(flags: int, dx: int = 0, dy: int = 0) -> "INPUT":
        return INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx, dy, 0, flags, 0, 0))

    def _title(hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value


class Keyboard:
    def __init__(self, dry: bool = False):
        self.held: set[str] = set()
        self.dry = dry

    def set(self, keys) -> None:
        keys = set(keys)
        if self.dry:
            self.held = keys
            return
        ev = [_key(k, True) for k in self.held - keys] + [_key(k, False) for k in keys - self.held]
        if ev:
            _send(*ev)
        self.held = keys

    def release(self) -> None:
        self.set(())


class RobloxScreen:
    """The Roblox window's client area, captured with mss."""

    def __init__(self):
        import mss
        self.sct = getattr(mss, "MSS", None)() if hasattr(mss, "MSS") else mss.mss()
        self.hwnd = None

    def active(self) -> bool:
        hwnd = user32.GetForegroundWindow()
        if hwnd and _title(hwnd) == "Roblox":
            self.hwnd = hwnd
            return True
        return False

    def rect(self) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.GetClientRect(self.hwnd, ctypes.byref(r))
        p = wintypes.POINT(0, 0)
        user32.ClientToScreen(self.hwnd, ctypes.byref(p))
        return p.x, p.y, r.right, r.bottom

    def grab(self, box) -> np.ndarray:
        x, y, w, h = self.rect()
        x0, y0, x1, y1 = box
        mon = {"left": x + int(x0 * w), "top": y + int(y0 * h), "width": max(1, int((x1 - x0) * w)),
               "height": max(1, int((y1 - y0) * h))}
        return np.asarray(self.sct.grab(mon))[..., :3]

    def click_at(self, box, px: int, py: int) -> None:
        x, y, w, h = self.rect()
        sx, sy = x + int(box[0] * w) + px, y + int(box[1] * h) + py
        user32.SetCursorPos(sx, sy)
        time.sleep(0.03)
        _send(_mouse(0x0001, 1, 0))      # nudge so Roblox registers the hover
        time.sleep(0.03)
        _send(_mouse(0x0002))            # left down
        time.sleep(0.05)
        _send(_mouse(0x0004))            # left up

    def aim(self, fx: float, fy: float) -> None:
        """Park the cursor at a spot in the window (fractions), if it isn't there already."""
        x, y, w, h = self.rect()
        sx, sy = x + int(fx * w), y + int(fy * h)
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        if abs(p.x - sx) > 3 or abs(p.y - sy) > 3:
            user32.SetCursorPos(sx, sy)

    @staticmethod
    def left_down() -> None:
        _send(_mouse(0x0002))

    @staticmethod
    def left_up() -> None:
        _send(_mouse(0x0004))


class ArenaEye:
    """Grabs the whole window and looks for the arena circle on its own thread, a few times a
    second, so reading the attack banner never waits on it. The main loop takes the newest
    result with take()."""

    def __init__(self, cfg: dict, log=print):
        self.feet = cfg["arena"]["feet"]
        self.every = cfg["arena"]["check_every"]
        self.look = bool(cfg["arena"]["enabled"])
        self.log = log
        self.hwnd = None
        self.on = threading.Event()     # set while Roblox is in front and we're not paused
        self._lock = threading.Lock()
        self._latest = None             # (time, frame, circle)
        self._taken = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        scr = RobloxScreen()            # its own screen grabber: mss handles belong to a thread
        failed = False
        while True:
            if not self.on.wait(0.2) or not self.hwnd:
                continue
            t0 = time.perf_counter()
            try:
                scr.hwnd = self.hwnd
                frame = scr.grab((0, 0, 1, 1))
                circle = find_circle(frame, self.feet) if self.look else None
                failed = False
            except Exception as e:      # window resized or closed mid-grab: try again shortly
                if not failed:
                    self.log(f"arena look failed: {e}")
                failed, frame, circle = True, None, None
            with self._lock:
                self._latest = (t0, frame, circle)
            time.sleep(max(0.0, self.every - (time.perf_counter() - t0)))

    def take(self):
        """The newest (time, frame, circle) not handed out yet, or None."""
        with self._lock:
            r = self._latest
        if r is None or r is self._taken:
            return None
        self._taken = r
        return r


def pressed(vk: int, _state={}) -> bool:
    """True once per key press (edge-triggered)."""
    down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
    was = _state.get(vk, False)
    _state[vk] = down
    return down and not was


# ============================================================== main loop

def stamp() -> str:
    return time.strftime("%H:%M:%S")


def run(watch_only: bool = False, try_attack: str | None = None) -> None:
    cfg = load_config()
    log = lambda m: print(f"[{stamp()}] {m}", flush=True)
    screen = RobloxScreen()
    kb = Keyboard(dry=watch_only)
    reader = BannerReader(cfg["match_threshold"], cfg.get("ui_scale"))
    brain = Brain(cfg, log)
    eye = ArenaEye(cfg, log)
    aim = cfg["attack"].get("aim")
    clicker = Clicker(cfg, screen.left_down, screen.left_up,
                      (lambda: screen.aim(*aim)) if aim else None)
    attacking = cfg["attack"]["enabled"] and not watch_only and not try_attack
    if attacking:
        log(f"attacking: left click {cfg['attack']['clicks_per_second']}x per second")

    print(__doc__.split("Hotkeys:")[1].split("Run:")[0].strip())
    log("Click into Roblox and stand where you want to fight (near the boss). Starting in 3 s...")
    time.sleep(3)

    paused, was_active = False, False
    if not screen.active():
        log("waiting for the Roblox window to be in front...")
    current = None          # attack whose banner is up
    seen_at = gone_at = 0.0
    next_claim = 0.0
    full = None
    last_where, where_logged = None, -1e9
    snap_at, snaps = -1e9, 0
    last = time.perf_counter()
    if try_attack:
        brain.on_attack(try_attack, last)
        brain.hold_until = last + sum(s for _, s in brain.legs) + brain.hold_extra + 1.0

    try:
        while True:
            if pressed(VK_F7):
                log("F7: quitting")
                break
            if pressed(VK_F6):
                paused = not paused
                kb.release()
                clicker.release()
                log("paused (F6 to resume)" if paused else "resumed; home reset to where you stand now")
                brain = Brain(cfg, log)
            now = time.perf_counter()
            dt, last = now - last, now

            if paused or not screen.active():
                eye.on.clear()
                if was_active:
                    kb.release()
                    clicker.release()
                    log("Roblox isn't in front: keys released, waiting")
                was_active = False
                time.sleep(0.1)
                last = time.perf_counter()
                continue
            if not was_active:
                log("Roblox in front: running")
                was_active = True
            eye.hwnd = screen.hwnd
            eye.on.set()

            _, _, _, win_h = screen.rect()
            label, score = reader.read(screen.grab(BANNER_BOX), win_h)
            if reader.just_locked:
                reader.just_locked = False
                log(f"banner size locked at {reader.scale:.2f}x (saved to config.json)")
                save_ui_scale(reader.scale)

            if label and label != current:
                current, seen_at = label, now
                if not try_attack:
                    brain.on_attack(label, now)
                else:
                    log(f"saw {NAMES[label]} ({score:.2f})")
            elif label:
                gone_at = 0.0
            elif current:
                gone_at = gone_at or now
                if now - gone_at > 0.15:          # gone for real, not one blurry frame
                    current = None
                    brain.on_banner_gone(now)

            look = eye.take()
            if look and look[1] is not None:
                seen_t, full, circle = look
                brain.see(circle, seen_t)
                v = brain._seen(now)
                where = ("not in view" if v is None else "on the circle" if v["inside"]
                         else f"off the circle (middle {v['nx']:+.1f}, {v['ny']:+.1f} radii away, by its {v['how']})")
                if watch_only and now - snap_at > 2 and snaps < 60:
                    snap_at, snaps = now, snaps + 1
                    SNAP_DIR.mkdir(exist_ok=True)
                    cv2.imwrite(str(SNAP_DIR / f"arena_{time.strftime('%H%M%S')}.jpg"),
                                draw_circle_debug(full, circle, cfg["arena"]["feet"]))
                if where.split(" (")[0] != last_where and now - where_logged > 2:
                    log(f"arena: {where}")
                    last_where, where_logged = where.split(" (")[0], now

            if now >= next_claim:
                next_claim = now + cfg["claim_check_every"]
                spot = find_claim(crop(full, CLAIM_BOX)) if full is not None else None
                if spot:
                    log("VICTORY: clicking CLAIM")
                    if not watch_only:
                        clicker.release()
                        screen.click_at(CLAIM_BOX, *spot)
                        clicker.next = time.perf_counter() + 1.0   # leave the popup alone a moment

            keys = brain.update(now, dt)
            if not watch_only:
                kb.set(keys)
            if attacking:
                clicker.update(now, cfg["attack"]["while_dodging"] or not brain.in_leg)
            if try_attack and not brain.dodging:
                log("test dodge done")
                break
            time.sleep(0.008)
    finally:
        kb.release()
        clicker.release()
        log("all keys released")


# ============================================================== circle mode (the default)

LAP_CW = ["w", "w+d", "d", "d+s", "s", "s+a", "a", "a+w"]   # up, right, down, left on screen
LAP_SQUARE = ["w", "a", "s", "d"]                            # forward, left, back, right


class CircleWalker:
    """Walks a fixed loop (a W, D, S, A square by default), each side held equally long.

    Knockback, time stop and bumping into the boss still shove you, so it keeps itself in place
    with the arena's sun circle: when you start, it notes where the circle sits on screen (that's
    where you chose to stand). The camera follows you without turning, so if after a lap the
    circle shows up somewhere else on screen, you've moved, and the next lap starts with a step
    back. Comparing against your own start, not a guessed feet position, keeps it unbiased."""

    HOME_LOOKS = 5     # sightings averaged for the start position

    def __init__(self, cfg: dict, log=print):
        c = cfg["circle"]
        self.step = float(c["step"])
        self.dead = float(c["correct_deadzone"])
        self.max_fix = float(c["max_correction"])
        self.gain = float(c.get("correct_gain", 2.5))
        lap = LAP_SQUARE if c.get("shape", "square") == "square" else LAP_CW
        lap = lap if c.get("clockwise", True) else lap[::-1]
        self.correct = bool(c.get("correct", False))
        self.lap = [frozenset(k.split("+")) for k in lap]
        self.log = log
        self.queue: list[tuple[frozenset, float]] = []
        self.keys: frozenset = frozenset()
        self.leg_end = 0.0
        self.home: tuple[float, float] | None = None
        self.first: list[tuple[float, float]] = []
        self.sightings: list[tuple[float, float]] = []

    def see(self, circle: dict | None) -> None:
        if not circle:
            return
        p = circle["centre"]
        if self.home is None:
            self.first.append(p)
            if len(self.first) >= self.HOME_LOOKS:
                self.home = (float(np.median([q[0] for q in self.first])),
                             float(np.median([q[1] for q in self.first])))
                self.log(f"start position noted (arena circle at {self.home[0]:.2f}, {self.home[1]:.2f} on screen)")
        else:
            self.sightings.append(p)

    def _new_lap(self) -> None:
        legs = []
        if self.correct and self.home and len(self.sightings) >= 3:
            ex = float(np.median([s[0] for s in self.sightings])) - self.home[0]
            ey = float(np.median([s[1] for s in self.sightings])) - self.home[1]
            fix = []
            # Circle further right on screen than at the start: you've moved left, so go right.
            if abs(ex) > self.dead:
                fix.append(("d" if ex > 0 else "a", min(self.max_fix, self.gain * abs(ex))))
            # Circle lower on screen: you've moved forward, so go back (depth shows up squashed,
            # hence the bigger gain).
            if abs(ey) > self.dead:
                fix.append(("s" if ey > 0 else "w", min(self.max_fix, 2 * self.gain * abs(ey))))
            legs = [(frozenset(k), secs) for k, secs in fix]
            if fix:
                self.log("  drifted from the start: stepping back " + ", ".join(f"{k} {s:.2f}s" for k, s in fix))
        self.sightings = []
        self.queue = legs + [(k, self.step) for k in self.lap]

    def update(self, now: float) -> frozenset:
        if now < self.leg_end:
            return self.keys
        if not self.queue:
            self._new_lap()
        self.keys, secs = self.queue.pop(0)
        self.leg_end = now + secs
        return self.keys


def run_circle(watch_only: bool = False) -> None:
    """Circle mode: walk the loop, hold left click (M1) to attack, click CLAIM on VICTORY."""
    cfg = load_config()
    log = lambda m: print(f"[{stamp()}] {m}", flush=True)
    screen = RobloxScreen()
    kb = Keyboard(dry=watch_only)
    walker = CircleWalker(cfg, log)
    eye = ArenaEye(cfg, log)
    aim = cfg["attack"].get("aim")
    holding = False

    def m1(down: bool) -> None:
        nonlocal holding
        if watch_only or down == holding:
            return
        if down and aim:
            screen.aim(*aim)
        (screen.left_down if down else screen.left_up)()
        holding = down

    print(__doc__.split("Hotkeys:")[1].split("Run:")[0].strip())
    c = cfg["circle"]
    log(f"walking a {c.get('shape', 'square')} ({c['step']}s per side), holding M1, claiming rewards"
        + (", correcting drift by the arena circle" if c.get("correct") else ""))
    log("Click into Roblox and stand by the boss. Starting in 3 s...")
    time.sleep(3)
    paused, was_active = False, False
    next_claim, last_where = 0.0, None
    try:
        while True:
            if pressed(VK_F7):
                log("F7: quitting")
                break
            if pressed(VK_F6):
                paused = not paused
                log("paused (F6 to resume)" if paused else "resumed")
            now = time.perf_counter()
            if paused or not screen.active():
                eye.on.clear()
                if was_active:
                    kb.release()
                    m1(False)
                    log("Roblox isn't in front: keys released, waiting" if not paused else "keys released")
                was_active = False
                time.sleep(0.1)
                continue
            if not was_active:
                log("Roblox in front: running")
                was_active = True
            eye.hwnd = screen.hwnd
            eye.on.set()

            look = eye.take()
            if look and look[1] is not None:
                _, full, circle = look
                walker.see(circle)
                where = "not in view" if circle is None else "in view"
                if where != last_where:
                    log(f"arena circle {where}")
                    last_where = where
                if now >= next_claim:
                    next_claim = now + cfg["claim_check_every"]
                    spot = find_claim(crop(full, CLAIM_BOX))
                    if spot:
                        log("VICTORY: clicking CLAIM")
                        if not watch_only:
                            m1(False)
                            screen.click_at(CLAIM_BOX, *spot)
                            next_claim = time.perf_counter() + 1.0

            keys = walker.update(now)
            if not watch_only:
                kb.set(keys)
                if cfg["attack"]["enabled"]:
                    m1(True)
            time.sleep(0.01)
    finally:
        kb.release()
        m1(False)
        log("all keys and the mouse released")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--watch", action="store_true", help="only print what it sees; press nothing")
    p.add_argument("--try", dest="try_attack", choices=ATTACKS, help="run one dodge, then stop")
    p.add_argument("--dodge", action="store_true", help="old mode: read attack banners and dodge")
    a = p.parse_args()
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
    if a.dodge or a.try_attack:
        run(a.watch, a.try_attack)
    else:
        run_circle(a.watch)


if __name__ == "__main__":
    main()

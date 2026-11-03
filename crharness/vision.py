"""Pixel-level readers for Clash Royale screens.

Everything here is a pure function of an RGB frame (H, W, 3 uint8), so it can
be unit-tested against saved screenshots in tests/fixtures.
"""

from __future__ import annotations

import numpy as np

from . import layout as L
from .layout import Layout


def _crop(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x0, y0, x1, y1 = box
    return img[y0:y1, x0:x1].astype(np.int16)


def _frac(mask: np.ndarray) -> float:
    return float(mask.mean()) if mask.size else 0.0


def _is_magenta(px: np.ndarray) -> np.ndarray:
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    return (r > 150) & (g < 100) & (b > 150)


def _is_gold(px: np.ndarray) -> np.ndarray:
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    return (r > 190) & (g > 100) & (g < 210) & (b < 110)


# ---------------------------------------------------------------- screens

def elixir_bar_fraction(img: np.ndarray, lay: Layout) -> float:
    """Fraction of the elixir bar row that looks like elixir-bar pixels."""
    y = lay.px(0, L.ELIXIR_ROW_Y)[1]
    x0 = lay.px(L.ELIXIR_X0 + 5, 0)[0]
    x1 = lay.px(L.ELIXIR_X0 + L.ELIXIR_PIP_W * L.ELIXIR_MAX - 5, 0)[0]
    row = img[y, x0:x1].astype(np.int16)
    r, g, b = row[:, 0], row[:, 1], row[:, 2]
    magenta = _is_magenta(row)
    filling = (r > 30) & (r < 100) & (g > 50) & (g < 110) & (b > 130) & (b < 200)
    empty = (r < 30) & (g > 30) & (g < 80) & (b > 90) & (b < 150)
    return _frac(magenta | filling | empty)


def classify_screen(img: np.ndarray, lay: Layout) -> str:
    """Return one of: battle, battle_end, home, loading, unknown."""
    if elixir_bar_fraction(img, lay) > 0.85:
        return "battle"

    ok = _crop(img, lay.box(L.END_OK_BOX))
    light_blue = (ok[..., 2] > 200) & (ok[..., 1] > 130) & (ok[..., 0] < 170)
    if _frac(light_blue) > 0.45:
        return "battle_end"

    btn = _crop(img, lay.box(L.HOME_BATTLE_BUTTON_BOX))
    yellow = (btn[..., 0] > 200) & (btn[..., 1] > 140) & (btn[..., 2] < 110)
    if _frac(yellow) > 0.45:
        return "home"

    # VS / matchmaking screens: the bottom quarter is a near-uniform blue wash.
    bottom = _crop(img, lay.box((0, 1460, 900, 1600)))
    if bottom[..., 2].mean() > 180 and bottom.reshape(-1, 3).std(0).max() < 25:
        return "loading"
    return "unknown"


# ---------------------------------------------------------------- battle

def read_elixir(img: np.ndarray, lay: Layout) -> float:
    """Current elixir including the fractional pip being filled (0.0 - 10.0)."""
    y = lay.px(0, L.ELIXIR_ROW_Y)[1]
    x_start = lay.px(L.ELIXIR_X0, 0)[0]
    pip = L.ELIXIR_PIP_W * lay.sx
    x_end = x_start + int(pip * L.ELIXIR_MAX)
    row = img[y, x_start:x_end].astype(np.int16)
    mag = np.nonzero(_is_magenta(row))[0]
    full_px = (mag.max() + 1) if mag.size else 0
    whole = min(L.ELIXIR_MAX, int(round(full_px / pip)))
    if whole >= L.ELIXIR_MAX:
        return float(L.ELIXIR_MAX)
    r, g, b = row[:, 0], row[:, 1], row[:, 2]
    filling = np.nonzero((r > 30) & (r < 100) & (g > 50) & (g < 110) & (b > 130) & (b < 200))[0]
    frac = 0.0
    if filling.size:
        frac = max(0.0, min(0.99, (filling.max() + 1 - whole * pip) / pip))
    return float(round(whole + frac, 2))


def slot_is_empty(img: np.ndarray, lay: Layout, slot: int) -> bool:
    """True while a slot shows the dark placeholder (card just played / cycling in)."""
    a = _crop(img, lay.card_art_box(slot)).reshape(-1, 3)
    mean, std = a.mean(0), a.std(0)
    return bool(mean[2] > 110 and mean[0] < 40 and std.max() < 25)


def selected_slot(img: np.ndarray, lay: Layout) -> int | None:
    """Hand slot that is currently selected (raised, white outline), if any."""
    for slot, (cx, _) in enumerate(L.CARD_SLOT_CENTERS):
        band = _crop(img, lay.box((cx - 60, 1296, cx + 60, 1316)))
        if _frac(band.min(axis=2) > 200) > 0.25:
            return slot
    return None


def card_saturation(img: np.ndarray, lay: Layout, slot: int) -> float:
    """Mean HSV-style saturation of the card art; greyed-out (unaffordable) cards score low."""
    a = _crop(img, lay.card_art_box(slot)).astype(np.float32)
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    return float(sat.mean())


def card_thumbnail(img: np.ndarray, lay: Layout, slot: int | None) -> np.ndarray:
    """Normalised 24x32 greyscale thumbnail of a hand slot (or the next card when slot is None)."""
    import cv2

    if slot is None:
        box = lay.box(L.NEXT_CARD_BOX)
    else:
        box = lay.card_art_box(slot)
    x0, y0, x1, y1 = box
    crop = img[y0:y1, x0:x1]
    grey = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(grey, (24, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    small -= small.mean()
    norm = np.linalg.norm(small)
    return small / norm if norm else small


# ---------------------------------------------------------------- units & towers

def _enemy_bar_px(a: np.ndarray) -> np.ndarray:
    """Crimson of enemy level badges and health bars, (226, 38, 94). Tower roofs are
    a warmer red with blue == green, so the blue-over-green margin separates them."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (r > 170) & (g < 60) & (b - g > 30) & (b < 140)


def _own_bar_px(a: np.ndarray) -> np.ndarray:
    """Light blue of your health bars, (112, 208, 248). The river is (0, 168, 212)."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (r >= 85) & (r <= 150) & (g >= 185) & (g <= 230) & (b >= 225)


class Background:
    """Running model of the empty arena (half resolution), used to size units and to
    spot flyers by their detached shadows.

    Pixels that match the model are blended in quickly; everything else very slowly, so
    a unit standing still fades into the background over a few hundred updates and tower
    rubble is absorbed. Start it on the first frame of a battle, when the arena is still
    empty. After `update`, `fg` and `shadow` hold that frame's masks (half resolution).
    """

    FG_THRESHOLD = 45

    def __init__(self):
        self.bg: np.ndarray | None = None
        self.fg: np.ndarray | None = None
        self.shadow: np.ndarray | None = None

    def reset(self) -> None:
        self.bg = self.fg = self.shadow = None

    def update(self, img: np.ndarray) -> None:
        small = img[::2, ::2].astype(np.float32)
        if self.bg is None or self.bg.shape != small.shape:
            self.bg = small.copy()
        diff = np.abs(small - self.bg).max(axis=2)
        # shadows darken the ground evenly in red/green and a little less in blue
        ratio = (small + 1) / (self.bg + 1)
        rr, rg, rb = ratio[..., 0], ratio[..., 1], ratio[..., 2]
        self.shadow = (rr > 0.3) & (rr < 0.8) & (np.abs(rr - rg) < 0.12) & (rb >= rr - 0.05) & (rb < rr + 0.45)
        self.fg = diff > self.FG_THRESHOLD
        alpha = np.where(diff < 20, 0.15, 0.01)[..., None].astype(np.float32)
        self.bg += alpha * (small - self.bg)


def _airborne(fg: np.ndarray, shadow: np.ndarray, cx: float, top: float, lay: Layout) -> bool:
    """Flyers hover: below the sprite comes a strip of plain ground, then their shadow.
    A ground unit's shadow touches its feet. Coordinates are half resolution."""
    half = int(14 * lay.sx)
    x0, x1 = max(0, int(cx) - half), int(cx) + half
    rows = []
    for yy in range(int(top) + 2, min(int(top + 95 * lay.sy), fg.shape[0])):
        sh = shadow[yy, x0:x1].mean()
        rows.append("S" if sh >= 0.5 else "#" if fg[yy, x0:x1].mean() >= 0.5 else ".")
    run = "".join(rows)
    sprite = run.find("#" * 8)
    if sprite < 0:
        return False
    rest = run[sprite:].lstrip("#")
    gap = len(rest) - len(rest.lstrip("."))
    return gap >= 5 and rest[gap:gap + 5] == "SSSSS"


def detect_units(img: np.ndarray, lay: Layout, bg: Background | None = None) -> dict[str, list[dict]]:
    """Find troops by their health bars: crimson for the enemy, light blue for yours.

    Returns {"enemies": [...], "allies": [...]}, each unit {"x", "y", "w"} plus, when an
    updated `Background` is given, "size" and "air":
      x, y  tile the unit stands on (approximate, +-1 tile)
      w     bar width in reference pixels (~20 for a bare level badge; longer once the
            unit is damaged and its health bar shows)
      size  fraction of a 2x2.5-tile box under the bar that differs from the empty
            arena (Giant/Balloon/P.E.K.K.A ~0.9+, Knight/Valkyrie ~0.5, Skeletons < 0.2)
      air   True when a detached shadow shows it flying (False also means "not sure")
    Buildings placed by players carry bars too and are reported like troops. Tower bars
    are excluded.
    """
    import cv2

    y0, y1 = lay.px(0, L.UNIT_SCAN_Y[0])[1], lay.px(0, L.UNIT_SCAN_Y[1])[1]
    xmax = lay.px(L.UNIT_SCAN_MAX_X, 0)[0]
    region = img[y0:y1, :xmax].astype(np.int16)
    kernel = np.ones((max(1, round(3 * lay.sy)), max(1, round(7 * lay.sx))), np.uint8)
    min_area = 25 * lay.sx * lay.sy
    out: dict[str, list[dict]] = {}
    for key, fn in (("enemies", _enemy_bar_px), ("allies", _own_bar_px)):
        m = fn(region)
        for box in L.UNIT_SCAN_EXCLUDE + (L.ALLY_SCAN_EXCLUDE if key == "allies" else []):
            bx0, by0, bx1, by1 = lay.box(box)
            m[max(0, by0 - y0):max(0, by1 - y0), bx0:bx1] = False
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
        n, _, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        units = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            if area < min_area or w < 10 * lay.sx or h > 30 * lay.sy:
                continue
            if key == "allies" and (h > 14 * lay.sy or w < 2 * h):
                continue  # ally bars are thin strips; spell effects are blobs
            feet_y = y0 + y + h + L.UNIT_FEET_OFFSET * lay.sy
            tx, ty = lay.px_to_tile(x + w / 2, feet_y)
            unit = {"x": round(tx, 1), "y": round(ty, 1), "w": round(w / lay.sx)}
            if bg is not None and bg.fg is not None:
                cx, top = (x + w / 2) / 2, (y0 + y + h) / 2  # half-resolution coords
                hw, hh = 22.5 * lay.sx, 45 * lay.sy
                box = bg.fg[int(top + 1):int(top + 1 + hh), max(0, int(cx - hw)):int(cx + hw)]
                unit["size"] = round(float(box.mean()), 2) if box.size else 0.0
                unit["air"] = _airborne(bg.fg, bg.shadow, cx, top, lay)
            units.append(unit)
        out[key] = sorted(_merge_close(units), key=lambda u: u["y"])
    return out


def _merge_close(units: list[dict], dx: float = 1.2, dy: float = 0.8) -> list[dict]:
    """A badge and its bar can come out as two blobs; fold near-duplicates into one."""
    merged: list[dict] = []
    for u in sorted(units, key=lambda u: -u["w"]):
        m = next((m for m in merged if abs(u["x"] - m["x"]) < dx and abs(u["y"] - m["y"]) < dy), None)
        if m is None:
            merged.append(u)
        elif "size" in u:
            m["size"] = max(m["size"], u["size"])
            m["air"] = m["air"] or u["air"]
    return merged


def read_towers(img: np.ndarray, lay: Layout) -> dict[str, float | None]:
    """Princess tower health as a fraction 0..1 (0 = destroyed).

    None means the tower stands but its bar is hidden (e.g. covered by an effect).
    The value comes from where the bright part of the bar ends, so expect +-5%.
    """
    out: dict[str, float | None] = {}
    for name, (bar, badge) in L.TOWER_BARS.items():
        b = _crop(img, lay.box(badge))
        gold = (b[..., 0] > 190) & (b[..., 1] > 140) & (b[..., 2] < 90)
        if _frac(gold) < 0.12:
            out[name] = 0.0
            continue
        x0, y0, x1, y1 = lay.box((bar[0], bar[2], bar[1], bar[3]))
        a = img[y0:y1, x0:x1].astype(np.int16)
        r, g, bl = a[..., 0], a[..., 1], a[..., 2]
        if name.startswith("enemy"):
            bright = _enemy_bar_px(a)
            dark = (r > 70) & (r < 125) & (g > 30) & (g < 70) & (bl > 55) & (bl < 100)
        else:
            bright = _own_bar_px(a)
            dark = (r > 40) & (r < 95) & (g > 55) & (g < 105) & (bl > 90) & (bl < 140)
        cols_b = np.nonzero(bright.sum(axis=0) >= 2)[0]
        cols_d = np.nonzero(dark.sum(axis=0) >= 2)[0]
        width = x1 - x0
        if cols_b.size == 0 and cols_d.size == 0:
            out[name] = None
            continue
        end = cols_b.max() + 1 if cols_b.size else 0
        if cols_d.size:
            # the dark (lost) part starts where the health ends; digits can hide either side
            end = max(end, int(cols_d.min())) if cols_b.size else int(cols_d.min())
        out[name] = round(min(1.0, float(end) / width), 2)
    return out


_DIGITS: dict[int, np.ndarray] | None = None


def _digit_templates() -> dict[int, np.ndarray]:
    global _DIGITS
    if _DIGITS is None:
        import json
        from pathlib import Path

        raw = json.loads((Path(__file__).with_name("hp_digits.json")).read_text())
        _DIGITS = {int(k): np.asarray(v, dtype=np.float32) for k, v in raw.items()}
    return _DIGITS


def _norm(a: np.ndarray) -> np.ndarray:
    a = a - a.mean()
    n = float(np.linalg.norm(a))
    return a / n if n else a


def read_tower_hp(img: np.ndarray, lay: Layout) -> dict[str, int | None]:
    """Princess tower hit points read from the digits above/below each health bar.

    None when no confident number is visible (tower destroyed, text covered by an
    effect, or a glyph that doesn't look like a digit). Digit shapes are the same for
    both sides; only the fill colour differs.
    """
    import cv2

    templates = _digit_templates()
    out: dict[str, int | None] = {}
    for name, box in L.TOWER_HP_TEXT.items():
        x0, y0, x1, y1 = lay.box(box)
        a = img[y0:y1, x0:x1].astype(np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        if name.startswith("enemy"):
            m = (r > 225) & (g > 205) & (b > 210)
        else:
            m = (r > 160) & (g > 200) & (b > 225) & (b >= r + 10)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        glyphs = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            if 12 * lay.sy <= h <= 26 * lay.sy and w <= 20 * lay.sx and area >= 20 * lay.sx * lay.sy:
                glyph = cv2.resize((lab[y:y + h, x:x + w] == i).astype(np.float32), (12, 18),
                                   interpolation=cv2.INTER_AREA)
                glyphs.append((x, y, w, h, _norm(glyph)))
        glyphs.sort(key=lambda t: t[0])
        value: int | None = None
        if 1 <= len(glyphs) <= 4:
            digits, ok = [], True
            for k, (x, y, w, h, gl) in enumerate(glyphs):
                scores = {d: float((t * gl).sum()) for d, t in templates.items()}
                best = max(scores, key=scores.get)
                if scores[best] < 0.6:
                    ok = False
                if k and (x - (glyphs[k - 1][0] + glyphs[k - 1][2]) > 8 * lay.sx or abs(y - glyphs[0][1]) > 4 * lay.sy):
                    ok = False  # not one row of adjacent digits
                digits.append(str(best))
            if ok:
                value = int("".join(digits))
        out[name] = value
    return out


def deploy_markers(img: np.ndarray, lay: Layout) -> list[tuple[float, float]]:
    """Tiles where your own cards were just deployed.

    For ~1.2 s after a drop the game floats a magenta elixir-drop bubble with a light pink
    "-N" in it, under the card's name in cream-white text. The bubble pops in low and rises
    about 2.5 tiles; L.DEPLOY_MARKER_OFFSET maps it to the drop tile ~1 s after the drop
    (watcher.MARKER_READ_S), so callers track it until then. Works for troops, buildings and
    spells alike; the opponent's plays show no bubble.

    The pink digit and the name label above it tell the bubble from other magenta: towers
    tinted while hit, health bars, elixir effects.
    """
    import cv2

    y0, y1 = lay.px(0, L.UNIT_SCAN_Y[0])[1], lay.px(0, L.UNIT_SCAN_Y[1])[1]
    a = img[y0:y1].astype(np.int16)
    k = max(1, round(3 * lay.sx))
    m = cv2.dilate(_is_magenta(a).astype(np.uint8), np.ones((k, k), np.uint8))  # the digit splits the ring
    n, _, stats, cents = cv2.connectedComponentsWithStats(m, connectivity=8)
    blobs = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (area >= 120 * lay.sx * lay.sy and 20 * lay.sx <= w <= 60 * lay.sx and h <= 70 * lay.sy):
            continue
        box = a[y:y + h, x:x + w]
        pink = ((box[..., 0] > 220) & (box[..., 1] > 120) & (box[..., 1] < 190) & (box[..., 2] > 220)).mean()
        above = a[max(0, y - round(50 * lay.sy)):y, max(0, x - round(40 * lay.sx)):x + w + round(40 * lay.sx)]
        label = float((above.min(axis=2) > 215).mean()) if above.size else 0.0
        if pink < L.DEPLOY_MARKER_MIN_PINK or label < L.DEPLOY_MARKER_MIN_LABEL:
            continue
        cx, cy = cents[i]
        tx, ty = lay.px_to_tile(cx, y0 + cy + L.DEPLOY_MARKER_OFFSET * lay.sy)
        # a card being dragged lifts its own magenta cost badge into view below the arena
        if 0 <= tx <= L.ARENA_COLS and 0 <= ty <= L.ARENA_ROWS:
            blobs.append((area, (tx, ty)))
    out: list[tuple[float, float]] = []
    for _, (x, y) in sorted(blobs, key=lambda b: -b[0]):  # the "-N" digits can split off; keep the bubble
        if all(abs(x - ox) > 1.5 or abs(y - oy) > 1.5 for ox, oy in out):
            out.append((x, y))
    return [(round(x, 1), round(y, 1)) for x, y in out]


def read_crowns(img: np.ndarray, lay: Layout) -> dict[str, int]:
    """Count gold crowns on the end-of-battle screen (opponent's row on top, yours below)."""

    def count(rows):
        n = 0
        for cx in L.CROWN_XS:
            a = _crop(img, lay.box((cx - 40, rows[0], cx + 40, rows[1])))
            if _frac(_is_gold(a)) > 0.15:
                n += 1
        return n

    return {"you": count(L.OWN_CROWN_ROWS), "opponent": count(L.ENEMY_CROWN_ROWS)}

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


def read_crowns(img: np.ndarray, lay: Layout) -> dict[str, int]:
    """Count gold crowns on the end-of-battle screen."""

    def count(centers):
        n = 0
        for cx, cy in centers:
            a = _crop(img, lay.box((cx - 40, cy - 25, cx + 40, cy + 25)))
            if _frac(_is_gold(a)) > 0.3:
                n += 1
        return n

    return {"you": count(L.OWN_CROWN_CENTERS), "opponent": count(L.ENEMY_CROWN_CENTERS)}

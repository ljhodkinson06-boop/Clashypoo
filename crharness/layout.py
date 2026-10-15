"""Screen geometry for Clash Royale, calibrated on a 900x1600 portrait display.

All constants are in reference pixels (900x1600) and are scaled to the actual
device resolution by `Layout`. The arena uses the standard 18x32 tile grid:

    x: 0 (left edge) .. 18 (right edge)
    y: 0 (your back edge, bottom of screen) .. 32 (enemy back edge, top)

Integer coordinates are tile *corners*; a tile's centre is (col + 0.5, row + 0.5).
Rows 0-14 are your side, rows 15-16 are the river, rows 17-31 the enemy side.
"""

from __future__ import annotations

from dataclasses import dataclass

REF_W, REF_H = 900, 1600

# Arena grid (measured from the grass checkerboard: 85px / 68px per 2 tiles).
ARENA_LEFT = 67.5
TILE_W = 42.5
ARENA_BOTTOM = 1234.0  # screen y of arena row 0's lower edge
TILE_H = 34.0
ARENA_COLS, ARENA_ROWS = 18, 32
RIVER_ROWS = (15, 16)
OWN_MAX_ROW = 14  # last row you can always deploy troops on

# Well-known spots in tile coords (bottom-origin).
LANDMARKS = {
    "left_bridge": (3.5, 15.5),
    "right_bridge": (14.5, 15.5),
    "own_left_princess": (3.5, 6.5),
    "own_right_princess": (14.5, 6.5),
    "own_king": (9.0, 3.0),
    "enemy_left_princess": (3.5, 25.5),
    "enemy_right_princess": (14.5, 25.5),
    "enemy_king": (9.0, 29.0),
}

# Battle HUD.
CARD_SLOT_CENTERS = [(280, 1425), (449, 1425), (618, 1425), (787, 1425)]
CARD_SLOT_W, CARD_SLOT_H = 150, 186
CARD_ART_BOX = (-55, -78, 55, 40)  # art region relative to slot centre, excludes cost bubble
NEXT_CARD_CENTER = (84, 1530)
NEXT_CARD_BOX = (52, 1490, 116, 1570)
ELIXIR_ROW_Y = 1568
ELIXIR_X0 = 247
ELIXIR_PIP_W = 62.0
ELIXIR_MAX = 10
EMOTE_BUTTON = (85, 1355)
CARD_PANEL_STRIP = (170, 1300, 890, 1320)  # solid blue strip above cards

# Home screen.
HOME_BATTLE_BUTTON = (455, 1250)
HOME_BATTLE_BUTTON_BOX = (330, 1180, 590, 1250)
HOME_MENU_BUTTON = (820, 168)
MENU_TRAINING_CAMP = (540, 522)
DIALOG_OK = (613, 922)
DIALOG_NO = (282, 922)

# End-of-battle screen.
END_OK_BUTTON = (450, 1450)
END_OK_BOX = (350, 1420, 550, 1480)
ENEMY_CROWN_CENTERS = [(240, 300), (450, 285), (655, 300)]
OWN_CROWN_CENTERS = [(240, 820), (450, 815), (655, 820)]


@dataclass(frozen=True)
class Layout:
    width: int = REF_W
    height: int = REF_H

    @property
    def sx(self) -> float:
        return self.width / REF_W

    @property
    def sy(self) -> float:
        return self.height / REF_H

    def px(self, x: float, y: float) -> tuple[int, int]:
        """Reference pixel -> device pixel."""
        return round(x * self.sx), round(y * self.sy)

    def box(self, b: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
        x0, y0 = self.px(b[0], b[1])
        x1, y1 = self.px(b[2], b[3])
        return x0, y0, x1, y1

    def tile_to_px(self, tx: float, ty: float) -> tuple[int, int]:
        """Arena tile coords (bottom-origin, may be fractional) -> device pixel."""
        return self.px(ARENA_LEFT + tx * TILE_W, ARENA_BOTTOM - ty * TILE_H)

    def px_to_tile(self, x: float, y: float) -> tuple[float, float]:
        rx, ry = x / self.sx, y / self.sy
        return (rx - ARENA_LEFT) / TILE_W, (ARENA_BOTTOM - ry) / TILE_H

    def card_slot(self, slot: int) -> tuple[int, int]:
        return self.px(*CARD_SLOT_CENTERS[slot])

    def card_art_box(self, slot: int) -> tuple[int, int, int, int]:
        cx, cy = CARD_SLOT_CENTERS[slot]
        dx0, dy0, dx1, dy1 = CARD_ART_BOX
        return self.box((cx + dx0, cy + dy0, cx + dx1, cy + dy1))


def resolve_target(target) -> tuple[float, float]:
    """Accept (x, y) tile coords or a LANDMARKS name."""
    if isinstance(target, str):
        try:
            return LANDMARKS[target]
        except KeyError:
            raise ValueError(f"unknown landmark {target!r}; known: {sorted(LANDMARKS)}") from None
    x, y = target
    return float(x), float(y)

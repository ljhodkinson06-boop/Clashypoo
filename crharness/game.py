"""High-level Clash Royale API that agents (MCP, scripts, RL loops) build on."""

from __future__ import annotations

import io
import threading
import time
from dataclasses import asdict, dataclass, field

import numpy as np

from . import layout as L
from . import vision as V
from .cards import CardLibrary
from .device import CR_PACKAGE, Device
from .layout import Layout, resolve_target

BATTLE_SECONDS = 180  # regulation time; overtime follows on a draw
DRAG_MS = 120  # card drag duration; long enough for the game to register a drop


@dataclass
class HandCard:
    slot: int
    card: str | None  # None until labelled with label_card
    cost: int | None
    kind: str | None  # troop | spell | building, if labelled
    empty: bool  # slot is between cards (just played)
    playable: bool | None  # None when the cost is unknown
    match_score: float


@dataclass
class GameState:
    screen: str  # battle | battle_end | home | loading | unknown
    timestamp: float
    elixir: float | None = None
    hand: list[HandCard] = field(default_factory=list)
    next_card: str | None = None
    # A card left selected (raised) by a tap. The game offers no way to deselect, and any
    # tap on the arena deploys it; dragging another card with play_card replaces it.
    selected_slot: int | None = None
    battle_elapsed_s: float | None = None
    crowns: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class ClashRoyale:
    def __init__(self, device: Device | None = None, library: CardLibrary | None = None):
        self.device = device or Device.connect()
        self.layout = Layout(self.device.width, self.device.height)
        self.library = library or CardLibrary()
        self._battle_started_at: float | None = None
        self._last_frame: np.ndarray | None = None
        self._last_frame_at = 0.0
        self._lock = threading.RLock()

    # --------------------------------------------------------- perception
    def frame(self) -> np.ndarray:
        with self._lock:
            self._last_frame = self.device.screenshot()
            self._last_frame_at = time.time()
            return self._last_frame

    def state(self, img: np.ndarray | None = None) -> GameState:
        img = self.frame() if img is None else img
        lay = self.layout
        screen = V.classify_screen(img, lay)
        st = GameState(screen=screen, timestamp=time.time())

        if screen == "battle":
            if self._battle_started_at is None:
                self._battle_started_at = time.time()
            st.battle_elapsed_s = round(time.time() - self._battle_started_at, 1)
            st.elixir = V.read_elixir(img, lay)
            for slot in range(4):
                empty = V.slot_is_empty(img, lay, slot)
                name, score, cost = None, 0.0, None
                if not empty:
                    name, score = self.library.match(V.card_thumbnail(img, lay, slot))
                    cost = self.library.cost(name)
                playable = None if (empty or cost is None) else st.elixir >= cost
                if empty:
                    playable = False
                st.hand.append(HandCard(slot, name, cost, self.library.kind(name), empty, playable,
                                        round(score, 3)))
            st.next_card, _ = self.library.match(V.card_thumbnail(img, lay, None))
            st.selected_slot = V.selected_slot(img, lay)
        else:
            if screen == "battle_end":
                st.crowns = V.read_crowns(img, lay)
            if screen in ("home", "battle_end"):
                self._battle_started_at = None
        return st

    def screenshot_png(self, scale: float = 0.5, grid: bool = False, img: np.ndarray | None = None) -> bytes:
        """PNG of the current (or given) frame, optionally with the tile grid drawn on top."""
        from PIL import Image

        img = self.frame() if img is None else img
        if grid:
            img = draw_grid(img, self.layout)
        pil = Image.fromarray(img)
        if scale != 1:
            pil = pil.resize((int(pil.width * scale), int(pil.height * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        pil.save(buf, format="PNG", optimize=False)
        return buf.getvalue()

    # ------------------------------------------------------------ actions
    def _recent_frame(self, max_age: float = 0.4) -> np.ndarray:
        """A fresh frame on the fast backend; on ADB reuse one taken within max_age seconds."""
        if self.device.backend == "adb" and self._last_frame is not None \
                and time.time() - self._last_frame_at < max_age:
            return self._last_frame
        return self.frame()

    def play_card(self, slot: int, target, verify: bool = True) -> dict:
        """Deploy the card in hand slot (0-3) at a tile target: (x, y) or a landmark name.

        The card is dragged onto the arena, so an illegal drop (wrong side of the
        river, not enough elixir) returns it to the hand instead of leaving it
        selected. With verify, a follow-up frame confirms elixir was spent.
        Returns {"ok": bool, "reason": str, ...}.
        """
        if slot not in range(4):
            return {"ok": False, "reason": "slot must be 0-3"}
        tx, ty = resolve_target(target)
        if not (0 <= tx <= L.ARENA_COLS and 0 <= ty <= L.ARENA_ROWS):
            return {"ok": False, "reason": f"target ({tx}, {ty}) is outside the 18x32 arena"}

        with self._lock:
            before = self._recent_frame()
            lay = self.layout
            if V.classify_screen(before, lay) != "battle":
                return {"ok": False, "reason": "not in a battle"}
            if V.slot_is_empty(before, lay, slot):
                return {"ok": False, "reason": "slot is empty (next card still sliding in)"}
            elixir_before = V.read_elixir(before, lay)
            name, _ = self.library.match(V.card_thumbnail(before, lay, slot))
            cost = self.library.cost(name)
            if cost is not None and elixir_before < cost:
                return {"ok": False, "reason": f"not enough elixir ({elixir_before} < {cost})", "card": name}

            card_px = lay.card_slot(slot)
            target_px = lay.tile_to_px(tx, ty)
            self.device.swipe(*card_px, *target_px, duration_ms=DRAG_MS)
            result = {"card": name, "target_tile": [tx, ty], "elixir_before": elixir_before}
            if not verify:
                return {"ok": True, "reason": "sent (unverified)", **result}

            # Poll briefly: the elixir drop / empty slot shows up within ~100-200 ms of the drop.
            poll = 0.05 if self.device.backend == "nemu" else 0.1
            deadline = time.time() + 0.6
            saw_battle = False
            while time.time() < deadline:
                time.sleep(poll)
                after = self.frame()
                if V.classify_screen(after, lay) != "battle":
                    continue  # transient overlay or the battle just ended
                saw_battle = True
                elixir_after = V.read_elixir(after, lay)
                result["elixir_after"] = elixir_after
                if elixir_before - elixir_after >= 0.4 or V.slot_is_empty(after, lay, slot):
                    return {"ok": True, "reason": "deployed", **result}
            if not saw_battle:
                return {"ok": True, "reason": "unverified (battle screen not visible after drop)", **result}

            if ty >= L.RIVER_ROWS[0]:
                reason = ("rejected: troops and buildings can only be dropped on your side "
                          "(rows 0-14) unless an enemy princess tower has fallen")
            else:
                reason = "rejected: invalid placement or not enough elixir"
            return {"ok": False, "reason": reason, **result}

    def tap(self, x: float, y: float) -> None:
        self.device.tap(x, y)

    def tap_tile(self, tx: float, ty: float) -> None:
        self.device.tap(*self.layout.tile_to_px(tx, ty))

    def back(self) -> None:
        self.device.back()

    def label_card(self, slot: int | None, name: str, cost: int | None = None, kind: str | None = None) -> dict:
        """Teach the recogniser what is in a hand slot (slot=None labels the 'Next' card)."""
        img = self.frame()
        if V.classify_screen(img, self.layout) != "battle":
            return {"ok": False, "reason": "labelling only works during a battle"}
        if slot is not None and V.slot_is_empty(img, self.layout, slot):
            return {"ok": False, "reason": "slot is empty right now"}
        if kind not in (None, "troop", "spell", "building"):
            return {"ok": False, "reason": "kind must be troop, spell or building"}
        self.library.add(name, cost, V.card_thumbnail(img, self.layout, slot), kind)
        return {"ok": True, "known_cards": sorted(self.library.cards)}

    # -------------------------------------------------------- navigation
    def wait_for(self, screens: str | tuple[str, ...], timeout: float = 30, poll: float = 0.5) -> GameState:
        screens = (screens,) if isinstance(screens, str) else screens
        deadline = time.time() + timeout
        while True:
            st = self.state()
            if st.screen in screens or time.time() > deadline:
                return st
            time.sleep(poll)

    def ensure_game_running(self) -> None:
        if self.device.foreground_package() != CR_PACKAGE:
            self.device.launch_game(wait=8)

    def go_home(self, timeout: float = 30) -> GameState:
        """Best effort return to the home screen (dismisses end screens and popups)."""
        self.ensure_game_running()
        deadline = time.time() + timeout
        while time.time() < deadline:
            st = self.state()
            if st.screen == "home":
                return st
            if st.screen == "battle_end":
                self.device.tap(*self.layout.px(*L.END_OK_BUTTON))
                time.sleep(2.5)
            elif st.screen in ("battle", "loading"):
                return st  # can't leave a live battle
            else:
                self.device.back()
                time.sleep(1.2)
        return self.state()

    def start_training_match(self) -> GameState:
        """Start a Training Camp match vs the AI (no trophies at stake)."""
        st = self.go_home()
        if st.screen != "home":
            return st
        lay = self.layout
        self.device.tap(*lay.px(*L.HOME_MENU_BUTTON))
        time.sleep(1.0)
        self.device.tap(*lay.px(*L.MENU_TRAINING_CAMP))
        time.sleep(1.2)
        self.device.tap(*lay.px(*L.DIALOG_OK))
        self._battle_started_at = None
        return self.wait_for("battle", timeout=40)

    def start_ladder_match(self) -> GameState:
        """Press the main Battle button (Trophy Road: real opponents, trophies at stake)."""
        st = self.go_home()
        if st.screen != "home":
            return st
        self.device.tap(*self.layout.px(*L.HOME_BATTLE_BUTTON))
        self._battle_started_at = None
        return self.wait_for("battle", timeout=90)

    def finish_battle(self) -> GameState:
        """Wait for the end screen, record the result, and tap OK."""
        st = self.wait_for(("battle_end", "home"), timeout=400, poll=1)
        if st.screen == "battle_end":
            time.sleep(4)  # crowns animate in; read them once they settle
            st = self.state()
            self.device.tap(*self.layout.px(*L.END_OK_BUTTON))
        return st


def draw_grid(img: np.ndarray, lay: Layout) -> np.ndarray:
    """Overlay the 18x32 tile grid with coordinates every 2 tiles."""
    import cv2

    out = img.copy()
    overlay = out.copy()
    for c in range(L.ARENA_COLS + 1):
        x0, y0 = lay.tile_to_px(c, 0)
        x1, y1 = lay.tile_to_px(c, L.ARENA_ROWS)
        cv2.line(overlay, (x0, y0), (x1, y1), (255, 255, 255), 2 if c % 2 == 0 else 1)
    for r in range(L.ARENA_ROWS + 1):
        x0, y0 = lay.tile_to_px(0, r)
        x1, y1 = lay.tile_to_px(L.ARENA_COLS, r)
        color = (0, 200, 255) if r in (15, 17) else (255, 255, 255)
        cv2.line(overlay, (x0, y0), (x1, y1), color, 2 if r % 2 == 0 else 1)
    out = cv2.addWeighted(overlay, 0.35, out, 0.65, 0)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.45 * lay.sx
    for c in range(0, L.ARENA_COLS, 2):
        x, y = lay.tile_to_px(c + 0.5, 0.2)
        cv2.putText(out, str(c), (x - 6, y), font, scale, (0, 0, 0), 3)
        cv2.putText(out, str(c), (x - 6, y), font, scale, (255, 255, 0), 1)
    for r in range(0, L.ARENA_ROWS, 2):
        x, y = lay.tile_to_px(0.05, r + 0.5)
        cv2.putText(out, str(r), (x, y + 5), font, scale, (0, 0, 0), 3)
        cv2.putText(out, str(r), (x, y + 5), font, scale, (255, 255, 0), 1)
    return out

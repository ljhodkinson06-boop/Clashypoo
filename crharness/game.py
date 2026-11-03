"""High-level Clash Royale API that agents (MCP, scripts, RL loops) build on."""

from __future__ import annotations

import io
import threading
import time
from dataclasses import asdict, dataclass, field

import numpy as np

from . import knowledge as K
from . import layout as L
from . import vision as V
from .cards import MATCH_THRESHOLD, CardLibrary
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
    # Troops seen by their health bars, as tile positions: [{"x", "y", "w"}] sorted by y
    # (closest to your back wall first). Approximate: +-1 tile, overlapping units merge.
    enemies: list[dict] = field(default_factory=list)
    allies: list[dict] = field(default_factory=list)
    # Princess tower health 0..1 (0 = destroyed, None = not readable this frame) and,
    # when the printed number could be read, exact hit points.
    towers: dict = field(default_factory=dict)
    tower_hp: dict = field(default_factory=dict)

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
        # Per hand slot: the card confirmed there and unconfirmed (greyed) looks seen before
        # confirmation. A slot's card only changes after it is played (slot goes empty).
        self._slots: list[dict | None] = [None] * 4
        self._slots_seen_at = 0.0
        # Deck cycle: the card that refills a slot is the one played four plays before
        # (hand 4 + queue 4). Names of cards deployed via play_card, and per slot the
        # card expected to arrive there next.
        self._played: list[str | None] = []
        self._incoming: list[str | None] = [None] * 4
        self._seen_empty = [False] * 4  # slot observed empty since its last identification
        self.background = V.Background()  # empty-arena model for unit sizes; reset each battle
        self._tower_zero_since: dict[str, float] = {}
        self._hp: dict[str, int] = {}  # confirmed hit points per tower (only ever decrease)
        self._hp_max: dict[str, int] = {}
        self._hp_pending: dict[str, int] = {}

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
                self.background.reset()
                self._tower_zero_since.clear()
                self._hp, self._hp_max, self._hp_pending = {}, {}, {}
                self._played, self._incoming, self._seen_empty = [], [None] * 4, [False] * 4
            st.battle_elapsed_s = round(time.time() - self._battle_started_at, 1)
            st.elixir = V.read_elixir(img, lay)
            # Slot memory is only trusted if we looked recently enough not to miss a play.
            fresh = time.time() - self._slots_seen_at < 0.8
            self._slots_seen_at = time.time()
            for slot in range(4):
                empty = V.slot_is_empty(img, lay, slot)
                name, score, cost = None, 0.0, None
                if empty:
                    self._slots[slot] = None
                    self._seen_empty[slot] = fresh or self._seen_empty[slot]
                else:
                    thumb = V.card_thumbnail(img, lay, slot)
                    name, score = self.library.match(thumb)
                    name = self._remember_slot(slot, name, score, thumb, fresh)
                    cost = self.library.cost(name)
                playable = None if (empty or cost is None) else st.elixir >= cost
                if empty:
                    playable = False
                st.hand.append(HandCard(slot, name, cost, self.library.kind(name), empty, playable,
                                        round(score, 3)))
            st.next_card, _ = self.library.match(V.card_thumbnail(img, lay, None))
            st.selected_slot = V.selected_slot(img, lay)
            self.background.update(img)
            units = V.detect_units(img, lay, self.background)
            st.enemies, st.allies = units["enemies"], units["allies"]
            st.tower_hp = self._confirm_hp(V.read_tower_hp(img, lay))
            st.towers = self._smooth_towers(V.read_towers(img, lay))
            for name, hp in st.tower_hp.items():  # exact numbers beat the bar estimate
                if st.towers.get(name) == 0.0:
                    st.tower_hp[name] = 0
                elif hp is not None:
                    st.towers[name] = round(hp / self._hp_max[name], 3)
        else:
            if screen == "battle_end":
                st.crowns = V.read_crowns(img, lay)
            if screen in ("home", "battle_end"):
                self._battle_started_at = None
        return st

    def _confirm_hp(self, readings: dict) -> dict:
        """Accept a tower's hit points once two consecutive reads agree; ignore increases
        (towers don't heal), so a half-covered number can't fake a big drop."""
        out = {}
        for name, v in readings.items():
            cur = self._hp.get(name)
            if v is not None and (cur is None or v <= cur):
                prev = self._hp_pending.get(name)
                if prev is not None and abs(v - prev) <= max(60, prev // 10):
                    self._hp[name] = cur = v
                    self._hp_max[name] = max(self._hp_max.get(name, 0), v)
                self._hp_pending[name] = v
            out[name] = cur
        return out

    def _smooth_towers(self, towers: dict) -> dict:
        """A tower only counts as destroyed after reading 0 for 1.5 s: spell flashes and
        crown pop-ups can hide a badge for a moment. Until then it's reported as None."""
        now = time.time()
        out = {}
        for name, hp in towers.items():
            if hp == 0.0:
                since = self._tower_zero_since.setdefault(name, now)
                out[name] = 0.0 if now - since >= 1.5 else None
            else:
                self._tower_zero_since.pop(name, None)
                out[name] = hp
        return out

    def _plausible(self, slot: int, guess: str, thumb: np.ndarray) -> bool:
        """The deck-cycle guess must be the best match among cards not already in hand."""
        in_hand = {m["name"] for i, m in enumerate(self._slots) if i != slot and m and m["name"]}
        if guess in in_hand:
            return False
        scores = {k: v for k, v in self.library.scores(thumb).items() if k not in in_hand}
        return bool(scores) and max(scores, key=scores.get) == guess

    def _remember_slot(self, slot: int, name: str | None, score: float, thumb: np.ndarray, fresh: bool) -> str | None:
        """Carry a card's identity across greyed-out frames, guess new arrivals from the deck
        cycle, and learn greyed looks once a card is confirmed."""
        mem = self._slots[slot] if fresh else None
        if mem is None:
            arrived = fresh and self._seen_empty[slot]  # watched this slot refill
            mem = {"name": None, "pending": [], "guess": self._incoming[slot] if arrived else None}
            if arrived:
                self._incoming[slot], self._seen_empty[slot] = None, False
        if name is not None and score >= MATCH_THRESHOLD:
            if mem["name"] is None:
                for t in mem["pending"][-2:]:  # greyed looks of this same card, seen before it lit up
                    self.library.add_sample(name, t)
            mem = {"name": name, "pending": [], "guess": None}
        elif mem["name"] is not None:
            name = mem["name"]
        elif name is None and mem["guess"] and self._plausible(slot, mem["guess"], thumb):
            name = mem["name"] = mem["guess"]
        elif len(mem["pending"]) < 8:
            mem["pending"].append(thumb)
        self._slots[slot] = mem
        return name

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
            if name is None and self._slots[slot]:
                name = self._slots[slot]["name"]  # identified earlier, greyed now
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
                    self.note_played(slot, name)
                    return {"ok": True, "reason": "deployed", **result}
            if not saw_battle:
                return {"ok": True, "reason": "unverified (battle screen not visible after drop)", **result}

            if ty >= L.RIVER_ROWS[0]:
                reason = ("rejected: troops and buildings can only be dropped on your side "
                          "(rows 0-14) unless an enemy princess tower has fallen")
            else:
                reason = "rejected: invalid placement or not enough elixir"
            return {"ok": False, "reason": reason, **result}

    def note_played(self, slot: int, name: str | None) -> None:
        """Record a card leaving the hand (played by us or, in coach mode, seen played by
        the player) so the deck cycle can name the card that later refills a slot."""
        self._played.append(name)
        self._incoming[slot] = self._played[-5] if len(self._played) >= 5 else None
        self._slots[slot] = None  # a new card is coming: drop the old identity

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
        known = K.lookup(name)
        if known:  # canonical spelling, and cost/kind from the card table unless given
            name = known.name
            cost = known.cost if cost is None else cost
            kind = known.kind if kind is None else kind
        self.library.add(name, cost, V.card_thumbnail(img, self.layout, slot), kind)
        return {"ok": True, "card": name, "cost": cost, "kind": kind, "known_cards": sorted(self.library.cards)}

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

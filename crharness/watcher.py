"""Watches a battle from the screen alone and reports the moves the player makes.

This is the coach's eyes. It never sends input: a play is inferred when a hand slot
empties, its cost from the elixir drop over the next half second, and the card is named
from its art (learned with `label_card`, or automatically from the deck list, see
DeckLearner). Where it landed comes from the magenta "-N elixir" bubble the game floats
over every drop (vision.deploy_markers); for troops the new allied health bars are a
fallback. A move is reported once its cost is settled ("move"), and again once its
landing spot is known or given up on ("placed").

    w = Watcher(cr, deck=["Hog Rider", "Musketeer", ...])
    for event in w.step(cr.state()):
        ...
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from . import knowledge as K
from . import vision as V
from .game import ClashRoyale, GameState
from .strategy import AirTracker, ElixirClock

PLACE_TIMEOUT_S = 2.5  # troops appear (deploy animation, then a health bar) within this
COST_WINDOW_S = 0.5  # the elixir bar can lag the empty slot by a frame or two
DRAG_TIMEOUT_S = 10.0  # a slot empty this long with no elixir spent: not a play
SAME_CARD_SCORE = 0.9  # the art back in an emptied slot this close to the old: the drag was cancelled
MARKER_WINDOW_S = 1.6  # the deploy bubble shows from ~0.4 s to ~1.6 s after the drop
# The bubble pops in low and rises ~2.5 tiles while it shows; DEPLOY_MARKER_OFFSET is
# calibrated for where it is this long after the drop, so it is tracked until then.
MARKER_READ_S = 0.95
MARKER_SAME_TILES = 1.5  # a bubble this close to one seen before the play is that older bubble
NEW_ALLY_RADIUS = 1.3  # an allied bar this far from every bar in the previous frame is new
LEAK_AFTER_S = 2.0  # full elixir for this long counts as leaking


@dataclass
class PlayerMove:
    t: float  # battle seconds when the play was seen
    wall: float  # time.time() of the same moment
    slot: int
    card: str | None
    cost: int | None
    elixir_before: float
    elixir_after: float
    multiplier: int  # elixir speed x1/x2/x3 at the time
    enemies: list[dict] = field(default_factory=list)  # board when it was played
    allies: list[dict] = field(default_factory=list)
    towers: dict = field(default_factory=dict)
    pos: tuple[float, float] | None = None  # landing tile, once seen
    placed: bool = False  # position search finished (pos may still be None)
    reported: bool = False  # "move" event sent (cost settled)
    old_markers: list = field(default_factory=list)  # deploy bubbles already on screen at the play
    thumb: np.ndarray | None = field(default=None, repr=False)  # the card's art just before the play
    bubble: tuple[float, float] | None = field(default=None, repr=False)  # tracked deploy bubble
    confirmed: bool = False  # elixir dropped or a new card filled the slot (else it may be a drag)
    peak: float = 0.0  # highest elixir since the slot emptied (it keeps refilling during a drag)

    @property
    def info(self) -> K.Card | None:
        return K.lookup(self.card)

    @property
    def kind(self) -> str | None:
        return self.info.kind if self.info else None

    @property
    def lane(self) -> str | None:
        if self.pos is None:
            return None
        return "left" if self.pos[0] < 9 else "right"

    def name(self) -> str:
        return self.card or (f"that {self.cost}-elixir card" if self.cost else "that card")

    def to_dict(self) -> dict:
        return {"t": self.t, "slot": self.slot, "card": self.card, "cost": self.cost, "kind": self.kind,
                "elixir_before": self.elixir_before, "elixir_after": self.elixir_after,
                "multiplier": self.multiplier, "pos": [round(v, 1) for v in self.pos] if self.pos else None,
                # what was on screen at the play, so a comment can be checked afterwards
                "enemies": _units(self.enemies), "allies": _units(self.allies),
                "towers": {k: (round(v, 3) if v is not None else None) for k, v in (self.towers or {}).items()}}


def _units(units: list[dict] | None) -> list[list]:
    """[x, y, size, air] per unit, rounded."""
    return [[round(u["x"], 1), round(u["y"], 1), round(u.get("size", 0), 2), bool(u.get("air"))]
            for u in units or []]


@dataclass
class Event:
    kind: str  # battle_start | move | placed | leak | battle_end
    t: float
    move: PlayerMove | None = None
    data: dict = field(default_factory=dict)


class DeckLearner:
    """Names unrecognised cards from the deck list: a play's elixir drop gives its cost,
    and when only one unlearned deck card has that cost, the art seen in the slot before
    the play is stored as that card. Ties resolve once the other cards are learned."""

    def __init__(self, cr: ClashRoyale, deck: list[str] | None):
        self.cr = cr
        self.deck = [K.canonical_name(n) for n in deck or []]

    def unlearned(self) -> list[str]:
        return [n for n in self.deck if n not in self.cr.library.cards]

    def learn(self, cost: int | None, thumb: np.ndarray | None, in_hand: list[str] = ()) -> str | None:
        """`in_hand`: names shown in the other slots, which the played card can't be."""
        if thumb is None or not self.deck:
            return None
        left = self.unlearned()
        fits = [n for n in left if (K.lookup(n) and K.lookup(n).cost == cost)]
        if len(fits) != 1 and len(left) == 1 and cost is None:
            fits = left
        if len(fits) != 1 and cost is not None:
            # a learned card that went unrecognised (a poor first sample, an evolved look):
            # the cards on show rule out the others of that cost
            fits = [n for n in self.deck if K.lookup(n) and K.lookup(n).cost == cost and n not in in_hand]
        if len(fits) != 1:
            return None
        card = K.lookup(fits[0])
        self.cr.library.add(fits[0], card.cost if card else cost, thumb, card.kind if card else None)
        return fits[0]


BATTLE_CONFIRM_FRAMES = 3  # consecutive battle frames (with a hand and elixir) before a battle starts
SCENERY_LEARN_S = 1.0  # nothing either player deploys shows a health bar this early


class Watcher:
    def __init__(self, cr: ClashRoyale, deck: list[str] | None = None):
        self.cr = cr
        self.learner = DeckLearner(cr, deck)
        self.clock = ElixirClock()
        self.air = AirTracker()
        self._confirm = 0
        self.reset()

    def reset(self) -> None:
        self.in_battle = False
        self.moves: list[PlayerMove] = []
        self._prev: GameState | None = None
        self._thumbs: list[np.ndarray | None] = [None] * 4  # last unselected look of each slot
        self._names: list[str | None] = [None] * 4
        self._elixir_hist: list[tuple[float, float]] = []
        self._open: list[PlayerMove] = []  # plays whose cost or landing spot is still being read
        self._markers: list[tuple[float, float]] = []  # deploy bubbles in the previous frame
        self._full_since: float | None = None
        self._leak_reported = False
        self._scenery: list[tuple[float, float]] = []  # unit-like marks seen before anyone could deploy

    def multiplier(self, st: GameState) -> int:
        m = self.clock.multiplier()
        if m is not None:
            return m
        return 2 if (st.battle_elapsed_s or 0) >= 120 else 1

    # ----------------------------------------------------------------- main
    def step(self, st: GameState, img: np.ndarray | None = None) -> list[Event]:
        events: list[Event] = []
        if st.screen != "battle":
            if self.in_battle and st.screen in ("battle_end", "home"):
                events.append(Event("battle_end", self._prev.battle_elapsed_s if self._prev else 0,
                                    data={"crowns": st.crowns}))
                self.in_battle = False
                self._prev = None
            return events
        t = st.battle_elapsed_s or 0.0
        if not self.in_battle:
            # a misread end or menu screen can look like a battle for a frame or two
            playable = st.elixir is not None and sum(not h.empty for h in st.hand) >= 3
            self._confirm = self._confirm + 1 if playable else 0
            if self._confirm < BATTLE_CONFIRM_FRAMES:
                return events
            self.reset()
            self.in_battle = True
            self.clock, self.air = ElixirClock(), AirTracker()
            events.append(Event("battle_start", t))
        self._drop_scenery(st)
        self.clock.observe(st.timestamp, st.elixir)
        self.air.observe(st.timestamp, st.enemies)
        for u in st.enemies:  # keep the air flag through frames where the shadow is hidden
            u["air"] = u.get("air") or self.air.is_flying(st.timestamp, u)
        if st.elixir is not None:
            self._elixir_hist.append((st.timestamp, st.elixir))
            self._elixir_hist = [h for h in self._elixir_hist if st.timestamp - h[0] <= 1.0]

        frame = img if img is not None else self.cr._last_frame
        markers = V.deploy_markers(frame, self.cr.layout) if frame is not None else []
        prev = self._prev
        if prev is not None:
            for slot in range(4):
                was, now = prev.hand[slot], st.hand[slot]
                if not was.empty and now.empty:
                    self._on_play(st, slot)
                elif was.empty and not now.empty:
                    self._slot_refilled(st, slot, frame)
        events += self._settle(st, markers)
        events += self._leak(st)
        self._markers = markers

        # remember each slot's look for naming / learning the card when it is played
        for h in st.hand:
            if h.empty:
                continue
            self._names[h.slot] = h.card
            if frame is not None and st.selected_slot != h.slot:
                self._thumbs[h.slot] = V.card_thumbnail(frame, self.cr.layout, h.slot)
        self._prev = st
        return events

    def _drop_scenery(self, st: GameState) -> None:
        """Remove marks that aren't troops: anything off the arena, and anything already
        there in the first seconds (arena decorations, tower parts), when no troop can be."""
        early = st.battle_elapsed_s is not None and st.battle_elapsed_s <= SCENERY_LEARN_S
        for key in ("enemies", "allies"):
            units = [u for u in getattr(st, key) if -0.5 <= u["x"] <= 18.5 and -0.5 <= u["y"] <= 32.5]
            if early:
                self._scenery += [(u["x"], u["y"]) for u in units]
            setattr(st, key, [u for u in units if not any(abs(u["x"] - x) <= 0.6 and abs(u["y"] - y) <= 0.6
                                                          for x, y in self._scenery)])

    def _on_play(self, st: GameState, slot: int) -> None:
        before = max((e for ts, e in self._elixir_hist if st.timestamp - ts <= 0.8), default=st.elixir or 0)
        name = self._names[slot]
        m = PlayerMove(t=st.battle_elapsed_s or 0.0, wall=st.timestamp, slot=slot, card=name,
                       cost=self.cr.library.cost(name) if name else None, elixir_before=round(before, 1),
                       elixir_after=round(st.elixir or 0.0, 1), multiplier=self.multiplier(st),
                       enemies=[dict(u) for u in st.enemies], allies=[dict(u) for u in st.allies],
                       towers=dict(st.towers), old_markers=list(self._markers), thumb=self._thumbs[slot])
        m.peak = m.elixir_before
        self._open.append(m)  # a slot also empties while its card is being dragged: confirm first

    def _slot_refilled(self, st: GameState, slot: int, frame) -> None:
        """A card is back in an emptied slot: the same card means the drag was cancelled, a
        different one means the play happened (the next card cycled in)."""
        m = next((m for m in self._open if m.slot == slot and not m.confirmed), None)
        if m is None:
            return
        same = st.hand[slot].card is not None and st.hand[slot].card == m.card
        if not same and st.hand[slot].card is None and m.thumb is not None and frame is not None:
            thumb = V.card_thumbnail(frame, self.cr.layout, slot)
            same = float((thumb * m.thumb).sum()) >= SAME_CARD_SCORE
        if same:
            self._open.remove(m)
        else:
            self._confirm_play(m, st)

    def _confirm_play(self, m: PlayerMove, st: GameState) -> None:
        if st.timestamp - m.wall > COST_WINDOW_S:  # held before release: time and board from the drop
            m.t, m.wall = st.battle_elapsed_s or m.t, st.timestamp
            m.elixir_before, m.multiplier = round(m.peak, 1), self.multiplier(st)
            m.elixir_after = round(st.elixir if st.elixir is not None else m.elixir_after, 1)
            m.enemies, m.allies = [dict(u) for u in st.enemies], [dict(u) for u in st.allies]
            m.towers, m.old_markers = dict(st.towers), list(self._markers)
        m.confirmed = True
        self.cr.note_played(m.slot, m.card)
        if self._thumbs[m.slot] is m.thumb:
            self._thumbs[m.slot], self._names[m.slot] = None, None

    def _settle(self, st: GameState, markers: list) -> list[Event]:
        """Finish open plays: cost (and card, via the deck) after COST_WINDOW_S, landing spot
        from the first fresh deploy bubble, or for troops from new allied bars."""
        events: list[Event] = []
        t = st.battle_elapsed_s or 0.0
        claimed: list[tuple[float, float]] = []
        claimed_allies: list[dict] = []
        for m in sorted(self._open, key=lambda m: m.wall):
            if not m.confirmed:
                if st.elixir is not None:
                    if st.elixir <= m.peak - 0.6:
                        self._confirm_play(m, st)
                    else:
                        m.peak = max(m.peak, st.elixir)
                if not m.confirmed:
                    if st.timestamp - m.wall > DRAG_TIMEOUT_S:
                        self._open.remove(m)
                    continue
            age = st.timestamp - m.wall
            if m.pos is None:
                self._track_bubble(m, age, markers, claimed)
            if not m.reported:
                if st.elixir is not None:
                    m.elixir_after = round(min(m.elixir_after, st.elixir), 1)
                if age < COST_WINDOW_S:
                    continue
                drop = m.elixir_before - m.elixir_after
                if m.cost is None and drop >= 0.6:
                    m.cost = int(round(drop))
                if m.card is None:
                    m.card = self.learner.learn(m.cost, m.thumb,
                                                [n for i, n in enumerate(self._names) if i != m.slot and n])
                    if m.card and K.lookup(m.card):
                        m.cost = K.lookup(m.card).cost
                m.reported = True
                self.moves.append(m)
                events.append(Event("move", t, m))
            if m.pos is None and m.bubble is None and m.kind != "spell" and age > MARKER_WINDOW_S:
                # no bubble seen: take allied bars that weren't there at the play (allies
                # already on the board may have walked ~1.2 tiles/s since)
                reach = NEW_ALLY_RADIUS + 1.2 * age
                new = [u for u in st.allies if u["y"] <= 21 and u not in claimed_allies and
                       all(math.dist((u["x"], u["y"]), (o["x"], o["y"])) > reach for o in m.allies)]
                if new:
                    group = [u for u in new if math.dist((u["x"], u["y"]), (new[0]["x"], new[0]["y"])) <= 3.0]
                    m.pos = (sum(u["x"] for u in group) / len(group), sum(u["y"] for u in group) / len(group))
                    claimed_allies += group
            if m.pos is not None or age >= PLACE_TIMEOUT_S:
                m.placed = True
                self._open.remove(m)
                events.append(Event("placed", t, m))
        return events

    @staticmethod
    def _track_bubble(m: PlayerMove, age: float, markers: list, claimed: list) -> None:
        """Follow this play's deploy bubble as it rises; read it MARKER_READ_S after the drop."""
        free = [mk for mk in markers if mk not in claimed]
        if m.bubble is None:
            if age > MARKER_WINDOW_S:
                return
            fresh = [mk for mk in free if all(math.dist(mk, o) > MARKER_SAME_TILES for o in m.old_markers)]
            if m.kind != "spell":  # troops land on your side, or in the pocket of a fallen tower
                fallen = [x for name, x in (("enemy_left", 3.5), ("enemy_right", 14.5)) if m.towers.get(name) == 0]
                fresh = [mk for mk in fresh if mk[1] <= 16.5 or any(abs(mk[0] - x) <= 5 and mk[1] <= 21.5
                                                                    for x in fallen)]
            if not fresh:
                return
            m.bubble = fresh[0]
        else:
            nxt = [mk for mk in free if abs(mk[0] - m.bubble[0]) <= 0.8 and -0.5 <= mk[1] - m.bubble[1] <= 1.5]
            if nxt:
                m.bubble = min(nxt, key=lambda mk: math.dist(mk, m.bubble))
            elif age > MARKER_WINDOW_S:
                m.pos = m.bubble  # it faded before the read time: last sighting is the best guess
                return
            else:
                return
        claimed.append(m.bubble)
        if age >= MARKER_READ_S:
            m.pos = m.bubble

    def _leak(self, st: GameState) -> list[Event]:
        if st.elixir is None or st.elixir < 9.95:
            self._full_since, self._leak_reported = None, False
            return []
        self._full_since = self._full_since or st.timestamp
        if not self._leak_reported and st.timestamp - self._full_since >= LEAK_AFTER_S:
            self._leak_reported = True
            return [Event("leak", st.battle_elapsed_s or 0.0)]
        return []


def watch_loop(cr: ClashRoyale, watcher: Watcher, on_events, stop=lambda: False, hz: float = 8.0) -> None:
    """Poll the screen and pass each frame's events (and state) to on_events(events, st)."""
    period = 1.0 / hz
    while not stop():
        t0 = time.time()
        img = cr.frame()
        st = cr.state(img)
        on_events(watcher.step(st, img), st)
        time.sleep(max(0.0, period - (time.time() - t0)) if st.screen == "battle" else 0.5)

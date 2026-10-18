"""Real-time Clash Royale strategy: turns a GameState into the next card play.

LLM agents are far too slow to micro-manage a battle (a Hog Rider crosses the bridge
and hits a tower in about four seconds), so the harness ships this engine as the
"spinal cord": it defends, counter-pushes, manages elixir and spends spells, while an
agent sets the high-level plan (lane, aggression) between calls. STRATEGY.md explains
the principles it encodes.

The engine only sees what the vision layer reports: enemy/ally positions and sizes,
princess tower health, elixir and the hand. It can't name enemy units, so it reasons
about groups (how many units, how big, where, whether they were seen flying) and
picks the card whose roles (knowledge.py) fit best, preferring cheap answers.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import asdict, dataclass

from . import knowledge as K
from .game import GameState, HandCard

LANE_X = {"left": 3.5, "right": 14.5}
CENTER_X = 9.0
OWN_MAX_Y = 14.0  # deepest row on your side a troop may be dropped (pocket aside)
BRIDGE_HALF_WIDTH = 1.6  # ground units cross within this many tiles of a bridge centre
ENEMY_TOWERS = {"left": (3.5, 25.5), "right": (14.5, 25.5)}
OWN_TOWERS = {"left": (3.5, 6.5), "right": (14.5, 6.5)}
# Building spots that pull lane attackers (Giant, Hog, Balloon...) toward the middle,
# into range of both princess towers and the king. First is the default.
BUILDING_SPOTS = {"left": [(8.0, 9.5), (6.5, 11.0)], "right": [(10.0, 9.5), (11.5, 11.0)]}
BIG_SIZE, MEDIUM_SIZE = 0.8, 0.4  # Background-based unit size thresholds (see vision.detect_units)
UNKNOWN_CARD = K.Card("?", 4, "troop", K.GROUND, False, frozenset({"mini_tank"}))


@dataclass
class Params:
    """Tunable knobs. Defaults were tuned in Training Camp matches (see STRATEGY.md)."""

    push_elixir: float = 9.3  # bank this much before pushing without a win condition (x1 elixir)
    push_elixir_double: float = 7.5  # ... in double/triple elixir
    win_push_elixir: float = 7.0  # start a push with a win condition card from this much (x1)
    win_push_elixir_double: float = 6.0
    reserve_after_push: float = 2.0  # keep this much for defence after an offensive play (x2/x3)
    reserve_single: float = 4.0  # ... in single elixir, where it refills slowly
    opener_s: float = 4.0  # play a first card by now: early tempo beats waiting for the opponent
    low_tower_hp: float = 0.3  # an enemy tower this low gets pushed at lower elixir
    low_tower_bonus: float = 1.5  # elixir knocked off the push threshold for it
    support_elixir: float = 5.0  # elixir needed to add a card behind an ongoing counter-push
    threat_y: float = 19.5  # enemies closer than this row are incoming
    early_building_y: float = 23.0  # big enemy units this close get a pulling building early
    defend_cooldown_s: float = 1.6  # min time between two defensive plays in the same lane
    overcommit: float = 1.15  # stop defending a push once elixir spent > this x its estimated value
    big_spell_min_units: int = 3
    small_spell_min_units: int = 3
    finish_tower_hp: float = 0.08  # Lightning-class spell a tower at or below this fraction
    value_spell_keep: float = 2.0  # elixir to keep after an offensive spell
    leak_elixir: float = 9.6  # at this elixir, any sensible play beats wasting the regen (x1)
    leak_elixir_double: float = 9.0  # refill is faster in double/triple elixir: spend earlier
    leak_elixir_triple: float = 8.5
    aggression: float = 0.5  # 0 = defend and counter-push only, 1 = push whenever possible


@dataclass
class Group:
    """A cluster of enemy (or allied) units close to each other."""

    units: list[dict]
    x: float
    y: float
    front_y: float  # the unit deepest into your side
    air_count: int = 0  # units known to fly (detached shadow, or crossed the river off-bridge)

    @property
    def count(self) -> int:
        return len(self.units)

    @property
    def has_air(self) -> bool:
        return self.air_count > 0

    @property
    def all_air(self) -> bool:
        return self.air_count >= self.count

    @property
    def lane(self) -> str:
        return "left" if self.x < CENTER_X else "right"

    @property
    def max_size(self) -> float:
        return max((u.get("size", 0.0) for u in self.units), default=0.0)

    @property
    def big(self) -> bool:
        return self.max_size >= BIG_SIZE

    @property
    def swarm(self) -> bool:
        """Several small units (Skeleton Army, Goblin Gang, Bats, spawned goblins)."""
        return self.count >= 3 and self.max_size < MEDIUM_SIZE + 0.15

    @property
    def value(self) -> float:
        """Rough elixir value of the group, from unit sizes."""
        return sum(5.5 if u.get("size", 0) >= BIG_SIZE else 3.0 if u.get("size", 0) >= MEDIUM_SIZE else 1.2
                   for u in self.units)


@dataclass
class Move:
    slot: int
    card: str
    target: tuple[float, float]
    intent: str  # defend | opener | spell | push | support | finish | leak
    reason: str
    lane: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["target"] = [round(self.target[0], 1), round(self.target[1], 1)]
        return d


def cluster(units: list[dict], radius: float = 3.0) -> list[Group]:
    """Single-linkage clustering of units within `radius` tiles."""
    groups: list[list[dict]] = []
    for u in units:
        near = [g for g in groups if any(math.dist((u["x"], u["y"]), (v["x"], v["y"])) <= radius for v in g)]
        merged = [u]
        for g in near:
            merged += g
            groups.remove(g)
        groups.append(merged)
    return [Group(units=g, x=sum(u["x"] for u in g) / len(g), y=sum(u["y"] for u in g) / len(g),
                  front_y=min(u["y"] for u in g)) for g in groups]


POCKET_MAX_Y = 20.0  # once an enemy princess tower falls, troops can drop up to here in its lane


def clamp_own_side(x: float, y: float, max_y: float = OWN_MAX_Y) -> tuple[float, float]:
    """Keep a troop/building drop on your side (or in an opened pocket, max_y) and off the
    tower footprints."""
    x = min(17.5, max(0.5, x))
    y = min(max_y, max(0.5, y))
    for tx, ty in OWN_TOWERS.values():  # princess towers occupy ~3x3 tiles
        if abs(x - tx) < 1.8 and abs(y - ty) < 1.8:
            y = ty + 2.2 if y >= ty else ty - 2.2
    if abs(x - CENTER_X) < 2.3 and y < 4.6:  # king tower
        y = 4.8
    return x, y


class ElixirClock:
    """Infers the elixir multiplier (x1/x2/x3) from how fast elixir refills."""

    BASE_RATE = 1 / 2.8  # elixir per second in single elixir

    def __init__(self):
        self.samples: list[tuple[float, float]] = []

    def observe(self, t: float, elixir: float | None) -> None:
        if elixir is None:
            return
        if self.samples and (elixir < self.samples[-1][1] - 0.2 or elixir >= 9.95):
            self.samples = []  # a play or a full bar breaks the refill run
        if elixir < 9.95:
            self.samples.append((t, elixir))
        self.samples = [s for s in self.samples if t - s[0] <= 4.0]

    def multiplier(self) -> int | None:
        if len(self.samples) < 4 or self.samples[-1][0] - self.samples[0][0] < 1.5:
            return None
        (t0, e0), (t1, e1) = self.samples[0], self.samples[-1]
        m = (e1 - e0) / (t1 - t0) / self.BASE_RATE
        return 3 if m > 2.5 else 2 if m > 1.5 else 1


class AirTracker:
    """Remembers where flyers were seen, so the flag survives frames where the shadow is
    hidden (crowded fights). Evidence: the vision layer's detached-shadow test, or a unit
    crossing the river away from a bridge (ground troops can't)."""

    MEMORY_S = 4.0

    def __init__(self):
        self.sightings: list[tuple[float, float, float]] = []  # (t, x, y)

    def observe(self, t: float, enemies: list[dict]) -> None:
        for u in enemies:
            on_river = 14.5 <= u["y"] <= 17.5
            off_bridge = all(abs(u["x"] - bx) > BRIDGE_HALF_WIDTH + 0.6 for bx in LANE_X.values())
            if u.get("air") or (on_river and off_bridge):
                self.sightings.append((t, u["x"], u["y"]))
        self.sightings = [s for s in self.sightings if t - s[0] < self.MEMORY_S]

    def is_flying(self, t: float, u: dict) -> bool:
        # flyers move ~1 tile/s, so allow a sighting to have drifted that far
        return any(math.dist((x, y), (u["x"], u["y"])) <= 1.2 + 1.0 * (t - st) for st, x, y in self.sightings)


@dataclass
class _Played:
    t: float
    lane: str | None
    intent: str
    cost: int
    card: K.Card
    target: tuple[float, float]


class Strategy:
    def __init__(self, params: Params | None = None, lane: str | None = None, seed: int | None = None):
        self.p = params or Params()
        self.rng = random.Random(seed)
        self.preferred_lane = lane  # None: pick by enemy tower health
        self.clock = ElixirClock()
        self.air = AirTracker()
        self.history: list[_Played] = []
        self.last_reason = ""
        self._push_lane: str | None = None

    # ------------------------------------------------------------ bookkeeping
    def observe(self, st: GameState) -> None:
        self.clock.observe(st.timestamp, st.elixir)
        self.air.observe(st.timestamp, st.enemies)

    def record(self, move: Move, ok: bool, t: float | None = None) -> None:
        if ok:
            card = K.lookup(move.card) or UNKNOWN_CARD
            self.history.append(_Played(t or time.time(), move.lane, move.intent, card.cost, card, move.target))

    def multiplier(self, st: GameState) -> int:
        m = self.clock.multiplier()
        if m is not None:
            return m
        return 2 if (st.battle_elapsed_s or 0) >= 120 else 1

    # --------------------------------------------------------------- helpers
    def _hand(self, st: GameState) -> list[tuple[HandCard, K.Card]]:
        out = []
        for h in st.hand:
            if h.empty:
                continue
            card = K.lookup(h.card)
            if card is None:
                if h.card is not None and h.cost is not None:  # labelled, but not in the table
                    card = K.Card(h.card, h.cost, h.kind or "troop", K.GROUND, False, frozenset())
                else:
                    card = UNKNOWN_CARD
            out.append((h, card))
        return out

    def _recent(self, now: float, within: float, lane: str | None = None, intent: str | None = None) -> list[_Played]:
        return [p for p in self.history if now - p.t <= within and (intent is None or p.intent == intent)
                and (lane is None or p.lane == lane)]

    def _groups(self, st: GameState) -> list[Group]:
        groups = cluster(st.enemies)
        for g in groups:
            g.air_count = sum(1 for u in g.units if self.air.is_flying(st.timestamp, u))
        return sorted(groups, key=lambda g: g.front_y)

    @staticmethod
    def _allies_near(st: GameState, g: Group, radius: float = 4.5) -> list[dict]:
        return [a for a in st.allies if math.dist((a["x"], a["y"]), (g.x, g.y)) <= radius]

    def _free_building_spot(self, now: float, lane: str) -> tuple[float, float]:
        """A pulling spot not taken by one of our buildings placed in the last ~35 s."""
        taken = [p.target for p in self._recent(now, 35.0) if p.card.kind == "building"]
        for spot in BUILDING_SPOTS[lane]:
            if all(math.dist(spot, t) > 1.5 for t in taken):
                return spot
        return BUILDING_SPOTS[lane][0]

    # ---------------------------------------------------------------- decide
    def decide(self, st: GameState) -> Move | None:
        if st.screen != "battle" or st.elixir is None:
            return None
        hand = self._hand(st)
        if not hand:
            return None
        for step in (self._defend, self._opener, self._finish_towers, self._value_spell,
                     self._support_counterpush, self._push, self._avoid_leak):
            move = step(st, hand)
            if move is not None:
                self.last_reason = move.reason
                return move
        return None

    # 1. defence ---------------------------------------------------------
    def _defend(self, st: GameState, hand) -> Move | None:
        now = st.timestamp
        for g in self._groups(st):
            early_big = g.big and g.front_y < self.p.early_building_y
            if g.front_y >= self.p.threat_y and not early_big:
                continue
            if g.front_y >= 17.5 and not (g.big or g.count >= 3):
                continue  # small stuff still on their side: let it come to us
            urgent = g.front_y < 9.5  # at or past our princess tower line
            if g.value <= 1.5 and not urgent:
                continue  # a lone small unit: the tower handles it, save elixir for real pushes
            allies = self._allies_near(st, g)
            recent = self._recent(now, 8.0, g.lane, "defend")
            spent = sum(p.cost for p in recent)
            fresh = sum(1 for p in recent if p.card.kind == "troop")  # already among `allies`
            have = spent + 1.5 * max(0, len(allies) - fresh)
            if have > self.p.overcommit * g.value and not (urgent and not allies):
                continue  # enough is already committed: trade elixir positively
            if len(allies) >= g.count and not g.big and not urgent:
                continue  # our troops are already on it
            if (self._recent(now, self.p.defend_cooldown_s, g.lane, "defend") and not urgent
                    and have >= 0.8 * g.value):
                continue  # let the last defender land and engage first
            move = self._answer(st, hand, g, urgent, early_only=g.front_y >= self.p.threat_y)
            if move is not None:
                return move
        return None

    def _answer(self, st: GameState, hand, g: Group, urgent: bool, early_only: bool) -> Move | None:
        elixir = st.elixir or 0
        scored = []
        for h, c in hand:
            if early_only and c.kind != "building":
                continue  # far away still: only a pulling building is worth placing this early
            if g.value <= 1.5 and c.cost > 2:
                continue  # never pay 3+ elixir for a 1-2 elixir unit
            s, target, why = self._defense_score(st, c, g, urgent)
            if s <= 0:
                continue
            s -= 0.22 * c.cost  # cheaper answers first: positive elixir trades win games
            s -= 0.5 * max(0.0, c.cost - g.value)  # paying more than the threat is worth
            scored.append((s, h, c, target, why))
        if not scored:
            return None
        scored.sort(key=lambda r: -r[0])
        best = scored[0]
        affordable = [r for r in scored if elixir >= r[2].cost and r[0] > 0.6]
        if elixir >= best[2].cost:
            s, h, c, target, why = best
        elif affordable and (urgent or affordable[0][0] >= best[0] - 1.0
                             or (best[2].cost - elixir) * 2.8 / self.multiplier(st) > 1.5):
            # the best answer is too far off: a nearly-as-good one now beats waiting
            s, h, c, target, why = affordable[0]
        else:
            return None  # the best answer is about a second away: wait for it
        tags = ("big " if g.big else "") + ("air " if g.all_air else "air+ground " if g.has_air else "")
        desc = f"{g.count} {tags}unit(s) at ({g.x:.0f},{g.front_y:.0f}) {g.lane}"
        return Move(h.slot, c.name, target, "defend", f"{why} vs {desc}", g.lane)

    def _defense_score(self, st: GameState, c: K.Card, g: Group, urgent: bool):
        """(score, target, why) for answering group g with card c; score <= 0 means don't."""
        gx, gy = g.x, g.front_y
        maybe_air = g.has_air or g.big  # an unconfirmed big unit may be a Balloon or Lava Hound
        if c.kind == "spell":
            if g.all_air and c.name in K.GROUND_ONLY_SPELLS:
                return 0, None, ""
            if c.has("spell_big") and gy < 16 and (g.count >= self.p.big_spell_min_units
                                                   or (g.count >= 2 and (g.big or g.value >= 6))):
                return 3.6 + 0.3 * g.count, (g.x, g.y), "big spell on a clump"
            if c.has("spell_small") and (g.swarm or (g.count >= 2 and g.max_size < 0.25)):
                y = gy - 1.0 if c.name == "The Log" else g.y  # the Log rolls forward from where it lands
                return 3.6, (g.x, max(0.5, y)), "small spell on a swarm"
            return 0, None, ""
        if c.has("win_condition") and c.targets == K.BUILDINGS:
            return 0, None, ""  # building-targeting cards can't defend
        if g.all_air and not c.hits_air:
            return 0, None, ""
        if c.kind == "building":
            if urgent:
                return 0.9, clamp_own_side(CENTER_X, 7.0), "late building as a distraction"
            score = 4.4 if g.big else 2.4
            return score, self._free_building_spot(st.timestamp, g.lane), "building in the middle to pull"
        # troops: meet the push inside princess tower range (y <= ~11) so the tower helps
        inward = 0.5 if g.lane == "left" else -0.5
        target = clamp_own_side(gx + inward, gy - 1.0 if urgent else min(gy - 2.5, 11.0))
        ranged = c.name in K.RANGED
        if ranged:  # shoot from behind the fight, inside tower range
            target = clamp_own_side(gx + inward, min(gy - 4.0, 9.5))
        score, why = 1.2, "defender"
        if c.has("splash") and g.count >= 2 and not (g.big and g.count == 1):
            score, why = 3.3 + 0.2 * min(g.count, 4), "splash vs group"
            if not ranged:  # melee splash (Valkyrie, Dark Prince...) lands on top of the group
                target = clamp_own_side(g.x, min(gy - 0.5, OWN_MAX_Y))
        elif c.has("dps") and (g.big or g.count == 1):
            score, why = 3.4 + (0.6 if g.big else 0), "high dps vs big unit"
        elif c.hits_air and maybe_air and not c.has("swarm", "cycle"):
            score, why = 3.3, "air-capable defender vs big unit"
        elif c.has("swarm", "cycle") and g.count == 1 and c.cost <= 2:
            if gy > 12:
                return 0, None, ""  # distract once it's at the tower, not at the bridge
            score, why = 2.0, "cheap distraction"
            target = clamp_own_side(gx, gy - 1.5)
        elif c.has("mini_tank"):
            score, why = 2.3, "mini tank to soak hits"
        elif c.has("support"):
            score, why = 2.0, "ranged support behind the tower"
            lane_x = LANE_X[g.lane]
            target = clamp_own_side(lane_x + (1.5 if g.lane == "left" else -1.5), min(gy - 3.5, 5.0))
        if maybe_air and not c.hits_air:
            score -= 2.0 if g.has_air else 1.3  # a flyer this card can't touch is (or may be) there
        if g.swarm and c.has("swarm") and not c.has("splash"):
            score -= 1.5  # swarms trade badly into groups with splash support
        if g.swarm and c.has("dps") and not c.has("splash"):
            score -= 1.5  # single-target damage gets surrounded by swarms (Mini P.E.K.K.A rule)
        if ranged and st.towers.get(f"own_{g.lane}") == 0.0 and not self._allies_near(st, g):
            score -= 1.0  # fragile ranged troops need a tower or a front-liner: never alone
        return score, target, why

    # 2. spells ---------------------------------------------------------------
    def _finish_towers(self, st: GameState, hand) -> Move | None:
        for side in ("left", "right"):
            hp = st.towers.get(f"enemy_{side}")
            if hp is None or hp <= 0 or hp > self.p.finish_tower_hp:
                continue
            for h, c in hand:
                if c.kind == "spell" and c.has("spell_big", "spell_small") and (st.elixir or 0) >= c.cost:
                    if c.has("spell_small") and hp > 0.012:
                        continue  # small spells do ~1% of a tower: only for the last few hit points
                    return Move(h.slot, c.name, ENEMY_TOWERS[side], "finish",
                                f"enemy {side} tower at {hp:.0%}: finish it", side)
        # last 30 s of regulation or overtime and not ahead: chip the weaker tower with spells
        el = st.battle_elapsed_s or 0
        if el >= 150 and not self._ahead(st) and not any(g.front_y < 17 for g in self._groups(st)):
            side = self._weaker_enemy_side(st)
            for h, c in hand:
                if c.has("spell_big") and (st.elixir or 0) >= c.cost + 2:
                    return Move(h.slot, c.name, ENEMY_TOWERS[side], "finish", "late-game spell chip", side)
        return None

    @staticmethod
    def _ahead(st: GameState) -> bool:
        """More enemy princess towers down than ours (king towers aren't read)."""
        down = lambda side: sum(1 for s in ("left", "right") if st.towers.get(f"{side}_{s}") == 0.0)
        return down("enemy") > down("own")

    def _value_spell(self, st: GameState, hand) -> Move | None:
        """Big spell on a clump on their side, preferably one that also hits a tower."""
        groups = self._groups(st)
        if any(g.front_y < 16 for g in groups):
            return None  # enemies on our side: spells are for defence now
        for h, c in hand:
            if not c.has("spell_big") or (st.elixir or 0) - c.cost < self.p.value_spell_keep:
                continue
            for g in groups:
                near_tower = next((s for s, (tx, ty) in ENEMY_TOWERS.items()
                                   if math.dist((g.x, g.y), (tx, ty)) <= 3.5
                                   and (st.towers.get(f"enemy_{s}") or 0) > 0), None)
                need = 2 if near_tower else self.p.big_spell_min_units + 1
                if g.count >= need:
                    target = (g.x, g.y)
                    if near_tower:  # shift toward the tower so it's hit too
                        tx, ty = ENEMY_TOWERS[near_tower]
                        target = ((2 * g.x + tx) / 3, (2 * g.y + ty) / 3)
                    return Move(h.slot, c.name, target, "spell",
                                f"{c.name} on {g.count} units" + (f" + {near_tower} tower" if near_tower else ""),
                                g.lane)
        return None

    # 3. offence ------------------------------------------------------------
    def _weaker_enemy_side(self, st: GameState) -> str:
        hp = {s: st.towers.get(f"enemy_{s}") for s in ("left", "right")}
        alive = {s: (1.0 if v is None else v) for s, v in hp.items() if v is None or v > 0}
        if len(alive) == 1:
            return next(iter(alive))
        if len(alive) == 2 and abs(alive["left"] - alive["right"]) >= 0.05:
            return "left" if alive["left"] < alive["right"] else "right"
        return self._push_lane or "left"

    def _choose_push_lane(self, st: GameState) -> str:
        if self.preferred_lane in LANE_X:
            return self.preferred_lane
        hp = [st.towers.get(f"enemy_{s}") for s in ("left", "right")]
        if any(v is not None and v < 0.97 for v in hp):
            return self._weaker_enemy_side(st)
        if self._push_lane is None:
            self._push_lane = self.rng.choice(["left", "right"])
        return self._push_lane

    def _support_counterpush(self, st: GameState, hand) -> Move | None:
        """Turn a lone unit into a push: back up our own fresh push, or defenders that
        survived and are walking up a lane."""
        now, elixir = st.timestamp, st.elixir or 0
        if self.p.aggression <= 0.1 or self._unanswered(st, 15.0):
            return None
        own_push = next((p for p in reversed(self._recent(now, 4.0, intent="push"))
                         if p.card.kind == "troop"), None)
        if own_push and not self._recent(now, now - own_push.t, own_push.lane, "support"):
            lane, back_y = own_push.lane, own_push.target[1]
        else:
            win_reserve = 1.0 if self.multiplier(st) == 1 else 0.0
            has_win = any(c.has("win_condition") and c.kind == "troop" and elixir >= c.cost + win_reserve
                          for _, c in hand)
            movers = [a for a in st.allies if 11.0 <= a["y"] <= 27.0]
            by_lane = {s: [a for a in movers if (a["x"] < CENTER_X) == (s == "left")] for s in LANE_X}
            lane = max(by_lane, key=lambda s: sum(0.5 + a.get("size", 0) for a in by_lane[s]))
            if not by_lane[lane]:
                return None
            if elixir < self.p.support_elixir and not has_win and not self._lane_open_or_low(st, lane):
                return None  # a win condition in front of survivors is worth it even when low
            # a tank in front of even one survivor makes a push; anything else needs more on the field
            if sum(0.5 + a.get("size", 0) for a in by_lane[lane]) < (1.0 if has_win else 1.8):
                return None
            if self._recent(now, 6.0, lane, "support"):
                return None
            back_y = min(a["y"] for a in by_lane[lane])
            at_tower = [a for a in by_lane[lane] if a["y"] >= 21]
            if at_tower and elixir < 8 and not self._lane_open_or_low(st, lane):
                return None  # the push is already hitting the tower: don't overcommit, wait
        options = []
        finishing = self._lane_open_or_low(st, lane)
        reserve = 0.0 if finishing else self.p.reserve_single if self.multiplier(st) == 1 else self.p.reserve_after_push
        win_reserve = 1.0 if self.multiplier(st) == 1 and not finishing else 0.0
        for h, c in hand:
            if c.kind in ("spell", "building"):
                continue
            if elixir - c.cost < (win_reserve if c.has("win_condition") else reserve):
                continue
            if c.has("cycle", "swarm") and not c.has("win_condition"):
                continue
            rank = 3 if c.has("win_condition") else 2 if c.has("dps", "splash", "support") else 1 if c.has("mini_tank") else 0
            if rank:
                options.append((rank, -c.cost, h, c))
        if not options:
            return None
        _, _, h, c = max(options, key=lambda o: (o[0], o[1]))
        max_y = self._max_y(st, lane)
        y = max_y if c.targets == K.BUILDINGS else min(max_y, back_y - 1.5)
        target = clamp_own_side(LANE_X[lane], y, max_y)
        return Move(h.slot, c.name, target, "support", f"back up the push in the {lane} lane", lane)

    def _unanswered(self, st: GameState, row: float) -> bool:
        """Enemy groups past `row` that our own troops aren't already fighting."""
        return any(g.front_y < row and (g.big or len(self._allies_near(st, g)) < g.count)
                   for g in self._groups(st))

    def _lane_open_or_low(self, st: GameState, lane: str) -> bool:
        """The enemy tower in this lane is down (king exposed) or nearly down."""
        hp = st.towers.get(f"enemy_{lane}")
        return hp is not None and hp <= self.p.low_tower_hp

    def _max_y(self, st: GameState, lane: str) -> float:
        return POCKET_MAX_Y if st.towers.get(f"enemy_{lane}") == 0.0 else OWN_MAX_Y

    def _push(self, st: GameState, hand) -> Move | None:
        elixir = st.elixir or 0
        mult = self.multiplier(st)
        has_win = any(c.has("win_condition") and c.kind != "spell" for _, c in hand)
        if has_win:
            need = self.p.win_push_elixir if mult == 1 else self.p.win_push_elixir_double
        else:
            need = self.p.push_elixir if mult == 1 else self.p.push_elixir_double
        aggression = self.p.aggression + (0.3 if (st.battle_elapsed_s or 0) >= 180 else 0.0)  # overtime
        need -= 2.0 * (aggression - 0.5)
        lane = self._choose_push_lane(st)
        hp = st.towers.get(f"enemy_{lane}")
        if hp is not None and 0 < hp <= self.p.low_tower_hp:
            need -= self.p.low_tower_bonus  # a low tower is worth pushing for
        if elixir < need:
            return None
        if self._unanswered(st, 17.0):
            return None  # enemy troops on our side: keep the elixir for defence
        lx = LANE_X[lane]
        allies_ahead = any(abs(a["x"] - lx) < 3 and a["y"] > 9 for a in st.allies)
        # enemy units waiting on their side of this lane (a defensive building, ranged troops)
        defenders = any(abs(u["x"] - lx) < 4 and u["y"] >= 17 for u in st.enemies)
        options = []
        for h, c in hand:
            if c.kind == "spell":
                continue
            if elixir - c.cost < (1.0 if c.has("win_condition") else self.p.reserve_after_push):
                continue
            lone_support = c.has("support", "splash") and not c.has("win_condition", "tank", "mini_tank", "spawner")
            if lone_support and not allies_ahead:
                continue  # support troops never go alone: they need a tank in front
            if c.has("cycle", "swarm") and not c.has("win_condition"):
                continue  # cheap units alone at the bridge just feed the enemy elixir
            if c.has("win_condition") and c.kind != "building":
                rank = 5
                target = (lx, 1.5) if (c.has("tank") and mult == 1 and elixir >= 9) else (lx, OWN_MAX_Y)
            elif c.has("tank"):
                rank = 4
                target = (lx, 1.5) if mult == 1 else (lx, 11.0)
            elif c.has("spawner") and c.kind == "building":
                rank = 4  # spawners in the middle: they pressure the lane and still pull attackers
                target = self._free_building_spot(st.timestamp, lane)
            elif c.has("mini_tank"):
                rank = 3.5  # a sturdy front-liner first; damage dealers follow behind it
                target = (lx, OWN_MAX_Y)
            elif c.has("dps"):
                rank = 4 if defenders else 3  # high damage breaks a defensive building first
                target = (lx, OWN_MAX_Y)
            elif c.has("support", "splash"):
                rank = 2
                target = (lx, 11.0)
            elif c.kind == "building":
                rank = 1
                target = self._free_building_spot(st.timestamp, lane)
            else:
                rank = 1
                target = (lx, OWN_MAX_Y)
            if c.kind != "building" and target[1] >= OWN_MAX_Y:
                target = (target[0], self._max_y(st, lane))  # pocket drop once their tower is down
            options.append((rank + self.rng.random() * 0.5, h, c, clamp_own_side(*target, self._max_y(st, lane))))
        if not options:
            return None
        _, h, c, target = max(options, key=lambda o: o[0])
        self._push_lane = lane
        return Move(h.slot, c.name, target, "push", f"{elixir:.1f} elixir and no threats: push {lane}", lane)

    def _opener(self, st: GameState, hand) -> Move | None:
        """First card within a few seconds: early tempo makes the opponent react, and waiting
        for them to commit first just loses elixir to the cap."""
        if self.history or (st.battle_elapsed_s or 0) < self.p.opener_s:
            return None
        if any(g.front_y < 20 for g in self._groups(st)):
            return None  # they opened first: _defend answers that
        lane = self._choose_push_lane(st)
        options = []
        for h, c in hand:
            if c.kind == "spell" or (st.elixir or 0) < c.cost:
                continue
            if c.kind == "building":
                rank, target = (3 if c.has("spawner") else 1), self._free_building_spot(st.timestamp, lane)
            elif c.has("win_condition") and not c.has("tank"):
                continue  # a lone Hog at the bridge in the first seconds walks into a full defence
            elif c.has("tank"):
                rank, target = 1, clamp_own_side(LANE_X[lane], 1.5)
            else:  # a cheap troop behind the tower: it cycles and can join a slow push
                rank, target = 2 - c.cost / 10, clamp_own_side(LANE_X[lane], 2.5)
            options.append((rank, h, c, target))
        if not options:
            return None
        _, h, c, target = max(options, key=lambda o: o[0])
        return Move(h.slot, c.name, target, "opener", "opening tempo: first card early", lane)

    def _avoid_leak(self, st: GameState, hand) -> Move | None:
        mult = self.multiplier(st)
        limit = {1: self.p.leak_elixir, 2: self.p.leak_elixir_double}.get(mult, self.p.leak_elixir_triple)
        if (st.elixir or 0) < limit:
            return None
        lane = self._choose_push_lane(st)
        troops = [(c.cost, h, c) for h, c in hand if c.kind != "spell"]
        if not troops:
            return None
        _, h, c = min(troops, key=lambda o: o[0])
        if c.kind == "building":
            target = self._free_building_spot(st.timestamp, lane)
        else:
            target = clamp_own_side(LANE_X[lane], 1.5)  # behind the tower: it walks up as a slow push
        return Move(h.slot, c.name, target, "leak", "elixir full: don't waste regeneration", lane)

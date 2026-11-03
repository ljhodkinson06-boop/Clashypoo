"""Turns the player's moves into short coaching lines.

Each rule is tagged with the J-* id it carries in COACHING.md, which records what the
rule is based on and how reliable that knowledge is. Rules only fire on evidence the
vision layer can see (health bars, elixir, tower health), and the wording stays hedged
where the evidence is rough: enemy push values are estimated from unit sizes.

    judge = Judge()
    for c in judge.handle(watcher.step(st), st):
        voice.say(c.text, c.priority)
"""

from __future__ import annotations

import math
import time
from collections import Counter
from dataclasses import asdict, dataclass

from . import knowledge as K
from . import layout as L
from .game import GameState
from .strategy import BIG_SIZE, MEDIUM_SIZE, cluster
from .watcher import Event, PlayerMove

# Spells judged on what they remove. Control spells (Tornado, Freeze, Vines...) are not.
DAMAGE_SPELLS = {"Arrows", "Zap", "Giant Snowball", "Barbarian Barrel", "The Log", "Fireball", "Poison",
                 "Earthquake", "Void", "Lightning", "Rocket"}
SPELL_REACH = 3.5  # enemies this close to a spell's drop spot count as its targets (Fireball r=2.5, +slack)
# Rolling spells hit a strip in front of the drop spot instead: (half width, roll length) in
# tiles, with slack. Wiki ranges: The Log rolls ~10 tiles, Barbarian Barrel ~4.5.
ROLL_PATH = {"The Log": (2.0, 11.0), "Barbarian Barrel": (2.0, 5.5)}
LEAVES_TROOP = {"Barbarian Barrel"}  # never "hit nothing": it still deploys a Barbarian
KITE_MIN_TILES = 2.0  # a ground card this close to the air units is under them, not kiting them
TOWER_HALF = 1.5  # a crown tower's half-size in tiles: a spell reaching its edge hits it
# The drop spot can be a few tiles off (another play's bubble, units hidden under the spell's
# flash), so "hit nothing" needs every enemy this much further away than the spell reaches.
MISS_SLACK = 3.0
ENEMY_TOWERS = {"enemy_left": L.LANDMARKS["enemy_left_princess"], "enemy_right": L.LANDMARKS["enemy_right_princess"],
                "enemy_king": L.LANDMARKS["enemy_king"]}
SPELL_WINDOW_S = 1.6  # time for a spell (or Poison's first ticks) to show its result
LANE_CLEAR_S = 2.0  # a defence ends once no enemy has been on your side of a lane this long
DEDUPE_S = 15.0  # the same rule isn't repeated within this
OWN_SIDE_Y = 17.5  # enemies below this row are on your side or crossing the river
# Tower falls (COACHING.md "Coaching style: Ryley"): said a few seconds after the fall, once
# the moment's own line (e.g. J-FINISH) is out, and only after the bar reads 0 this long.
TOWER_FALL_SAY_S = 3.0


@dataclass
class Comment:
    t: float
    tone: str  # good | bad | tip
    rule: str  # J-* id in COACHING.md
    text: str
    priority: int = 1  # 1 minor .. 3 important; decides what gets said when lines compete
    card: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _lane(x: float) -> str:
    return "left" if x < 9 else "right"


def _near(units: list[dict], pos: tuple[float, float], r: float) -> list[dict]:
    return [u for u in units if math.dist((u["x"], u["y"]), pos) <= r]


def _spell_targets(m: PlayerMove) -> list[dict]:
    """Enemies a spell could reach from its drop spot: a circle, or a forward strip for rolling spells."""
    if m.card in ROLL_PATH:
        half, length = ROLL_PATH[m.card]
        x, y = m.pos
        return [u for u in m.enemies if not u.get("air") and abs(u["x"] - x) <= half and y - 1.0 <= u["y"] <= y + length]
    return _near(m.enemies, m.pos, SPELL_REACH)


def _maybe_hit(m: PlayerMove) -> list[dict]:
    """Enemies the spell could have hit, allowing for a misread drop spot."""
    if m.pos is None:
        return list(m.enemies)
    if m.card in ROLL_PATH:
        return _spell_targets(m)
    return _near(m.enemies, m.pos, SPELL_REACH + MISS_SLACK)


def _tower_in_reach(m: PlayerMove, enemy_towers: dict) -> bool:
    """Did the spell land where it must hit a standing enemy tower? Its damage there is too
    small for the bar reading (+-5%) to show reliably, so geometry decides."""
    if m.pos is None:
        return False
    x, y = m.pos
    for key, (tx, ty) in ENEMY_TOWERS.items():
        if key != "enemy_king" and enemy_towers.get(key) == 0.0:
            continue  # destroyed
        if m.card in ROLL_PATH:
            half, length = ROLL_PATH[m.card]
            if abs(tx - x) <= half + TOWER_HALF and y - 1.0 <= ty <= y + length + TOWER_HALF:
                return True
        elif math.dist((tx, ty), (x, y)) <= SPELL_REACH + TOWER_HALF - 1.0:
            return True
    return False


def push_value(units: list[dict]) -> float:
    """Rough elixir value of enemy units from their on-screen size. Small units are
    capped as a group: fifteen Skeletons are a 3-elixir card, not fifteen cards."""
    big = sum(1 for u in units if u.get("size", 0) >= BIG_SIZE)
    med = sum(1 for u in units if MEDIUM_SIZE <= u.get("size", 0) < BIG_SIZE)
    small = len(units) - big - med
    return 5.5 * big + 3.0 * med + min(4.0, 0.8 * small)


def _single_target_melee(c: K.Card) -> bool:
    return (c.kind == "troop" and c.targets == K.GROUND and c.name not in K.RANGED
            and not c.has("splash", "swarm") and c.has("dps", "mini_tank", "tank", "champion"))


@dataclass
class _Defence:
    lane: str
    start: float
    last_seen: float
    peak_value: float
    tower_start: float | None
    spent: float = 0.0
    plays: int = 0


@dataclass
class _PendingSpell:
    move: PlayerMove
    due: float
    enemy_towers: dict


class Judge:
    def __init__(self, verbosity: int = 2):
        self.verbosity = verbosity  # 1 mistakes + big moments, 2 default, 3 everything
        self.reset()

    def reset(self) -> None:
        self.comments: list[Comment] = []
        self._last_rule: dict[str, float] = {}
        self._defences: dict[str, _Defence] = {}
        self._spells: list[_PendingSpell] = []
        self._moves: list[PlayerMove] = []
        self._enemy_seen = False
        self._last_defence_end: dict[str, float] = {}
        self._towers: dict[str, float] = {}  # last standing reading of each princess tower
        self._fallen: dict[str, float] = {}  # tower -> clock when its bar first read 0
        self._down: set[str] = set()  # announced: towers don't come back (rubble can misread as ~0.5%)
        self._now = time.time()  # clock of the frame being judged (st.timestamp)

    # ------------------------------------------------------------------ api
    def handle(self, events: list[Event], st: GameState) -> list[Comment]:
        out: list[Comment] = []
        self._now = st.timestamp
        for ev in events:
            if ev.kind == "battle_start":
                self.reset()
                out += self._say(ev.t, "tip", "START", "Coach is watching. Good luck.", 1, min_verbosity=2)
            elif ev.kind == "move":
                self._moves.append(ev.move)
                out += self._on_move(ev.move, st)
            elif ev.kind == "placed":
                out += self._on_placed(ev.move)
            elif ev.kind == "leak":
                out += self._on_leak(ev.t, st)
            elif ev.kind == "battle_end":
                out += self._summary(ev.t, ev.data.get("crowns"))
        if st.screen == "battle":
            if st.enemies:
                self._enemy_seen = True
            out += self._check_spells(st)
            out += self._track_defence(st)
            out += self._track_towers(st)
        return out

    # ------------------------------------------------------------ plumbing
    def _say(self, t: float, tone: str, rule: str, text: str, priority: int = 1, card: str | None = None,
             min_verbosity: int = 1) -> list[Comment]:
        if self.verbosity < min_verbosity:
            return []
        if self._now - self._last_rule.get(rule, -1e9) < DEDUPE_S:
            return []
        self._last_rule[rule] = self._now
        c = Comment(round(t, 1), tone, rule, text, priority, card)
        self.comments.append(c)
        return [c]

    # --------------------------------------------------------------- moves
    def _on_move(self, m: PlayerMove, st: GameState) -> list[Comment]:
        if m.kind == "spell" and m.card in DAMAGE_SPELLS:
            enemy_towers = {k: v for k, v in m.towers.items() if k.startswith("enemy")}
            self._spells.append(_PendingSpell(m, m.wall + SPELL_WINDOW_S, enemy_towers))
        return []

    def _on_placed(self, m: PlayerMove) -> list[Comment]:
        if m.pos is None:
            return []
        self._charge_defence(m)
        c = m.info
        if c is None or c.kind == "spell":
            return []
        name, pos, t = m.card, m.pos, m.t
        enemies_own_side = [u for u in m.enemies if u["y"] <= OWN_SIDE_Y]
        out: list[Comment] = []

        # J-SWARM: single-target melee into a swarm
        if _single_target_melee(c):
            for g in cluster(_near(m.enemies, pos, 4.0), radius=2.0):
                if g.swarm and math.dist((g.x, g.y), pos) <= 2.5:
                    out += self._say(t, "bad", "J-SWARM", f"{name} into a swarm gets surrounded.", 2, name)
                    break

        # J-AIR: a ground-only defender against air. Dropped away from troop-targeting air
        # units it kites them across into tower range, which is a real defence; only one
        # dropped right under them just stands there being hit.
        if c.targets == K.GROUND and c.kind in ("troop", "building") and pos[1] <= 14.5:
            near = _near(enemies_own_side, pos, 5.0)
            if near and all(u.get("air") for u in near):
                if _near(near, pos, KITE_MIN_TILES):
                    out += self._say(t, "bad", "J-AIR", f"{name} can't hit air.", 2, name)
                else:
                    out += self._say(t, "good", "J-AIR", "Good kite into tower range.", 1, name, min_verbosity=3)

        # J-RANGED: ranged troop dropped on top of the enemy
        if name in K.RANGED and not c.flying and pos[1] <= 15:
            if _near([u for u in enemies_own_side if not u.get("air")], pos, 1.5):
                out += self._say(t, "tip", "J-RANGED", f"{name} too close. Keep ranged troops behind the fight.",
                                 1, name)

        # J-PULL: defensive building timing
        if c.kind == "building" and c.has("building") and not c.has("siege"):
            big = [u for u in m.enemies if u.get("size", 0) >= BIG_SIZE and u["y"] <= 25]
            if big:
                front = min(big, key=lambda u: u["y"])
                at_tower = front["y"] <= 9.5 and abs(front["x"] - (3.5 if front["x"] < 9 else 14.5)) <= 3.5
                in_zone = abs(pos[0] - 9) <= 3.5 and 7 <= pos[1] <= 13
                if at_tower:
                    out += self._say(t, "tip", "J-PULL", "Building came too late to pull.", 1, name)
                elif in_zone and front["y"] >= 12:
                    out += self._say(t, "good", "J-PULL", f"Nice pull with {name}.", 1, name, min_verbosity=2)

        if c.has("win_condition") and c.kind != "spell":
            lane = _lane(pos[0])
            other_back = [u for u in m.enemies if _lane(u["x"]) != lane and u["y"] >= 21
                          and u.get("size", 0) >= BIG_SIZE]
            threatened = [u for u in enemies_own_side if _lane(u["x"]) == lane]
            survivors = [u for u in m.allies if _lane(u["x"]) == lane and u["y"] >= 8]
            recent_defence = self._now - self._last_defence_end.get(lane, -1e9) <= 8
            # J-PUNISH: opposite lane while they build a push in the back
            if other_back and not threatened:
                out += self._say(t, "good", "J-PUNISH", "Good punish in the other lane.", 2, name)
            # J-COUNTER: win condition joins surviving defenders
            elif survivors and (recent_defence or len(survivors) >= 2) and pos[1] >= 9:
                out += self._say(t, "good", "J-COUNTER", "Nice counter-push.", 2, name, min_verbosity=2)

        # J-NAKED: support alone at the bridge
        if (c.kind == "troop" and c.has("support") and not c.has("tank", "mini_tank", "win_condition")
                and pos[1] >= 12.5):
            lane = _lane(pos[0])
            allies_lane = [u for u in m.allies if _lane(u["x"]) == lane and u["y"] >= 8]
            threats = [u for u in enemies_own_side if _lane(u["x"]) == lane]
            if not allies_lane and not threats:
                out += self._say(t, "bad", "J-NAKED", f"{name} alone at the bridge just feeds them elixir.", 1, name)

        # J-OPENER: first play of the game is an expensive bridge push
        if (len(self._moves) == 1 and m.t <= 20 and m.multiplier == 1 and (m.cost or 0) >= 5
                and pos[1] >= 12 and not enemies_own_side):
            out += self._say(t, "tip", "J-OPENER", "Risky opener. In single elixir, let them commit first.", 1,
                             name, min_verbosity=2)
        return out

    # -------------------------------------------------------------- spells
    def _check_spells(self, st: GameState) -> list[Comment]:
        out: list[Comment] = []
        now = st.timestamp
        for p in list(self._spells):
            if now < p.due:
                continue
            self._spells.remove(p)
            m = p.move
            # with the drop spot known (deploy bubble) only enemies around it count
            before = _spell_targets(m) if m.pos else list(m.enemies)
            gone = [u for u in before if not _near(st.enemies, (u["x"], u["y"]), 2.2)]
            if gone and m.pos is None:
                m.pos = (sum(u["x"] for u in gone) / len(gone), sum(u["y"] for u in gone) / len(gone))
                self._charge_defence(m)
            fell = [k for k, v in p.enemy_towers.items() if v and v > 0 and st.towers.get(k) == 0.0]
            chip = max((p.enemy_towers[k] - st.towers[k] for k in p.enemy_towers
                        if p.enemy_towers[k] is not None and st.towers.get(k) is not None), default=0.0)
            big = (m.cost or 0) >= 4
            hit_tower = chip >= 0.02 or _tower_in_reach(m, p.enemy_towers)
            if fell:
                out += self._say(m.t, "good", "J-FINISH", "Tower down, nice finish!", 3, m.card)
            elif len(gone) >= 3:
                out += self._say(m.t, "good", "J-SPELL", f"Great {m.card} value.", 2, m.card)
            elif len(gone) == 2 and hit_tower:
                out += self._say(m.t, "good", "J-SPELL", f"Good {m.card}, troops and tower.", 1, m.card,
                                 min_verbosity=2)
            elif (not hit_tower and m.card not in LEAVES_TROOP and
                  not _maybe_hit(m)):
                out += self._say(m.t, "bad", "J-SPELL", f"That {m.card} hit nothing.", 2 if big else 1, m.card)
            elif not gone and not hit_tower and not big and before and all(u.get("size", 0) < MEDIUM_SIZE for u in before):
                out += self._say(m.t, "tip", "J-SPELL", f"{m.card} didn't kill anything there.", 1, m.card,
                                 min_verbosity=2)
        return out

    # ------------------------------------------------------------- defence
    def _charge_defence(self, m: PlayerMove) -> None:
        if m.pos is None or m.cost is None:
            return
        d = self._defences.get(_lane(m.pos[0]))
        if d is not None and m.pos[1] <= 16:
            d.spent += m.cost
            d.plays += 1

    def _track_defence(self, st: GameState) -> list[Comment]:
        out: list[Comment] = []
        now = st.timestamp
        for lane in ("left", "right"):
            threats = [u for u in st.enemies if _lane(u["x"]) == lane and u["y"] <= OWN_SIDE_Y]
            tower = st.towers.get(f"own_{lane}")
            d = self._defences.get(lane)
            if threats:
                value = push_value(threats)
                if d is None:
                    self._defences[lane] = _Defence(lane, now, now, value, tower)
                else:
                    d.last_seen, d.peak_value = now, max(d.peak_value, value)
            elif d is not None and now - d.last_seen >= LANE_CLEAR_S:
                del self._defences[lane]
                self._last_defence_end[lane] = now
                out += self._judge_defence(d, st, tower)
        return out

    def _judge_defence(self, d: _Defence, st: GameState, tower_now: float | None) -> list[Comment]:
        t = st.battle_elapsed_s or 0.0
        if d.plays == 0:
            return []
        lost = (d.tower_start - tower_now) if (d.tower_start is not None and tower_now is not None) else 0.0
        survivors = [u for u in st.allies if _lane(u["x"]) == d.lane and u["y"] >= 6]
        margin = d.peak_value - d.spent
        if margin >= 2.5 and lost < 0.1:
            # the push value is a size-based estimate: name a number only while it's plausible
            text = f"Clean defence, about plus {int(margin)}." if margin <= 4.5 else "Clean, cheap defence."
            return self._say(t, "good", "J-TRADE", text, 2)
        if margin <= -4 and not survivors and lost < 0.15:
            return self._say(t, "bad", "J-OVERCOMMIT", "You overpaid on that defence.", 2)
        if lost >= 0.3:
            return self._say(t, "bad", "J-TRADE", "That push did big tower damage. Defend it earlier.", 2)
        return []

    # -------------------------------------------------------------- towers
    def _track_towers(self, st: GameState) -> list[Comment]:
        """A pro coach's lines when a princess tower falls: lock in after taking one (leads
        get thrown by overcommitting), stay calm after losing one."""
        out: list[Comment] = []
        t = st.battle_elapsed_s or 0.0
        for key, v in st.towers.items():
            if key.endswith("king") or v is None or key in self._down:
                continue
            if v > 0:
                self._towers[key] = v
                self._fallen.pop(key, None)
                continue
            if key not in self._towers:
                continue  # never seen standing: a misread or a tower that fell before we watched
            since = self._fallen.setdefault(key, st.timestamp)
            if st.timestamp - since < TOWER_FALL_SAY_S:
                continue
            del self._towers[key]
            self._down.add(key)
            if key.startswith("enemy"):
                out += self._say(t, "tip", "J-LOCKIN", "Tower's yours. Lock in on defence now, don't throw the lead.", 3)
            else:
                out += self._say(t, "tip", "J-RESET", "Lost a tower, it's fine. Reset, defend, then hit back.", 3)
        return out

    # ---------------------------------------------------------------- misc
    def _on_leak(self, t: float, st: GameState) -> list[Comment]:
        if not self._enemy_seen and t < 25:
            return []  # both sides waiting at the start is fine
        return self._say(t, "bad", "J-LEAK", "You're leaking elixir.", 2)

    def _summary(self, t: float, crowns: dict | None) -> list[Comment]:
        if not self._moves:
            return []  # nothing played: a misread screen, not a battle worth summing up
        good = [c for c in self.comments if c.tone == "good"]
        bad = [c for c in self.comments if c.tone in ("bad", "tip") and c.rule not in ("START", "J-LOCKIN", "J-RESET")]
        parts = ["Game over."]
        if crowns:
            parts.append("You won!" if crowns.get("you", 0) > crowns.get("opponent", 0)
                         else "Tough loss." if crowns.get("you", 0) < crowns.get("opponent", 0) else "A draw.")
        parts.append(f"{len(good)} good plays, {len(bad)} mistakes.")
        if bad:
            rule = Counter(c.rule for c in bad).most_common(1)[0][0]
            parts.append(f"Work on: {FOCUS.get(rule, rule)}.")
        c = Comment(round(t, 1), "tip", "SUMMARY", " ".join(parts), 3)
        self.comments.append(c)
        return [c]


def lines_for(deck: list[str] | None) -> list[str]:
    """Every line the judge can say during a battle with this deck (the summary aside), so a
    voice can prepare them before the game. Keep in step with the _say calls above."""
    fixed = ["Coach is watching. Good luck.", "Good punish in the other lane.", "Nice counter-push.",
             "Building came too late to pull.", "Risky opener. In single elixir, let them commit first.",
             "That push did big tower damage. Defend it earlier.", "Tower down, nice finish!",
             "You overpaid on that defence.", "You're leaking elixir.", "Clean, cheap defence.",
             "Good kite into tower range.", "Tower's yours. Lock in on defence now, don't throw the lead.",
             "Lost a tower, it's fine. Reset, defend, then hit back."]
    fixed += [f"Clean defence, about plus {n}." for n in range(1, 5)]
    per_card = ["Good {c}, troops and tower.", "Great {c} value.", "That {c} hit nothing.",
                "{c} didn't kill anything there.", "Nice pull with {c}.", "{c} alone at the bridge just feeds them elixir.",
                "{c} can't hit air.", "{c} into a swarm gets surrounded.", "{c} too close. Keep ranged troops behind the fight."]
    out = list(fixed)
    for name in deck or []:
        c = K.lookup(name)
        if c is None:
            continue
        spell = c.kind == "spell"
        for tpl in per_card[:4] if spell else per_card[4:]:
            out.append(tpl.format(c=c.name))
    return out


FOCUS = {
    "J-SWARM": "keeping tank killers away from swarms",
    "J-AIR": "handling air: air-targeting cards, or a kite into tower range",
    "J-RANGED": "placing ranged troops behind the fight",
    "J-PULL": "placing buildings before the push crosses",
    "J-NAKED": "only sending support behind a tank",
    "J-SPELL": "saving spells for real value",
    "J-TRADE": "defending pushes earlier",
    "J-OVERCOMMIT": "not overpaying on defence",
    "J-LEAK": "spending elixir before it caps",
    "J-OPENER": "patient single-elixir openings",
    "J-LOCKIN": "defending a lead",
    "J-RESET": "staying calm after losing a tower",
}

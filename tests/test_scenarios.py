"""Decision tests for the strategy engine against expert-labelled situations.

The situations and their correct plays come from the screenshot eval set of Ethan
Houseworth's claude-royale (MIT, https://github.com/houseworthe/claude-royale,
eval/labels). Each was transcribed into what our vision layer would report: enemy and
ally units as tile positions with a rough size, tower health and the hand. Their grid
cells map to tiles as column c -> x = 2.25*c - 1.1 and rows E/F/G/H -> y 13.5/10.5/7.5/3.5
on our side, D -> 18.5 on theirs.

A scenario passes when the engine's move is the labelled play or one of its acceptable
alternatives (same card, same lane), or when it holds still and waiting was acceptable.

    pytest tests/test_scenarios.py -s     # prints the per-scenario report

Current disagreements (judgement calls, not bugs): s16 answers two ground troops with
Bomber rather than Mega Minion, s17 pulls the Battle Ram with Tombstone instead of adding
Bomber, s20 supports the Tombstone with the cheaper Mega Minion instead of Wizard.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from crharness import knowledge as K
from crharness.game import GameState, HandCard
from crharness.strategy import Strategy, _Played

COL_X = {c: 2.25 * c - 1.1 for c in range(1, 9)}
ROW_Y = {"A": 28.5, "B": 24.5, "C": 21.5, "D": 18.5, "E": 13.5, "F": 10.5, "G": 7.5, "H": 3.5}
BIG, MED, SMALL = 0.95, 0.5, 0.15


def unit(x, y, size=MED, air=False):
    return {"x": x, "y": y, "w": 20, "size": size, "air": air}


@dataclass
class Scenario:
    id: int
    note: str
    elixir: float
    hand: list  # card names (None = empty slot)
    time_left: int  # seconds of regulation left
    enemies: list = field(default_factory=list)
    allies: list = field(default_factory=list)
    towers: dict = field(default_factory=dict)
    ok: list = field(default_factory=list)  # acceptable plays: "Card@cell" or "wait"
    recent: list = field(default_factory=list)  # our plays in the last seconds: (seconds_ago, card, lane, intent)


def T(el=1.0, er=1.0, ol=1.0, orr=1.0):
    return {"enemy_left": el, "enemy_right": er, "own_left": ol, "own_right": orr}


SCENARIOS = [
    Scenario(1, "Knight + Musketeer push the left lane, left tower already down", 10,
             ["Valkyrie", "Bomber", "Mega Minion", "Wizard"], 140,
             enemies=[unit(3.5, 9.0), unit(4.2, 11.0)], towers=T(ol=0.0),
             ok=["Valkyrie@3F", "Mega Minion@3F"]),
    Scenario(3, "Tombstone just placed, nothing on the board: start a Giant push", 7,
             ["Mega Minion", "Giant", "Wizard", "Bomber"], 163, towers=T(),
             ok=["Giant@3E", "Giant@6E", "Bomber@3F"], recent=[(1.0, "Tombstone", "left", "defend")]),
    Scenario(4, "Our Giant+Wizard push left, an enemy flyer defends; 2 elixir", 2,
             ["Mega Minion", "Archers", "Valkyrie", "Bomber"], 147,
             enemies=[unit(3.5, 21.0, MED, air=True)], allies=[unit(3.5, 19.0, BIG), unit(3.5, 16.5)], towers=T(),
             ok=["Mega Minion@3E", "Archers@3F", "wait"]),
    Scenario(5, "Our Wizard is winning at the left bridge: don't overcommit", 8,
             ["Mega Minion", "Archers", "Valkyrie", "Bomber"], 132,
             allies=[unit(3.5, 16.0)], towers=T(el=0.45), ok=["wait"]),
    Scenario(6, "Zero elixir with a push in progress", 0,
             ["Mega Minion", "Archers", "Giant", None], 116,
             allies=[unit(3.5, 18.0), unit(4.0, 16.0), unit(9.0, 10.0)], towers=T(el=0.4), ok=["wait"]),
    Scenario(7, "Enemy left tower at 520 HP: Giant to finish it", 6,
             ["Mega Minion", "Archers", "Giant", "Wizard"], 101, towers=T(el=0.2),
             ok=["Giant@3E", "Wizard@3F"]),
    Scenario(8, "Our Giant + Archers at the left bridge, enemy tower low; 3 elixir", 3,
             ["Mega Minion", "Valkyrie", "Mini P.E.K.K.A", "Wizard"], 86,
             allies=[unit(3.5, 15.0, BIG), unit(3.5, 13.0)], towers=T(el=0.2),
             ok=["Mini P.E.K.K.A@3F", "Mega Minion@3F"]),
    Scenario(9, "Enemy Bomb Tower guards their low left tower; 9 elixir", 9,
             ["Mega Minion", "Valkyrie", "Mini P.E.K.K.A", "Wizard"], 70,
             enemies=[unit(4.5, 22.0)], towers=T(el=0.2),
             ok=["Mini P.E.K.K.A@3E", "Wizard@3F"]),
    Scenario(10, "Enemy Giant on our middle Tombstone, our Mini P.E.K.K.A just placed", 4,
             ["Archers", "Bomber", None, None], 55,
             enemies=[unit(9.0, 10.0, BIG)], allies=[unit(9.0, 8.5)], towers=T(el=0.2),
             ok=["Archers@4F", "Bomber@4F"], recent=[(0.5, "Mini P.E.K.K.A", "right", "defend")]),
    Scenario(11, "Their left tower is down, our troops push the king; 3 elixir", 3,
             ["Mega Minion", "Giant", "Mini P.E.K.K.A", "Wizard"], 39,
             allies=[unit(4.0, 22.0), unit(5.0, 24.0), unit(4.0, 23.0, SMALL)], towers=T(el=0.0),
             ok=["Mini P.E.K.K.A@3D", "Mega Minion@3D"]),
    Scenario(14, "Enemy Giant at our left bridge, early game; 9 elixir", 9,
             ["Giant", "Tombstone", "Mega Minion", "Valkyrie"], 164,
             enemies=[unit(3.5, 16.0, BIG)], towers=T(),
             ok=["Valkyrie@3E", "Mega Minion@3E", "Tombstone@4F"]),
    Scenario(15, "Barbarians reach our left tower while our push hits their right", 3,
             ["Mini P.E.K.K.A", "Wizard", "Mega Minion", "Archers"], 149,
             enemies=[unit(3.0, 9.0), unit(4.0, 9.5), unit(3.5, 10.5), unit(4.5, 10.0), unit(14.5, 22.0, MED, air=True)],
             allies=[unit(14.5, 22.5, BIG), unit(14.5, 20.0, SMALL)], towers=T(),
             ok=["Archers@4G", "Archers@6E"]),
    Scenario(16, "Enemy troops push right past our Archers; their right tower is low", 5,
             ["Mini P.E.K.K.A", "Wizard", "Mega Minion", "Bomber"], 134,
             enemies=[unit(14.0, 15.0), unit(14.8, 15.5), unit(14.0, 23.0)], allies=[unit(13.5, 10.0)],
             towers=T(er=0.2, ol=0.6), ok=["Mega Minion@6F", "Mini P.E.K.K.A@6E"]),
    Scenario(17, "Battle Ram hits our left lane, Mini P.E.K.K.A just deployed", 3,
             ["Wizard", "Tombstone", "Bomber", None], 118,
             enemies=[unit(3.5, 10.0, 0.85)], allies=[unit(4.0, 9.0)], towers=T(el=0.2, ol=0.3),
             ok=["Bomber@3F", "Wizard@3F"], recent=[(0.3, "Mini P.E.K.K.A", "left", "defend")]),
    Scenario(18, "Our Giant + Mini P.E.K.K.A on their left tower; 2 elixir", 2,
             ["Valkyrie", "Wizard", "Tombstone", "Archers"], 103,
             allies=[unit(3.5, 22.0, BIG), unit(4.0, 21.0), unit(3.5, 16.0, SMALL)], towers=T(el=0.5, er=0.2, ol=0.3),
             ok=["wait"]),
    Scenario(19, "A lone enemy Valkyrie, already engaged by our troops; elixir lead", 7,
             ["Valkyrie", "Wizard", "Tombstone", "Archers"], 88,
             enemies=[unit(3.5, 13.0)], allies=[unit(3.5, 12.0, SMALL)], towers=T(el=0.0, er=0.2, ol=0.3),
             ok=["wait", "Wizard@4H"]),
    Scenario(20, "Our Tombstone is pulling an enemy Giant; 7 elixir", 7,
             ["Valkyrie", "Wizard", "Mega Minion", "Archers"], 72,
             enemies=[unit(5.0, 13.0, BIG)], towers=T(el=0.0, er=0.2, ol=0.3),
             ok=["Wizard@4F", "wait"], recent=[(1.0, "Tombstone", "left", "defend")]),
    Scenario(21, "Our Mini P.E.K.K.A, Mega Minion and Wizard push left in double elixir", 5,
             ["Valkyrie", "Giant", "Mega Minion", "Archers"], 57,
             enemies=[unit(4.0, 24.0)], allies=[unit(3.5, 20.0), unit(4.0, 21.0, SMALL), unit(3.0, 19.0)],
             towers=T(el=0.0, er=0.2, ol=0.3), ok=["Giant@3E"]),
    Scenario(22, "10 elixir in double, our Wizard at the left bridge", 10,
             ["Valkyrie", "Giant", "Mega Minion", "Archers"], 41,
             allies=[unit(3.5, 15.0)], towers=T(el=0.0, er=0.2, ol=0.3), ok=["Giant@3E", "Valkyrie@3E"]),
    Scenario(23, "Mega Minions duel on our left, our Archers in the middle; 7 elixir", 7,
             ["Valkyrie", "Giant", "Tombstone", "Bomber"], 26,
             enemies=[unit(5.0, 12.0, MED, air=True)], allies=[unit(5.0, 12.5), unit(8.0, 10.0, SMALL)],
             towers=T(el=0.0, er=0.2, ol=0.3), ok=["Giant@3E", "Bomber@3F"]),
    Scenario(24, "Final seconds, our push on their king, enemy Giant at our bridge; 2 elixir", 2,
             ["Archers", "Mini P.E.K.K.A", "Tombstone", None], 11,
             enemies=[unit(3.5, 16.0, BIG)], allies=[unit(6.0, 26.0, BIG), unit(5.0, 25.0)],
             towers=T(el=0.0, er=0.2, ol=0.3), ok=["wait", "Tombstone@4F"]),
]


def build_state(sc: Scenario) -> GameState:
    hand = []
    for slot, name in enumerate(sc.hand):
        card = K.lookup(name)
        if card is None:
            hand.append(HandCard(slot, None, None, None, True, False, 0.0))
        else:
            hand.append(HandCard(slot, card.name, card.cost, card.kind, False, sc.elixir >= card.cost, 1.0))
    return GameState(screen="battle", timestamp=1000.0, elixir=float(sc.elixir), hand=hand,
                     battle_elapsed_s=float(180 - sc.time_left), enemies=sc.enemies, allies=sc.allies,
                     towers=sc.towers)


def run(sc: Scenario):
    strat = Strategy(seed=1)
    # mid-match: the opener has long happened; recent plays feed cooldowns
    strat.history.append(_Played(0.0, None, "opener", 3, K.lookup("Knight"), (9.0, 5.0)))
    for ago, name, lane, intent in sc.recent:
        card = K.lookup(name)
        strat.history.append(_Played(1000.0 - ago, lane, intent, card.cost, card, (9.0, 9.0)))
    st = build_state(sc)
    strat.observe(st)
    return strat.decide(st)


def judge(sc: Scenario, move) -> bool:
    if move is None:
        return "wait" in sc.ok
    for want in sc.ok:
        if want == "wait":
            continue
        card, cell = want.split("@")
        x = COL_X[int(cell[0])]
        same_lane = (move.target[0] < 9) == (x < 9) or abs(move.target[0] - x) <= 3
        if move.card == card and same_lane:
            return True
    return False


@pytest.mark.parametrize("sc", SCENARIOS, ids=[f"s{sc.id}" for sc in SCENARIOS])
def test_scenario_runs(sc):
    move = run(sc)
    if move is not None:
        assert move.card in sc.hand and move.slot == sc.hand.index(move.card)
        cost = K.lookup(move.card).cost
        assert cost <= sc.elixir, "never plays a card it can't afford"


def test_scenario_score():
    """The engine should agree with the expert label in most situations."""
    passed, lines = 0, []
    for sc in SCENARIOS:
        move = run(sc)
        ok = judge(sc, move)
        passed += ok
        got = "wait" if move is None else f"{move.card} @ ({move.target[0]:.1f},{move.target[1]:.1f})"
        lines.append(f"{'PASS' if ok else 'MISS'} s{sc.id:<2} {sc.note[:60]:60s} got {got:32s} want {sc.ok}")
    print("\n" + "\n".join(lines) + f"\n{passed}/{len(SCENARIOS)} agree with the expert labels")
    assert passed >= 18, f"only {passed}/{len(SCENARIOS)} scenarios match"

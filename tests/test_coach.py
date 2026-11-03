"""Coach tests: move detection (watcher) and move verdicts (judge) on synthetic states.

States are what the vision layer would report frame by frame; timestamps are explicit so
the tests don't depend on wall-clock time. Deploy bubbles (vision.deploy_markers) are
faked per frame through Rig.feed(markers=...); one test runs the real detector on a
captured frame.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from crharness import knowledge as K
from crharness import vision as V
from crharness.cards import CardLibrary
from crharness.device import Device, DeviceError
from crharness.game import GameState, HandCard
from crharness.judge import Judge, push_value
from crharness.layout import Layout
from crharness import watcher as W
from crharness.watcher import DeckLearner, Watcher

BIG, MED, SMALL = 0.95, 0.5, 0.15
FIXTURES = Path(__file__).parent / "fixtures"


class FakeCR:
    def __init__(self, tmp_path):
        self.library = CardLibrary(tmp_path / "cards.json")
        self.layout = Layout()
        self._last_frame = np.zeros((1600, 900, 3), np.uint8)  # pixels are faked via Rig markers
        self.played = []

    def note_played(self, slot, name):
        self.played.append((slot, name))


def unit(x, y, size=MED, air=False):
    return {"x": x, "y": y, "w": 20, "size": size, "air": air}


def towers(el=1.0, er=1.0, ol=1.0, orr=1.0):
    return {"enemy_left": el, "enemy_right": er, "own_left": ol, "own_right": orr}


def state(ts, elixir, hand, enemies=(), allies=(), tw=None, screen="battle"):
    """hand: 4 card names, None for an empty slot."""
    cards = [HandCard(i, name, None, None, name is None, None, 1.0) for i, name in enumerate(hand)]
    return GameState(screen=screen, timestamp=ts, elixir=elixir, hand=cards, battle_elapsed_s=ts - 1000,
                     enemies=[dict(u) for u in enemies], allies=[dict(u) for u in allies],
                     towers=tw or towers())


class Rig:
    """Feeds states through a Watcher and a Judge, collecting events and spoken lines."""

    def __init__(self, tmp_path, monkeypatch, deck=None, verbosity=3):
        self.cr = FakeCR(tmp_path)
        self.watcher = Watcher(self.cr, deck)
        self.judge = Judge(verbosity)
        self.events, self.lines = [], []
        self.markers = []  # deploy bubbles "on screen" in the frame being fed (tile coords)
        monkeypatch.setattr(V, "deploy_markers", lambda img, lay: list(self.markers))
        monkeypatch.setattr(W, "BATTLE_CONFIRM_FRAMES", 1)  # synthetic battles start on their first frame

    def feed(self, st, markers=()):
        self.markers = list(markers)
        ev = self.watcher.step(st)
        self.events += ev
        self.lines += [c.text for c in self.judge.handle(ev, st)]
        return ev


HAND = ["Mini P.E.K.K.A", "Knight", "Fireball", "Musketeer"]


def test_detects_play_cost_and_landing_spot(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.cr.library.add("Mini P.E.K.K.A", 4, np.zeros((32, 24), np.float32), "troop")
    hand = [None] + HAND[1:]
    r.feed(state(1030.0, 7.0, HAND), markers=[(14.0, 12.0)])  # an older bubble elsewhere
    r.feed(state(1030.1, 7.0, hand), markers=[(14.0, 12.2)])  # slot empties before elixir drops
    r.feed(state(1030.3, 3.0, hand), markers=[(14.0, 12.4)])
    assert not [e for e in r.events if e.kind == "move"]  # cost still settling
    r.feed(state(1030.5, 3.1, hand), markers=[(4.0, 8.0)])  # the bubble pops in low...
    r.feed(state(1030.7, 3.2, hand), markers=[(4.0, 9.0)])
    assert not [e for e in r.events if e.kind == "placed"]
    r.feed(state(1031.1, 3.3, hand), markers=[(4.0, 10.0)])  # ...and is read ~1 s after the drop
    moves = [e.move for e in r.events if e.kind == "move"]
    assert len(moves) == 1 and moves[0].card == "Mini P.E.K.K.A" and moves[0].cost == 4
    assert r.cr.played == [(0, "Mini P.E.K.K.A")]
    placed = [e.move for e in r.events if e.kind == "placed"]
    assert placed and placed[0].pos == pytest.approx((4.0, 10.0))


def test_landing_spot_falls_back_to_new_ally_bars(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    hand = [None] + HAND[1:]
    r.feed(state(1030.0, 7.0, HAND, allies=[unit(14.0, 5.0)]))
    r.feed(state(1030.1, 3.0, hand, allies=[unit(14.0, 5.5)]))
    r.feed(state(1030.6, 3.2, hand, allies=[unit(14.0, 6.0)]))
    r.feed(state(1031.0, 3.3, hand, allies=[unit(14.0, 6.4), unit(4.0, 10.0)]))
    assert not [e for e in r.events if e.kind == "placed"]  # still hoping for a bubble
    r.feed(state(1031.8, 3.5, hand, allies=[unit(14.0, 7.0), unit(4.0, 10.6)]))
    placed = [e.move for e in r.events if e.kind == "placed"]
    assert placed and placed[0].pos == pytest.approx((4.0, 10.6))


def test_unknown_card_cost_comes_from_elixir_drop(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    hand = [None, "Knight", "Fireball", "Musketeer"]
    r.feed(state(1030.0, 8.0, ["x"] + hand[1:]))
    r.watcher._names[0] = None  # an unrecognised card
    r.feed(state(1030.1, 3.1, hand))
    r.feed(state(1030.7, 3.3, hand))
    m = [e.move for e in r.events if e.kind == "move"][0]
    assert m.card is None and m.cost == 5


def test_deploy_bubble_marks_the_drop_tile():
    # Training Camp frame (half resolution) 0.9 s after a Knight was dropped on tile (5.5, 9.5)
    img = np.asarray(Image.open(FIXTURES / "deploy_bubble_half.png").convert("RGB"))
    marks = V.deploy_markers(img, Layout(img.shape[1], img.shape[0]))
    assert len(marks) == 1
    assert marks[0] == pytest.approx((5.5, 9.5), abs=1.0)


def test_tower_tinted_under_attack_is_not_a_deploy_bubble():
    # your princess tower glows magenta while a Giant hits it; there was no play
    img = np.asarray(Image.open(FIXTURES / "no_bubble_tower_hit_half.png").convert("RGB"))
    assert V.deploy_markers(img, Layout(img.shape[1], img.shape[0])) == []


def test_deck_learner_names_card_by_unique_cost(tmp_path):
    cr = FakeCR(tmp_path)
    learner = DeckLearner(cr, ["Hog Rider", "Musketeer", "Fireball", "The Log", "Skeletons", "Cannon",
                               "Ice Spirit", "Ice Golem"])
    thumb = np.ones((32, 24), np.float32)
    assert learner.learn(1, thumb) is None  # Skeletons and Ice Spirit both cost 1
    assert learner.learn(3, thumb) == "Cannon"
    assert "Cannon" in cr.library.cards and cr.library.cost("Cannon") == 3


def play(r, t0, card, elixir, pos=None, enemies=(), allies=(), cost=None, tw=None):
    """Play `card` from slot 0 at t0, its deploy bubble showing at pos (None: not seen)."""
    hand = [card, "Knight", "Archers", "Zap"]
    r.cr.library.add(card, cost, np.zeros((32, 24), np.float32))
    cost = cost or K.lookup(card).cost
    rest = [None] + hand[1:]

    def bubble(rise):  # the bubble rises toward pos, where it's read ~1 s after the drop
        return [(pos[0], pos[1] - rise)] if pos else []

    r.feed(state(t0, elixir, hand, enemies, allies, tw))
    r.feed(state(t0 + 0.1, elixir - cost, rest, enemies, allies, tw))
    r.feed(state(t0 + 0.5, elixir - cost, rest, enemies, allies, tw), markers=bubble(1.5))
    r.feed(state(t0 + 0.8, elixir - cost, rest, enemies, allies, tw), markers=bubble(0.7))
    r.feed(state(t0 + 1.1, elixir - cost, rest, enemies, allies, tw), markers=bubble(0.0))


def test_tank_killer_into_swarm(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    swarm = [unit(4 + dx, 11 + dy, SMALL) for dx, dy in [(0, 0), (0.6, 0.4), (-0.5, 0.5), (0.3, -0.5)]]
    play(r, 1040.0, "Mini P.E.K.K.A", 8.0, pos=(4.2, 10.5), enemies=swarm)
    assert "Mini P.E.K.K.A into a swarm gets surrounded." in r.lines


def test_ground_troop_against_air(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1040.0, "Knight", 6.0, pos=(14.0, 9.0), enemies=[unit(14.2, 10.5, MED, air=True)])
    assert "Knight can't hit air." in r.lines  # dropped under the air units


def test_ground_troop_kiting_air_is_fine(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1040.0, "Knight", 6.0, pos=(10.5, 9.0), enemies=[unit(14.2, 11.0, MED, air=True)])
    assert "Knight can't hit air." not in r.lines and "Good kite into tower range." in r.lines


def test_ranged_troop_on_top_of_enemy(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1040.0, "Musketeer", 6.0, pos=(4.0, 9.0), enemies=[unit(4.3, 9.4, MED)])
    assert any("too close" in s for s in r.lines)


def test_support_alone_at_bridge(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1040.0, "Musketeer", 9.0, pos=(14.5, 13.5))
    assert any("alone at the bridge" in s for s in r.lines)


def test_punish_other_lane(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    golem_back = [unit(4.0, 27.0, BIG)]
    play(r, 1040.0, "Hog Rider", 6.0, pos=(14.5, 13.5), enemies=golem_back)
    assert "Good punish in the other lane." in r.lines


def test_pull_with_building(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    giant = [unit(14.5, 18.0, BIG)]
    play(r, 1040.0, "Cannon", 7.0, pos=(11.5, 11.0), enemies=giant)
    assert "Nice pull with Cannon." in r.lines


def test_spell_value_from_units_removed(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    group = [unit(4.0, 20.0), unit(4.8, 20.5), unit(3.4, 21.0)]
    play(r, 1050.0, "Fireball", 7.0, pos=(4.1, 20.4), enemies=group)
    r.feed(state(1052.0, 4.0, [None, "Knight", "Archers", "Zap"]))  # all three gone
    assert "Great Fireball value." in r.lines


def test_spell_on_nothing(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1050.0, "Fireball", 7.0, pos=(4.0, 20.0), enemies=[unit(9.0, 28.0, BIG)])
    r.feed(state(1052.0, 4.0, [None, "Knight", "Archers", "Zap"], enemies=[unit(9.0, 27.5, BIG)]))
    assert "That Fireball hit nothing." in r.lines


def test_spell_that_damages_a_tank_is_not_called_wasted(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    hound = [unit(4.0, 14.0, BIG, air=True)]
    play(r, 1050.0, "Lightning", 9.0, pos=(4.0, 14.0), enemies=hound)
    r.feed(state(1052.0, 3.5, [None, "Knight", "Archers", "Zap"], enemies=hound))
    assert not any("Lightning" in s for s in r.lines)


def test_finishing_a_tower(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1150.0, "Fireball", 8.0, pos=(14.5, 25.5), tw=towers(er=0.05))
    r.feed(state(1152.0, 5.0, [None, "Knight", "Archers", "Zap"], tw=towers(er=0.0)))
    assert "Tower down, nice finish!" in r.lines


def test_cheap_defence_is_praised(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    giant = [unit(14.5, 13.0, BIG)]
    r.feed(state(1060.0, 6.0, ["Knight", "Archers", "Zap", "Fireball"], enemies=giant))
    play(r, 1060.5, "Knight", 6.0, pos=(13.5, 11.0), enemies=giant)
    hand = [None, "Knight", "Archers", "Zap"]
    r.feed(state(1065.0, 5.0, hand))  # giant dead
    r.feed(state(1067.5, 6.0, hand))
    assert any(s.startswith("Clean defence") for s in r.lines)


def test_leak_ignored_in_opening_standoff(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    for i in range(30):
        r.feed(state(1000.0 + i * 0.25, 10.0, HAND))
    assert not any("leaking" in s for s in r.lines)
    r2 = Rig(tmp_path, monkeypatch)
    r2.feed(state(1002.0, 8.0, HAND, enemies=[unit(4, 26)]))  # after the scenery window
    for i in range(12):
        r2.feed(state(1003.0 + i * 0.25, 10.0, HAND))
    assert "You're leaking elixir." in r2.lines


def test_summary_at_battle_end(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    play(r, 1040.0, "Musketeer", 9.0, pos=(14.5, 13.5))
    end = GameState(screen="battle_end", timestamp=1200.0, crowns={"you": 1, "opponent": 2})
    r.feed(end)
    assert r.lines[-1].startswith("Game over. Tough loss.")
    assert "Work on: only sending support behind a tank." in r.lines[-1]


def test_push_value_caps_swarms():
    skarmy = [unit(4, 10, SMALL) for _ in range(15)]
    assert push_value(skarmy) == pytest.approx(4.0)
    assert push_value([unit(4, 10, BIG), unit(5, 11, MED)]) == pytest.approx(8.5)


def test_read_only_device_refuses_input():
    dev = Device(serial="x", adb="adb", read_only=True)
    for call in (lambda: dev.tap(1, 1), lambda: dev.swipe(1, 1, 2, 2), lambda: dev.key("KEYCODE_BACK"),
                 dev.launch_game, dev.stop_game):
        with pytest.raises(DeviceError):
            call()


def test_library_picks_up_labels_from_another_process(tmp_path):
    from crharness.cards import CardLibrary

    path = tmp_path / "cards.json"
    coach, agent = CardLibrary(path), CardLibrary(path)
    thumb = np.random.default_rng(0).random((32, 24)).astype(np.float32)
    thumb /= np.linalg.norm(thumb)
    agent.add("Knight", 3, thumb, "troop")
    assert coach.refresh() == ["Knight"] and coach.refresh() == []
    coach.add("Cannon", 3, np.roll(thumb, 3), "building")  # the coach's own write keeps Knight
    assert sorted(CardLibrary(path).cards) == ["Cannon", "Knight"]


def test_rolling_spells_hit_the_strip_ahead_of_the_drop():
    from types import SimpleNamespace

    from crharness.judge import _spell_targets

    ahead, behind, beside = {"x": 8.5, "y": 10.5}, {"x": 8.5, "y": 4.0}, {"x": 12.0, "y": 8.0}
    m = SimpleNamespace(card="Barbarian Barrel", pos=(8.4, 7.0), enemies=[ahead, behind, beside])
    assert _spell_targets(m) == [ahead]  # 3.5 tiles up the roll path: outside a Fireball-style circle
    m.card = "Fireball"
    assert _spell_targets(m) == [behind]  # a circle: the unit 3 tiles behind, not the one up the path


def test_move_log_keeps_the_board():
    from crharness.watcher import PlayerMove

    fields = PlayerMove.__dataclass_fields__
    m = PlayerMove(**{k: None for k in fields if k not in ("enemies", "allies", "towers")})
    m.enemies = [{"x": 3.04, "y": 12.96, "size": 0.5, "air": True}]
    m.towers = {"own_left": 0.912345}
    d = m.to_dict()
    assert d["enemies"] == [[3.0, 13.0, 0.5, True]] and d["towers"] == {"own_left": 0.912}


def test_battle_needs_a_few_real_frames_to_start(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    monkeypatch.setattr(W, "BATTLE_CONFIRM_FRAMES", 3)
    r.feed(state(1000.0, None, [None] * 4))  # an end screen misread as a battle
    r.feed(state(1000.2, 5.0, HAND))
    r.feed(state(1000.3, 5.0, HAND))
    assert not [e for e in r.events if e.kind == "battle_start"]
    r.feed(state(1000.4, 5.0, HAND))
    assert [e for e in r.events if e.kind == "battle_start"]
    r.feed(state(1001.0, 5.0, HAND, screen="home"))
    assert not [line for line in r.lines if line.startswith("Game over")]  # no plays: no summary


def test_scenery_and_off_arena_marks_are_not_units(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    deco, hud = unit(0.7, 25.0), unit(14.0, -2.1)
    r.feed(state(1000.5, 5.0, HAND, enemies=[deco, hud]))  # 0.5 s in: nothing deployed yet
    st = state(1040.0, 5.0, HAND, enemies=[deco, hud, unit(4.0, 20.0)])
    r.feed(st)
    assert [(u["x"], u["y"]) for u in st.enemies] == [(4.0, 20.0)]


def test_spell_on_a_tower_is_not_a_miss(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.cr.library.add("Lightning", 6, np.zeros((32, 24), np.float32), "spell")
    hand = ["Lightning", "Knight", "Fireball", "Musketeer"]
    r.feed(state(1150.0, 9.0, hand))
    gone = [None] + hand[1:]
    r.feed(state(1150.1, 9.0, gone))
    r.feed(state(1150.3, 3.0, gone))
    for ts, y in ((1150.6, 22.6), (1150.9, 23.2), (1151.2, 23.6)):  # bubble near their left tower
        r.feed(state(ts, 3.2, gone), markers=[(3.4, y)])
    for ts in (1152.0, 1153.0, 1154.0):  # the tower bar barely moves; no troops were seen there
        r.feed(state(ts, 3.5, gone))
    assert not [line for line in r.lines if "hit nothing" in line]


def test_learner_relearns_a_card_by_ruling_out_the_hand(tmp_path):
    cr = FakeCR(tmp_path)
    deck = DeckLearner(cr, ["Knight", "Cannon", "Bats", "Skeletons"])
    for n in ("Knight", "Cannon", "Bats", "Skeletons"):
        cr.library.add(n, None, np.zeros((32, 24), np.float32))
    thumb = np.ones((32, 24), np.float32)
    assert deck.learn(3, thumb, in_hand=["Bats"]) is None  # Knight or Cannon: can't tell
    assert deck.learn(3, thumb, in_hand=["Knight", "Bats"]) == "Cannon"
    assert len(cr.library.cards["Cannon"].samples) == 2


def test_voice_lines_for_a_deck():
    from crharness.judge import lines_for

    lines = lines_for(["Knight", "Lightning", "Cannon"])
    assert "Knight can't hit air." in lines and "Great Lightning value." in lines
    assert "Nice pull with Cannon." in lines and "Great Knight value." not in lines
    assert "Clean defence, about plus 2." in lines


def test_cancelled_drag_is_not_a_play(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    dragging = [None] + HAND[1:]
    r.feed(state(1050.0, 6.0, HAND))
    for i in range(1, 8):  # card held over the arena for 1.4 s, elixir still refilling
        r.feed(state(1050.0 + i * 0.2, 6.0 + i * 0.07, dragging))
    r.feed(state(1051.6, 6.6, HAND))  # let go off the arena: the same card is back
    r.feed(state(1052.5, 6.9, HAND))
    assert not [e for e in r.events if e.kind == "move"] and not r.cr.played


def test_held_drag_counts_from_the_drop(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.cr.library.add("Mini P.E.K.K.A", 4, np.zeros((32, 24), np.float32), "troop")
    dragging = [None] + HAND[1:]
    r.feed(state(1060.0, 5.0, HAND))
    for i in range(1, 11):  # held for 2 s while elixir climbs to ~5.7
        r.feed(state(1060.0 + i * 0.2, 5.0 + i * 0.07, dragging))
    r.feed(state(1062.2, 1.7, ["Skeletons"] + HAND[1:]))  # dropped: elixir spent, next card in
    r.feed(state(1062.8, 1.9, ["Skeletons"] + HAND[1:]))
    moves = [e.move for e in r.events if e.kind == "move"]
    assert len(moves) == 1 and moves[0].card == "Mini P.E.K.K.A"
    assert moves[0].t == pytest.approx(62.2) and moves[0].elixir_before == pytest.approx(5.7)


def test_replay_frame_geometry():
    """A TV Royale replay frame (Ian77 top, Retired YN bottom, 2:32 left)."""
    from crharness import replay as R

    img = np.array(Image.open(FIXTURES / "replay_half.png").convert("RGB"))
    assert R.read_elixir(img, "top") == pytest.approx(6.0, abs=0.3)
    assert R.read_elixir(img, "bottom") == pytest.approx(3.0, abs=0.3)
    s = img.shape[1] / R.REF_W
    # princess towers sit on their tiles; the top player's frame is turned round
    assert R.to_tile(113 * s, 555 * s, s) == pytest.approx((3.5, 6.5), abs=0.2)
    assert R.own_frame(R.to_tile(113 * s, 250 * s, s), "top") == pytest.approx((14.5, 6.5), abs=0.3)
    assert len(R.slot_crops(img, "top")) == 4


def test_spell_near_enemies_is_not_called_a_miss_when_the_spot_may_be_off(tmp_path, monkeypatch):
    # the 2026-11-03 match: Lightning read at the river, its targets ~4.7 tiles away
    r = Rig(tmp_path, monkeypatch)
    play(r, 1050.0, "Lightning", 8.0, pos=(3.0, 16.0), enemies=[unit(1.7, 20.5, MED)])
    r.feed(state(1052.0, 2.0, [None, "Knight", "Archers", "Zap"], enemies=[]))
    assert not [line for line in r.lines if "hit nothing" in line]


def test_tower_falls_get_a_lock_in_or_a_calm_reset(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.feed(state(1000.0, 5.0, ["Knight", "Archers", "Zap", "Fireball"]))
    r.feed(state(1010.0, 5.0, ["Knight", "Archers", "Zap", "Fireball"], tw=towers(er=0.0)))
    assert not [line for line in r.lines if "Lock in" in line]  # wait for the fall's own line first
    r.feed(state(1014.0, 5.0, ["Knight", "Archers", "Zap", "Fireball"], tw=towers(er=0.0)))
    assert "Tower's yours. Lock in on defence now, don't throw the lead." in r.lines
    r.feed(state(1020.0, 5.0, ["Knight", "Archers", "Zap", "Fireball"], tw=towers(er=0.0, ol=0.0)))
    r.feed(state(1024.0, 5.0, ["Knight", "Archers", "Zap", "Fireball"], tw=towers(er=0.0, ol=0.0)))
    assert "Lost a tower, it's fine. Reset, defend, then hit back." in r.lines
    assert sum("Lock in" in line for line in r.lines) == 1


def test_a_tower_never_seen_standing_is_not_announced(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    for ts in (1000.0, 1005.0, 1010.0):
        r.feed(state(ts, 5.0, ["Knight", "Archers", "Zap", "Fireball"], tw=towers(el=0.0)))
    assert not [line for line in r.lines if "Lock in" in line]


def test_a_fallen_tower_is_announced_once_even_if_its_rubble_misreads(tmp_path, monkeypatch):
    # the 2026-11-03 match: the right tower fell at 47 s, read 0.005 at 77 s, 0 again after
    r = Rig(tmp_path, monkeypatch)
    hand = ["Knight", "Archers", "Zap", "Fireball"]
    for ts, er in ((1000.0, 1.0), (1010.0, 0.0), (1014.0, 0.0), (1030.0, 0.005), (1031.0, 0.0), (1035.0, 0.0)):
        r.feed(state(ts, 5.0, hand, tw=towers(er=er)))
    assert sum("Lock in" in line for line in r.lines) == 1

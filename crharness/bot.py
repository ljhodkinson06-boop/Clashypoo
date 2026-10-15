"""A small rule-based bot: a baseline, and a template for writing your own agent loop.

Strategy: bank elixir, then commit a push down one lane. Troops go to the back of
the lane (they walk to the bridge while elixir refills), buildings go mid-field to
pull attackers, spells hit the enemy princess tower on the lane being pushed.
Unlabelled cards are treated as troops with an assumed cost of 4.
"""

from __future__ import annotations

import argparse
import random
import time

from .game import ClashRoyale, GameState, HandCard

LANES = {"left": 3.5, "right": 14.5}


def choose(st: GameState, lane: str) -> tuple[HandCard, tuple[float, float]] | None:
    elixir = st.elixir or 0
    ready = [h for h in st.hand if not h.empty and (h.playable or (h.cost is None and elixir >= 4))]
    if not ready or elixir < 6.5:
        return None
    card = max(ready, key=lambda h: (h.cost or 4, random.random()))  # heaviest card, ties at random
    lx = LANES[lane]
    if card.kind == "spell":
        return card, (lx, 25.5)
    if card.kind == "building":
        return card, (9.0, 9.5)
    return card, (lx, 11.5 if (card.cost or 4) >= 5 else 13.5)


def play_one_match(cr: ClashRoyale, ladder: bool = False) -> dict:
    st = cr.start_ladder_match() if ladder else cr.start_training_match()
    if st.screen != "battle":
        return {"error": f"could not start a match (screen={st.screen})"}
    lane = random.choice(list(LANES))
    plays = 0
    while True:
        st = cr.state()
        if st.screen == "battle_end":
            break
        if st.screen != "battle":
            time.sleep(0.5)
            if cr.state().screen in ("home",):
                break
            continue
        pick = choose(st, lane)
        if pick:
            card, target = pick
            res = cr.play_card(card.slot, target)
            if res["ok"]:
                plays += 1
                print(f"[{st.battle_elapsed_s:6.1f}s] {card.card or f'slot{card.slot}'} -> {target}")
                if plays % 3 == 0:
                    lane = "left" if lane == "right" else "right"
        time.sleep(0.25)
    end = cr.finish_battle()
    return {"plays": plays, "crowns": end.crowns}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m crharness bot")
    ap.add_argument("--matches", type=int, default=1)
    ap.add_argument("--ladder", action="store_true", help="play real Trophy Road matches (trophies at stake)")
    args = ap.parse_args(argv)
    cr = ClashRoyale()
    for i in range(args.matches):
        print(f"match {i + 1}: {play_one_match(cr, ladder=args.ladder)}")
    return 0

"""Autonomous player built on the strategy engine (strategy.py).

    python -m crharness bot --matches 3            # Training Camp
    python -m crharness bot --lane left --aggression 0.7

Every match is appended to runs/matches.jsonl (result, crowns, tower health, plays)
so parameter changes can be compared over many games.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .game import ClashRoyale
from .strategy import Params, Strategy

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
POLL_S = 0.12  # time between decisions; a state read takes ~40 ms on the nemu backend


def play_battle(cr: ClashRoyale, strategy: Strategy, duration_s: float | None = None,
                log=print) -> dict:
    """Run the strategy until the battle ends (or for duration_s seconds).

    Returns {"plays": [...], "last_state": {...}, "ended": bool}.
    """
    start = time.time()
    plays: list[dict] = []
    last = None
    while duration_s is None or time.time() - start < duration_s:
        st = cr.state()
        if st.screen != "battle":
            if st.screen in ("battle_end", "home"):
                return {"plays": plays, "last_state": (last or st).to_dict(), "ended": True}
            time.sleep(0.3)  # loading or a transient overlay
            continue
        last = st
        strategy.observe(st)
        move = strategy.decide(st)
        if move is None:
            time.sleep(POLL_S)
            continue
        res = cr.play_card(move.slot, move.target)
        strategy.record(move, res["ok"])
        entry = {"t": st.battle_elapsed_s, "elixir": st.elixir, **move.to_dict(), "ok": res["ok"]}
        if not res["ok"]:
            entry["error"] = res.get("reason")
        plays.append(entry)
        log(f"[{st.battle_elapsed_s:6.1f}s] {st.elixir:4.1f}e {move.intent:8s} {move.card:16s} -> "
            f"({move.target[0]:.1f},{move.target[1]:.1f})  {move.reason}{'' if res['ok'] else '  FAILED: ' + str(res.get('reason'))}")
        time.sleep(0.15)
    return {"plays": plays, "last_state": last.to_dict() if last else None, "ended": False}


def play_one_match(cr: ClashRoyale, ladder: bool = False, params: Params | None = None,
                   lane: str | None = None, log=print) -> dict:
    st = cr.start_ladder_match() if ladder else cr.start_training_match()
    if st.screen != "battle":
        return {"error": f"could not start a match (screen={st.screen})"}
    strategy = Strategy(params, lane=lane)
    out = play_battle(cr, strategy, log=log)
    end = cr.finish_battle()
    crowns = end.crowns or {}
    you, opp = crowns.get("you", 0), crowns.get("opponent", 0)
    last = out["last_state"] or {}
    summary = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "ladder" if ladder else "training",
        "result": "win" if you > opp else "loss" if opp > you else "draw",
        "crowns": crowns,
        "duration_s": last.get("battle_elapsed_s"),
        "towers_last_seen": last.get("towers"),
        "plays": len(out["plays"]),
        "failed_plays": sum(1 for p in out["plays"] if not p["ok"]),
        "intents": _count(p["intent"] for p in out["plays"]),
        "params": vars(strategy.p),
    }
    RUNS_DIR.mkdir(exist_ok=True)
    with open(RUNS_DIR / "matches.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({**summary, "log": out["plays"]}) + "\n")
    return summary


def _count(items) -> dict:
    out: dict = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m crharness bot")
    ap.add_argument("--matches", type=int, default=1)
    ap.add_argument("--ladder", action="store_true", help="play real Trophy Road matches (trophies at stake)")
    ap.add_argument("--lane", choices=["left", "right"], help="always push this lane")
    ap.add_argument("--aggression", type=float, help="0 = defensive .. 1 = all-in (default 0.5)")
    args = ap.parse_args(argv)
    params = Params()
    if args.aggression is not None:
        params.aggression = args.aggression
    cr = ClashRoyale()
    wins = 0
    for i in range(args.matches):
        summary = play_one_match(cr, ladder=args.ladder, params=params, lane=args.lane)
        wins += summary.get("result") == "win"
        print(f"match {i + 1}: {summary.get('result')} {summary.get('crowns')}  ({wins}/{i + 1} won)")
    return 0

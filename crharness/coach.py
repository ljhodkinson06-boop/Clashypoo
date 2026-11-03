"""Live voice coach: watches you play and says what was good or bad about each move.

    python -m crharness coach --deck "Hog Rider,Musketeer,Cannon,Fireball,The Log,Ice Spirit,Skeletons,Ice Golem"
    python -m crharness coach --voice print --verbosity 3      # console only, every comment
    python -m crharness coach --voice-name ava                 # another neural voice

Fair play: the coach connects read-only. It captures the emulator's screen and speaks
through your speakers; it never taps, never reads game memory or network traffic, and
only comments on moves you already made, the way a friend watching over your shoulder
would. See COACHING.md for what it knows and how reliable each rule is.

Every battle is logged to runs/coach/<time>.jsonl (moves and comments) for review.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from pathlib import Path

from .device import Device
from .game import ClashRoyale, GameState
from .judge import Comment, Judge, lines_for
from .voice import Voice
from .watcher import Event, Watcher

LOG_DIR = Path(__file__).resolve().parent.parent / "runs" / "coach"


def connect_read_only() -> ClashRoyale:
    return ClashRoyale(Device.connect(read_only=True))


class Coach:
    """Watcher + judge + voice, run on a background thread (or in the foreground via run)."""

    def __init__(self, cr: ClashRoyale, voice: Voice, deck: list[str] | None = None, verbosity: int = 2,
                 log=print, hz: float = 8.0):
        self.cr = cr
        self.voice = voice
        self.watcher = Watcher(cr, deck)
        self.judge = Judge(verbosity)
        self.log = log
        self.hz = hz
        self.history: list[dict] = []  # moves and comments of the current/last battle, for review
        self.last_state: GameState | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._log_file: Path | None = None
        self._lock = threading.Lock()

    # ----------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, name="coach", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run(self) -> None:
        period = 1.0 / self.hz
        next_refresh = 0.0
        while not self._stop.is_set():
            t0 = time.time()
            if t0 >= next_refresh:  # labels added by another process (an agent's label_card)
                next_refresh = t0 + 1.0
                for name in self.cr.library.refresh():
                    self.log(f"[coach] learned {name} from a label")
            try:
                img = self.cr.frame()
                st = self.cr.state(img)
                self.step(st, img)
            except Exception as e:  # keep coaching through a bad frame or a lost connection
                self.log(f"[coach] frame error: {e}")
                time.sleep(1.0)
                continue
            idle = st.screen != "battle"
            time.sleep(0.5 if idle else max(0.0, period - (time.time() - t0)))

    # ---------------------------------------------------------------- step
    def step(self, st: GameState, img=None) -> list[Comment]:
        self.last_state = st
        events = self.watcher.step(st, img)
        comments = self.judge.handle(events, st)
        with self._lock:
            for ev in events:
                self._record_event(ev)
            for c in comments:
                self._record({"type": "comment", **c.to_dict()})
                mark = {"good": "+", "bad": "-", "tip": "~"}.get(c.tone, " ")
                self.log(f"[{c.t:6.1f}s] {mark} {c.text}  ({c.rule})")
                self.voice.say(c.text, c.priority, urgent=c.rule == "SUMMARY")
        return comments

    def _record_event(self, ev: Event) -> None:
        if ev.kind == "battle_start":
            self.history = []
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            self._log_file = LOG_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.jsonl"
            self._record({"type": "battle_start", "t": ev.t})
        elif ev.kind == "move":
            m = ev.move
            self.log(f"[{m.t:6.1f}s]   played {m.name()} ({m.cost if m.cost is not None else '?'} elixir, "
                     f"{m.elixir_before} -> {m.elixir_after})")
        elif ev.kind == "placed":
            self._record({"type": "move", **ev.move.to_dict()})
        elif ev.kind == "battle_end":
            self._record({"type": "battle_end", "t": ev.t, **ev.data})

    def _record(self, entry: dict) -> None:
        self.history.append(entry)
        if self._log_file:
            with self._log_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def report(self, since_s: float | None = None) -> dict:
        """Moves and comments of the current (or last) battle, optionally only the last since_s seconds."""
        with self._lock:
            items = list(self.history)
        if since_s is not None and self.last_state and self.last_state.battle_elapsed_s is not None:
            cutoff = self.last_state.battle_elapsed_s - since_s
            items = [i for i in items if i.get("t", 0) >= cutoff]
        st = self.last_state
        return {"running": self.running, "screen": st.screen if st else None,
                "battle_s": st.battle_elapsed_s if st else None, "elixir": st.elixir if st else None,
                "towers": st.towers if st else None, "events": items}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="crharness coach", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--deck", help="your 8 cards, comma separated (lets the coach learn their art by itself)")
    ap.add_argument("--voice", default="neural", choices=["neural", "sapi", "print", "none"],
                    help="neural: natural online voices (cached); sapi: Windows' offline voices")
    ap.add_argument("--voice-name", help="neural: andrew, ava, emma, brian, ryan, sonia... or a full "
                                         "edge-tts name; sapi: part of a Windows voice name, e.g. Zira")
    ap.add_argument("--rate", type=int, default=2, help="speech rate -10..10 (default 2)")
    ap.add_argument("--verbosity", type=int, default=2, choices=[1, 2, 3],
                    help="1 mistakes and big moments, 2 default, 3 everything")
    ap.add_argument("--hz", type=float, default=8.0, help="screen reads per second")
    args = ap.parse_args(argv)

    deck = [c.strip() for c in args.deck.split(",")] if args.deck else None
    cr = connect_read_only()
    voice = Voice(args.voice, rate=args.rate, voice=args.voice_name)
    coach = Coach(cr, voice, deck, args.verbosity, hz=args.hz)
    if deck:
        left = coach.watcher.learner.unlearned()
        print(f"Deck: {', '.join(deck)}" + (f"  (will learn: {', '.join(left)})" if left else ""))
    print(f"Coach running read-only on {cr.device.serial} ({cr.device.backend}). Ctrl+C to stop.")
    voice.warm(["Coach ready."] + lines_for(deck))
    voice.say("Coach ready.", 1)
    try:
        coach.run()
    except KeyboardInterrupt:
        pass
    finally:
        voice.close(wait=2)
    return 0

"""Turn a recorded in-game replay (see record.py) into a play-by-play for both players.

    python -m crharness.replay runs/replays/replay1 [--art runs/card_art] [--out plays.json]

A replay (TV Royale or a battle log) shows both hands, both elixir bars and a smaller
arena: the viewing player at the bottom (blue), the other at the top (red). Per frame this
reads each hand by matching the slot art against reference card images (Deck Shop's, see
research/README.md), and each elixir bar. A card leaving a hand is a play; its tile comes
from level badges of that player's colour that appear near the play within ~1.5 s
(troops and buildings; spells usually have none). Tiles are given in each player's own
frame (y 0 = their back wall), so both players' placements compare with the coach's.

Geometry is measured on 450x800 recordings (half of MuMu's 900x1600) and scales with the
frame size.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

from . import knowledge as K
from .record import load_frame

REF_W, REF_H = 450, 800
SLOT_X = (60, 118, 180, 240)
SLOT_W, SLOT_H = 55, 68
HAND_Y = {"top": 36, "bottom": 694}
BAR = {"top": (43, 435, 16, 27), "bottom": (43, 435, 772, 784)}  # x0, x1, y0, y1
# arena: tile (x, y) in the bottom player's frame -> pixel
TILE_X0, TILE_W = 43.0, 20.0
TILE_Y_AT_6_5, TILE_H = 555.0, 16.05
ARENA_BOX = (40, 140, 410, 665)  # x0, y0, x1, y1
ART_BOX = (6, 6, 91, 100)  # inner art of a 97x120 reference card
SLOT_ART = (4, 4, 51, 54)  # inner art of a hand slot (cost drop below)
MATCH_MIN = 0.45  # accept a match among a known deck's cards
DECK_STRONG = 0.6  # a match this good, seen in several frames, puts the card in the deck
DECK_MATCH_MIN, DECK_MARGIN = 0.28, 0.06  # accept a weaker match that clearly beats the deck's others
GREY_SATURATION = 45  # mean HSV saturation below this: a greyed-out (unaffordable) card
PAD_X, PAD_Y = 4, 10  # search margin around a slot: the selected card is drawn larger and shifted
PLAY_STABLE = 2  # frames a hand change must hold before it counts


@dataclass
class Play:
    t: float
    player: str  # top | bottom
    card: str
    cost: int | None
    elixir_before: float | None
    elixir_after: float | None
    tile: tuple[float, float] | None = None  # in the player's own frame
    opp_elixir: float | None = None
    notes: list[str] = field(default_factory=list)


def to_tile(px: float, py: float, s: float) -> tuple[float, float]:
    """Pixel (in a frame of scale s vs 450x800) -> tile in the bottom player's frame."""
    x, y = px / s, py / s
    return (x - TILE_X0) / TILE_W, 6.5 + (TILE_Y_AT_6_5 - y) / TILE_H


def own_frame(tile: tuple[float, float], player: str) -> tuple[float, float]:
    x, y = tile
    return (round(18 - x, 1), round(32 - y, 1)) if player == "top" else (round(x, 1), round(y, 1))


class ArtMatcher:
    """Names hand cards by template matching against reference card art."""

    def __init__(self, art_dir: Path):
        idx = json.loads((art_dir / "index.json").read_text())
        self.refs: dict[str, np.ndarray] = {}
        w, h = SLOT_ART[2] - SLOT_ART[0], SLOT_ART[3] - SLOT_ART[1]
        for name, fn in idx.items():
            from PIL import Image

            im = np.array(Image.open(art_dir / fn).convert("RGB"))
            x0, y0, x1, y1 = ART_BOX
            self.refs[name] = cv2.resize(im[y0:y1, x0:x1], (w, h), interpolation=cv2.INTER_AREA)
        self.grey_refs = {n: _grey(r) for n, r in self.refs.items()}
        self.cache: dict[bytes, tuple[str | None, float]] = {}

    def name(self, slot: np.ndarray, candidates: list[str] | None = None) -> tuple[str | None, float]:
        small = cv2.resize(slot, (24, 30), interpolation=cv2.INTER_AREA)
        key = (small // 24).tobytes() + str(candidates).encode()
        if key in self.cache:
            return self.cache[key]
        # a card you can't afford yet is drawn grey: compare it in grey
        greyed = float(cv2.cvtColor(slot, cv2.COLOR_RGB2HSV)[..., 1].mean()) < GREY_SATURATION
        refs = self.grey_refs if greyed else self.refs
        if greyed:
            slot = _grey(slot)
        per_card: dict[str, float] = {}  # best score per base card (evo/hero forms folded)
        best, score = None, -1.0
        for name, ref in refs.items():
            if candidates and name not in candidates:
                continue
            for scale in (1.0, 1.12, 1.24):  # a selected card is drawn larger
                r = ref if scale == 1.0 else cv2.resize(ref, None, fx=scale, fy=scale)
                if r.shape[0] > slot.shape[0] or r.shape[1] > slot.shape[1]:
                    continue
                s = float(cv2.matchTemplate(slot, r, cv2.TM_CCOEFF_NORMED).max())
                b = base_card(name)
                if s > per_card.get(b, -1.0):
                    per_card[b] = s
                if s > score:
                    best, score = name, s
        ranked = sorted(per_card.values(), reverse=True) + [-1.0, -1.0]
        # within a known deck a weaker match will do when it clearly beats the other cards
        ok = score >= MATCH_MIN or (candidates and score >= DECK_MATCH_MIN and score - ranked[1] >= DECK_MARGIN)
        out = (best if ok else None, score)
        self.cache[key] = out
        return out


def _grey(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)


def base_card(name: str | None) -> str | None:
    if name is None:
        return None
    for p in ("Evo ", "Hero "):
        if name.startswith(p):
            return name[len(p):]
    return name


def slot_crops(img: np.ndarray, player: str) -> list[np.ndarray]:
    s = img.shape[1] / REF_W
    y0 = HAND_Y[player]
    out = []
    for x0 in SLOT_X:
        crop = img[max(0, int((y0 - PAD_Y) * s)):int((y0 + SLOT_H + PAD_Y) * s),
                   int((x0 - PAD_X) * s):int((x0 + SLOT_W + PAD_X) * s)]
        out.append(cv2.resize(crop, (SLOT_W + 2 * PAD_X, SLOT_H + 2 * PAD_Y), interpolation=cv2.INTER_AREA))
    return out


def read_hand(img: np.ndarray, player: str, matcher: ArtMatcher, deck: list[str] | None = None) -> list[str | None]:
    """Card names in the four slots (base names when a deck is given)."""
    names = [matcher.name(c, deck)[0] for c in slot_crops(img, player)]
    return [base_card(n) for n in names] if deck else names


def find_decks(frames: list[tuple[float, np.ndarray]], matcher: ArtMatcher, every: int = 6) -> dict[str, list[str]]:
    """Each player's 8 cards: the cards matched confidently in several sampled frames,
    topped up with the most frequent weaker best guesses."""
    from collections import Counter

    out = {}
    for p in ("top", "bottom"):
        strong, weak = Counter(), Counter()
        for _, img in frames[::every]:
            for crop in slot_crops(img, p):
                name, score = matcher.name(crop)
                if name is None:
                    continue
                (strong if score >= DECK_STRONG else weak)[base_card(name)] += 1
        deck = [n for n, k in strong.most_common() if k >= 2][:8]
        deck += [n for n, _ in weak.most_common() if n not in deck][:8 - len(deck)]
        out[p] = deck
    return out


def variants(deck: list[str], matcher: ArtMatcher) -> list[str]:
    return [n for n in matcher.refs if base_card(n) in deck]


def read_elixir(img: np.ndarray, player: str) -> float | None:
    """Elixir from how far the pink bar is filled (10 segments)."""
    s = img.shape[1] / REF_W
    x0, x1, y0, y1 = BAR[player]
    band = img[int(y0 * s):int(y1 * s), int(x0 * s):int(x1 * s)].astype(int)
    pink = (band[..., 0] > 170) & (band[..., 2] > 170) & (band[..., 1] < 140)
    cols = pink.mean(axis=0) > 0.4
    if not cols.any():
        return 0.0
    return round(10 * (np.nonzero(cols)[0].max() + 1) / cols.size, 1)


def badges(img: np.ndarray, player: str) -> list[tuple[float, float]]:
    """Unit level badges of one player's colour in the arena (pixel centres)."""
    s = img.shape[1] / REF_W
    x0, y0, x1, y1 = (int(v * s) for v in ARENA_BOX)
    a = img[y0:y1, x0:x1].astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    if player == "top":  # red
        m = (r > 180) & (g < 80) & (b < 100)
    else:  # blue
        m = (b > 200) & (r < 90) & (g > 120) & (g < 210)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, _, stats, cent = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        w, h, area = stats[i, 2], stats[i, 3], stats[i, 4]
        if 12 * s * s <= area <= 400 * s * s and h <= 14 * s:
            out.append((float(cent[i][0] + x0), float(cent[i][1] + y0)))
    return out


def analyse(frames: list[tuple[float, np.ndarray]], matcher: ArtMatcher, decks: dict | None = None) -> dict:
    """Plays of both players. A play is one hand slot changing card (held for PLAY_STABLE
    frames) with the elixir bar dropping by about its cost; changes the elixir doesn't pay
    for are misreads and are dropped (counted in "rejected")."""
    decks = decks or find_decks(frames, matcher)
    names = {p: variants(d, matcher) for p, d in decks.items()}
    players = ("top", "bottom")
    elixir = {p: [] for p in players}  # (t, value)
    marks = []  # (t, {player: badges})
    events = []  # (t, player, [cards that left their slot this frame])
    stable = {p: [None] * 4 for p in players}
    pending = {p: [(None, 0, 0.0)] * 4 for p in players}
    s = frames[0][1].shape[1] / REF_W if frames else 1.0
    for t, img in frames:
        marks.append((t, {p: badges(img, p) for p in players}))
        for p in players:
            elixir[p].append((t, read_elixir(img, p)))
            left, first = [], t
            for i, name in enumerate(read_hand(img, p, matcher, names[p])):
                if name is None or name == stable[p][i]:
                    pending[p][i] = (None, 0, t)
                    continue
                cand, n, since = pending[p][i]
                n, since = (n + 1, since) if cand == name else (1, t)
                pending[p][i] = (name, n, since)
                if n >= PLAY_STABLE:
                    if stable[p][i] is not None:
                        left.append(stable[p][i])
                        first = min(first, since)
                    stable[p][i], pending[p][i] = name, (None, 0, t)
            if left:
                events.append((first, p, left))

    def elx(p, a, b, fn):
        vals = [v for ts, v in elixir[p] if a <= ts <= b and v is not None]
        return fn(vals) if vals else None

    fixed = {p: _fixed_marks([m[p] for _, m in marks], s) for p in players}
    plays, rejected = [], []
    for t, p, left in events:
        costs = [K.lookup(c).cost if K.lookup(c) else 0 for c in left]
        # only the drop across the change counts, so one drop can't pay for two plays
        before, after = elx(p, t - 0.6, t - 0.01, max), elx(p, t, t + 0.8, min)
        drop = (before - after) if before is not None and after is not None else 0.0
        if len(left) > 1:
            # several slots changed at once: keep the cards the elixir drop pays for (the
            # rest are misreads), or none
            from itertools import combinations

            subsets = [c for k in range(1, len(left) + 1) for c in combinations(range(len(left)), k)]
            best = min(subsets, key=lambda c: abs(sum(costs[i] for i in c) - drop))
            spent = sum(costs[i] for i in best)
            if abs(spent - drop) > max(1.2, 0.3 * spent):
                best = ()
            kept = [(left[i], costs[i]) for i in best]
        else:
            kept = [(left[0], costs[0])] if drop >= 0.5 * costs[0] - 0.2 else []
        if not kept:
            rejected.append({"t": round(t, 2), "player": p, "cards": left, "before": before, "after": after})
            continue
        other = "bottom" if p == "top" else "top"
        for card, cost in kept:
            pl = Play(round(t, 2), p, card, cost or None, before, after, opp_elixir=elx(other, t - 0.3, t, max))
            info = K.lookup(card)
            if info is not None and info.kind == "spell":
                plays.append(pl)  # spells leave no badge; their spot isn't read
                continue
            # landing tile: badges of the player's colour that appear within 2 s, away
            # from the towers' own badges (which come and go with their health bars)
            # (compared frame to frame, so units walking around don't look new)
            for (_, before_m), (ts, m) in zip(marks, marks[1:]):
                if t <= ts <= t + 2.0:
                    new = [c for c in m[p] if all(math.dist(c, b) > 12 * s for b in before_m[p])
                           and all(math.dist(c, f) > 10 * s for f in fixed[p])]
                    if new:
                        cx, cy = sum(c[0] for c in new) / len(new), sum(c[1] for c in new) / len(new)
                        pl.tile = own_frame(to_tile(cx, cy, s), p)
                        break
            plays.append(pl)
    return {"decks": decks, "plays": [asdict(p) for p in plays], "rejected": rejected}


def _fixed_marks(frames_marks: list[list[tuple[float, float]]], s: float, share: float = 0.05) -> list[tuple[float, float]]:
    """Badge spots seen in many frames: the towers' level badges, not troops."""
    from collections import Counter

    cell = 6 * s
    counts = Counter((round(x / cell), round(y / cell)) for ms in frames_marks for x, y in set(ms))
    n = max(1, len(frames_marks))
    return [(cx * cell, cy * cell) for (cx, cy), k in counts.items() if k / n >= share]


def load(dir_: Path, start: float = 0.0, end: float = 1e9) -> list[tuple[float, np.ndarray]]:
    out = []
    for f in sorted(dir_.glob("*.jpg")):
        t = float(f.stem)
        if start <= t <= end:
            out.append((t, load_frame(f)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crharness.replay")
    ap.add_argument("dir")
    ap.add_argument("--art", default="runs/card_art")
    ap.add_argument("--out")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=1e9)
    ap.add_argument("--top-deck", help="the top player's 8 cards, comma separated (else inferred)")
    ap.add_argument("--bottom-deck")
    args = ap.parse_args(argv)
    decks = None
    if args.top_deck and args.bottom_deck:
        decks = {"top": [c.strip() for c in args.top_deck.split(",")],
                 "bottom": [c.strip() for c in args.bottom_deck.split(",")]}
    res = analyse(load(Path(args.dir), args.start, args.end), ArtMatcher(Path(args.art)), decks)
    out = Path(args.out or Path(args.dir) / "plays.json")
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res["decks"]), "rejected misreads:", len(res["rejected"]))
    for p in res["plays"]:
        print(f"{p['t']:7.2f} {p['player']:6} {p['card']:22} cost={p['cost']} elx {p['elixir_before']}->{p['elixir_after']} "
              f"tile={p['tile']} opp={p['opp_elixir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

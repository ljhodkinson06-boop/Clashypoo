"""Learned card recognition.

The harness does not ship card art. Instead an agent (or you) labels each card
in its deck once with `label_card(slot, name)`; a greyscale thumbnail is
stored and later matched by normalised cross-correlation.

Cards greyed out for lack of elixir (with the refill wipe across them) score lower,
so a weaker match is still accepted when it clearly beats every other known card,
and the game layer adds those greyed looks as extra samples once a slot's card is
confirmed (`add_sample`), so recognition improves as you play.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "cards.json"
MATCH_THRESHOLD = 0.80  # accept outright
WEAK_THRESHOLD = 0.50  # accept if it also beats the runner-up card by MATCH_MARGIN
MATCH_MARGIN = 0.15
MAX_SAMPLES_PER_CARD = 16
DUPLICATE_SCORE = 0.97  # a new sample this close to an existing one adds nothing
SAMPLE_MIN, SAMPLE_MARGIN = 0.40, 0.08  # a learned look must resemble its card this much / this clearly


@dataclass
class CardInfo:
    name: str
    cost: int | None
    kind: str | None = None  # troop | spell | building
    samples: list[np.ndarray] = field(default_factory=list)


class CardLibrary:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.cards: dict[str, CardInfo] = {}
        self._lock = threading.Lock()
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        raw = json.loads(self.path.read_text())
        for name, entry in raw.items():
            samples = [np.asarray(s, dtype=np.float32).reshape(32, 24) for s in entry.get("samples", [])]
            self.cards[name] = CardInfo(name=name, cost=entry.get("cost"), kind=entry.get("kind"), samples=samples)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        out = {
            c.name: {"cost": c.cost, "kind": c.kind, "samples": [np.round(s, 5).ravel().tolist() for s in c.samples]}
            for c in self.cards.values()
        }
        self.path.write_text(json.dumps(out))

    def add(self, name: str, cost: int | None, thumb: np.ndarray, kind: str | None = None) -> None:
        with self._lock:
            info = self.cards.get(name) or CardInfo(name=name, cost=cost, kind=kind)
            if cost is not None:
                info.cost = cost
            if kind is not None:
                info.kind = kind
            info.samples.append(thumb.astype(np.float32))
            info.samples = info.samples[-MAX_SAMPLES_PER_CARD:]
            self.cards[name] = info
            self.save()

    def add_sample(self, name: str, thumb: np.ndarray) -> bool:
        """Add another look of a known card (e.g. greyed out). Keeps the first, labelled sample.

        The look must already resemble this card more than any other known card
        (by SAMPLE_MARGIN), so slide-in frames, empty-slot placeholders or another card
        can't be learned by mistake.
        """
        with self._lock:
            info = self.cards.get(name)
            if info is None:
                return False
            scores = self.scores(thumb)
            others = max((v for k, v in scores.items() if k != name), default=-1.0)
            if scores[name] < SAMPLE_MIN or scores[name] < others + SAMPLE_MARGIN:
                return False
            if any(float((s * thumb).sum()) >= DUPLICATE_SCORE for s in info.samples):
                return False
            info.samples.append(thumb.astype(np.float32))
            if len(info.samples) > MAX_SAMPLES_PER_CARD:
                del info.samples[1]
            self.save()
            return True

    def forget(self, name: str) -> bool:
        with self._lock:
            removed = self.cards.pop(name, None) is not None
            if removed:
                self.save()
            return removed

    def scores(self, thumb: np.ndarray) -> dict[str, float]:
        """Best correlation per known card."""
        return {info.name: max((float((s * thumb).sum()) for s in info.samples), default=-1.0)
                for info in self.cards.values()}

    def match(self, thumb: np.ndarray) -> tuple[str | None, float]:
        """Best (name, score) for a thumbnail, or (None, score) when it is not a clear match."""
        ranked = sorted(self.scores(thumb).items(), key=lambda kv: -kv[1])
        if not ranked:
            return None, -1.0
        best_name, best = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else -1.0
        if best >= MATCH_THRESHOLD or (best >= WEAK_THRESHOLD and best - runner_up >= MATCH_MARGIN):
            return best_name, best
        return None, best

    def cost(self, name: str | None) -> int | None:
        if name is None or name not in self.cards:
            return None
        return self.cards[name].cost

    def kind(self, name: str | None) -> str | None:
        if name is None or name not in self.cards:
            return None
        return self.cards[name].kind

    def render(self, path: Path | str) -> None:
        """Save an image of every stored sample, one row per card, to audit the labels."""
        from PIL import Image, ImageDraw

        names = sorted(self.cards)
        cols = max((len(self.cards[n].samples) for n in names), default=1)
        sheet = Image.new("RGB", (140 + 50 * cols, 70 * max(1, len(names))), (255, 255, 255))
        draw = ImageDraw.Draw(sheet)
        for row, name in enumerate(names):
            draw.text((4, row * 70 + 28), name, fill=(0, 0, 0))
            for col, s in enumerate(self.cards[name].samples):
                t = (s - s.min()) / max(float(s.max() - s.min()), 1e-9) * 255
                sheet.paste(Image.fromarray(t.astype(np.uint8)).resize((48, 64)), (140 + 50 * col, row * 70))
        sheet.save(path)

    def summary(self) -> list[dict]:
        return [{"name": c.name, "cost": c.cost, "kind": c.kind, "samples": len(c.samples)}
                for c in sorted(self.cards.values(), key=lambda c: c.name)]

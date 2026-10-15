"""Learned card recognition.

The harness does not ship card art. Instead an agent (or you) labels each card
in its deck once with `label_card(slot, name, cost)`; a greyscale thumbnail is
stored and later matched by normalised cross-correlation, which also matches
cards that are greyed out for lack of elixir.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "cards.json"
MATCH_THRESHOLD = 0.80
MAX_SAMPLES_PER_CARD = 6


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

    def forget(self, name: str) -> bool:
        with self._lock:
            removed = self.cards.pop(name, None) is not None
            if removed:
                self.save()
            return removed

    def match(self, thumb: np.ndarray) -> tuple[str | None, float]:
        """Best (name, score) for a thumbnail; name is None below MATCH_THRESHOLD."""
        best_name, best = None, -1.0
        for info in self.cards.values():
            for s in info.samples:
                score = float((s * thumb).sum())
                if score > best:
                    best_name, best = info.name, score
        if best < MATCH_THRESHOLD:
            return None, best
        return best_name, best

    def cost(self, name: str | None) -> int | None:
        if name is None or name not in self.cards:
            return None
        return self.cards[name].cost

    def kind(self, name: str | None) -> str | None:
        if name is None or name not in self.cards:
            return None
        return self.cards[name].kind

    def summary(self) -> list[dict]:
        return [{"name": c.name, "cost": c.cost, "kind": c.kind, "samples": len(c.samples)}
                for c in sorted(self.cards.values(), key=lambda c: c.name)]

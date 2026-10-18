"""Per-game profiles: how to reach the game, what the agent should know, and what it learned.

A profile is a folder under profiles/ (or $GH_PROFILES):

  profiles/stardew/profile.json
  profiles/stardew/templates/*.png     images saved with save_template, found with find_image

profile.json:
  {
    "name": "Stardew Valley",
    "target": {"type": "window", "exe": "Stardew Valley.exe"},
    "notes": "Free text for the agent: controls, goals, quirks it discovered.",
    "keys": {"inventory": "e", "use_tool": "c"},       named actions -> key spec
    "points": {"new_game": [0.31, 0.78]},              named spots, as fractions of the frame
    "max_side": 1280                                   longest side of screenshots sent to the agent
  }
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


def profiles_root() -> Path:
    return Path(os.environ.get("GH_PROFILES", "profiles")).resolve()


def slug(text: str) -> str:
    s = re.sub(r"\.exe$", "", text.strip(), flags=re.I)
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s or "game"


@dataclass
class Profile:
    name: str
    target: dict = field(default_factory=dict)
    notes: str = ""
    keys: dict[str, str] = field(default_factory=dict)
    points: dict[str, list[float]] = field(default_factory=dict)
    max_side: int | None = None
    folder: Path | None = None

    @property
    def templates_dir(self) -> Path:
        return (self.folder or profiles_root() / slug(self.name)) / "templates"

    @classmethod
    def load(cls, ref: str | os.PathLike) -> "Profile":
        """Load by folder name under profiles/, by folder path, or by profile.json path."""
        p = Path(ref)
        candidates = [p, p / "profile.json", profiles_root() / str(ref) / "profile.json"]
        path = next((c for c in candidates if c.is_file()), None)
        if path is None:
            known = ", ".join(list_profiles()) or "none yet"
            raise FileNotFoundError(f"no profile {str(ref)!r} (known: {known})")
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            name=data.get("name") or path.parent.name,
            target=data.get("target", {}),
            notes=data.get("notes", ""),
            keys=dict(data.get("keys", {})),
            points={k: [float(v[0]), float(v[1])] for k, v in data.get("points", {}).items()},
            max_side=data.get("max_side"),
            folder=path.parent,
        )

    @classmethod
    def scratch(cls, name: str, target: dict) -> "Profile":
        """An unsaved profile for a target with none; save() creates profiles/<slug>/."""
        return cls(name=name, target=target)

    def to_dict(self) -> dict:
        d = {"name": self.name, "target": self.target, "notes": self.notes, "keys": self.keys, "points": self.points}
        if self.max_side:
            d["max_side"] = self.max_side
        return d

    def save(self) -> Path:
        self.folder = self.folder or profiles_root() / slug(self.name)
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "profile.json"
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path


def list_profiles() -> list[str]:
    root = profiles_root()
    if not root.is_dir():
        return []
    return sorted(p.parent.name for p in root.glob("*/profile.json"))

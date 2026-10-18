"""Agent harness for any game: a Windows window or an Android app, seen and driven by agents."""

from .backends import Backend, HarnessError, list_targets, open_target
from .harness import GameHarness, connect
from .profile import Profile

__all__ = ["Backend", "GameHarness", "HarnessError", "Profile", "connect", "list_targets", "open_target"]

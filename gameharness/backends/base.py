"""The interface every target (a desktop window, an Android device, ...) implements.

All coordinates here are in the backend's own pixel frame: the full-resolution frame that
`screenshot()` returns. Scaling to and from the smaller frame an agent looks at happens in
`GameHarness`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class HarnessError(RuntimeError):
    pass


class Unsupported(HarnessError):
    pass


class Backend(ABC):
    kind: str = "?"

    @abstractmethod
    def size(self) -> tuple[int, int]:
        """(width, height) of the frame screenshot() returns."""

    @abstractmethod
    def screenshot(self) -> np.ndarray:
        """Current frame as RGB uint8, shape (H, W, 3)."""

    @abstractmethod
    def click(self, x: float, y: float, button: str = "left", count: int = 1, hold_ms: int = 0) -> None:
        """Click/tap at (x, y). hold_ms > 0 is a long press."""

    @abstractmethod
    def drag(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300, button: str = "left") -> None:
        """Press at (x1, y1), move to (x2, y2) over duration_ms, release."""

    @abstractmethod
    def press(self, keys: list[str], hold_ms: int = 60) -> None:
        """Press a chord (modifiers first), hold it, release in reverse order."""

    @abstractmethod
    def type_text(self, text: str) -> None:
        """Type literal text."""

    def scroll(self, x: float, y: float, amount: int) -> None:
        """Scroll at (x, y): positive is up/away, in wheel notches."""
        raise Unsupported(f"{self.kind} cannot scroll")

    def key_down(self, keys: list[str]) -> None:
        raise Unsupported(f"{self.kind} cannot hold keys")

    def key_up(self, keys: list[str]) -> None:
        raise Unsupported(f"{self.kind} cannot hold keys")

    def mouse_move(self, dx: int, dy: int) -> None:
        """Relative mouse motion (camera look in 3D games)."""
        raise Unsupported(f"{self.kind} has no relative mouse")

    def mouse_to(self, x: float, y: float) -> None:
        """Move the pointer to (x, y) without clicking (hover)."""
        raise Unsupported(f"{self.kind} has no pointer")

    def release_all(self) -> None:
        """Release anything key_down left held. Called on errors and shutdown."""

    def describe(self) -> dict:
        w, h = self.size()
        return {"kind": self.kind, "width": w, "height": h}

    def close(self) -> None:
        self.release_all()

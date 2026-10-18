"""Targets the harness can drive, and how to open one from a target description."""

from __future__ import annotations

import sys

from .base import Backend, HarnessError, Unsupported

__all__ = ["Backend", "HarnessError", "Unsupported", "open_target", "list_targets"]


def open_target(target: dict) -> Backend:
    """Open a backend from a dict such as:

      {"type": "window", "title": "Stardew Valley"}          (or "exe": "game.exe", "hwnd": 1234)
      {"type": "android", "serial": "127.0.0.1:5555", "package": "com.example.game"}
      {"type": "mumu", "instance": 0, "package": "com.example.game"}
    """
    t = dict(target)
    kind = t.pop("type", None) or ("window" if {"title", "exe", "hwnd"} & t.keys() else "android")
    if kind == "window":
        if sys.platform != "win32":
            raise HarnessError("window targets need Windows")
        from .window import WindowBackend

        return WindowBackend(title=t.get("title"), exe=t.get("exe"), hwnd=t.get("hwnd"),
                             capture=t.get("capture"), focus=t.get("focus", True))
    if kind in ("android", "mumu"):
        from .android import AndroidBackend

        return AndroidBackend(serial=t.get("serial"), instance=int(t.get("instance", 0)),
                              backend=t.get("transport"), package=t.get("package"))
    raise HarnessError(f"unknown target type {kind!r} (window, android, mumu)")


def list_targets() -> dict:
    out: dict = {"windows": [], "android": []}
    if sys.platform == "win32":
        from .window import list_windows

        out["windows"] = list_windows()
    try:
        from .android import list_devices

        out["android"] = list_devices()
    except ImportError:
        pass
    return out

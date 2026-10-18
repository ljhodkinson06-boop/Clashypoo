"""Any Android device or emulator reachable over ADB, via crharness's Device.

MuMuPlayer instances get its fast nemu capture/touch path (~20 ms frames); every other
emulator or phone uses plain ADB (`screencap` ~0.5 s, `input` for touches and keys).
"""

from __future__ import annotations

import re
import subprocess
import time

from crharness.device import Device, DeviceError, find_adb

from .. import keys as K
from .base import Backend, HarnessError


def list_devices() -> list[dict]:
    """`adb devices` as [{serial, state}]."""
    try:
        out = subprocess.run([find_adb(), "devices"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, DeviceError, subprocess.TimeoutExpired):
        return []
    rows = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            rows.append({"serial": parts[0], "state": parts[1]})
    return rows


def _shell_quote(text: str) -> str:
    """Escape for `input text`, which runs through the device shell and treats %s as space."""
    out = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch.isalnum() or ch in "._-,@:/=":
            out.append(ch)
        else:
            out.append("\\" + ch)
    return "".join(out)


class AndroidBackend(Backend):
    kind = "android"

    def __init__(self, serial: str | None = None, instance: int = 0, backend: str | None = None,
                 package: str | None = None):
        try:
            self.dev = Device.connect(serial=serial, instance=instance, backend=backend)
        except DeviceError as e:
            raise HarnessError(str(e)) from e
        self.package = package
        if package:
            self.launch(package)

    def _call(self, fn, *args):
        try:
            return fn(*args)
        except DeviceError as e:
            raise HarnessError(str(e)) from e

    def size(self):
        return self.dev.width, self.dev.height

    def screenshot(self):
        frame = self._call(self.dev.screenshot)
        h, w = frame.shape[:2]
        self.dev.width, self.dev.height = w, h  # follows rotation
        return frame

    def click(self, x, y, button="left", count=1, hold_ms=0):
        if button != "left":
            raise HarnessError("Android has only one kind of tap; use button='left'")
        for i in range(max(1, count)):
            if hold_ms > 0:
                self._call(self.dev.swipe, x, y, x, y, hold_ms)
            else:
                self._call(self.dev.tap, x, y)
            if i + 1 < count:
                time.sleep(0.06)

    def drag(self, x1, y1, x2, y2, duration_ms=300, button="left"):
        self._call(self.dev.swipe, x1, y1, x2, y2, duration_ms)

    def scroll(self, x, y, amount):
        """A swipe of a quarter screen per notch; positive scrolls up (content moves down)."""
        dist = self.dev.height / 4 * amount
        y2 = min(max(y + dist, 0), self.dev.height - 1)
        self._call(self.dev.swipe, x, y, x, y2, 300)

    def press(self, keys, hold_ms=60):
        if len(keys) != 1:
            raise HarnessError("Android keys can't be chorded; press them one at a time")
        self._call(self.dev.key, K.android_keycode(keys[0]))

    def type_text(self, text):
        for i, line in enumerate(text.split("\n")):
            if i:
                self._call(self.dev.key, "KEYCODE_ENTER")
            if line:
                self._call(self.dev.run_fast, f"input text {_shell_quote(line)}")

    # ------------------------------------------------------------- apps
    def launch(self, package: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.]+", package):
            raise HarnessError(f"{package!r} is not an Android package name")
        self._call(self.dev.shell, f"monkey -p {package} -c android.intent.category.LAUNCHER 1")
        self.package = package

    def stop(self, package: str | None = None) -> None:
        package = package or self.package
        if not package or not re.fullmatch(r"[A-Za-z0-9_.]+", package):
            raise HarnessError("no valid package to stop")
        self._call(self.dev.shell, f"am force-stop {package}")

    def foreground(self) -> str:
        return self._call(self.dev.foreground_package)

    def describe(self):
        d = super().describe()
        d.update(serial=self.dev.serial, transport=self.dev.backend, package=self.package)
        return d

    def close(self):
        self.dev.close()

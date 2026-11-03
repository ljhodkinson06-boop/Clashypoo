"""Low-level control of a MuMuPlayer Android instance.

Two backends:
  * nemu  - MuMu's own external_renderer_ipc.dll: ~20 ms screenshots and
            direct touch injection. Used automatically when the DLL is found.
  * adb   - portable fallback (~450 ms screenshots, `input` commands).
ADB is always used for app management (launch, focus checks).
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

MUMU_ROOTS = [
    Path(r"C:\Program Files\Netease\MuMuPlayer"),
    Path(r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0"),
    Path(r"C:\Program Files\Netease\MuMu Player 12"),
    Path(r"D:\Program Files\Netease\MuMuPlayer"),
]
CR_PACKAGE = "com.supercell.clashroyale"
CR_ACTIVITY = "com.supercell.titan.GameApp"

# Hide console windows spawned by subprocess on Windows.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DeviceError(RuntimeError):
    pass


def _mumu_root() -> Path | None:
    if os.environ.get("CR_MUMU_ROOT"):
        return Path(os.environ["CR_MUMU_ROOT"])
    for root in MUMU_ROOTS:
        if root.exists():
            return root
    return None


def _find_mumu_file(*relative: str) -> Path | None:
    root = _mumu_root()
    if root is None:
        return None
    for rel in relative:
        p = root / rel
        if p.exists():
            return p
    return None


def find_adb() -> str:
    """Locate an adb executable: $CR_ADB, MuMu's bundled adb, then PATH."""
    if os.environ.get("CR_ADB"):
        return os.environ["CR_ADB"]
    p = _find_mumu_file(r"nx_main\adb.exe", r"shell\adb.exe", r"nx_device\12.0\shell\adb.exe")
    if p:
        return str(p)
    on_path = shutil.which("adb")
    if on_path:
        return on_path
    raise DeviceError("adb not found; set CR_ADB to the path of adb.exe")


def find_mumu_serial(instance: int = 0) -> str:
    """Ask MuMuManager for the instance's adb port; fall back to the MuMu 12 default."""
    if os.environ.get("CR_SERIAL"):
        return os.environ["CR_SERIAL"]
    mgr = _find_mumu_file(r"nx_main\MuMuManager.exe", r"shell\MuMuManager.exe")
    if mgr:
        try:
            out = subprocess.run(
                [str(mgr), "info", "-v", str(instance)],
                capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW,
            ).stdout
            info = json.loads(out)
            if "adb_port" in info:
                return f"{info.get('adb_host_ip', '127.0.0.1')}:{info['adb_port']}"
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return f"127.0.0.1:{16384 + 32 * instance}"


class NemuIPC:
    """ctypes binding for MuMu's external_renderer_ipc.dll (capture + touch)."""

    def __init__(self, root: Path, instance: int = 0, display: int = 0):
        dll_path = None
        for rel in (r"nx_main\sdk", r"shell\sdk", r"nx_device\12.0\shell\sdk"):
            p = root / rel / "external_renderer_ipc.dll"
            if p.exists():
                dll_path = p
                break
        if dll_path is None:
            raise DeviceError("external_renderer_ipc.dll not found")
        dll = ctypes.CDLL(str(dll_path))
        c_int, c_uint, P = ctypes.c_int, ctypes.c_uint, ctypes.POINTER
        dll.nemu_connect.argtypes = [ctypes.c_wchar_p, c_int]
        dll.nemu_connect.restype = c_int
        dll.nemu_disconnect.argtypes = [c_int]
        dll.nemu_capture_display.argtypes = [c_int, c_uint, c_int, P(c_int), P(c_int), ctypes.c_void_p]
        dll.nemu_capture_display.restype = c_int
        dll.nemu_input_event_touch_down.argtypes = [c_int, c_int, c_int, c_int]
        dll.nemu_input_event_touch_up.argtypes = [c_int, c_int]
        self.dll = dll
        self.display = display
        self.handle = dll.nemu_connect(str(root), instance)
        if not self.handle:
            raise DeviceError(f"nemu_connect failed for {root} instance {instance}")
        w, h = c_int(), c_int()
        if dll.nemu_capture_display(self.handle, display, 0, ctypes.byref(w), ctypes.byref(h), None) != 0:
            raise DeviceError("nemu_capture_display could not report the display size")
        self.width, self.height = w.value, h.value
        self._buf = (ctypes.c_ubyte * (self.width * self.height * 4))()
        self._lock = threading.Lock()

    def capture(self) -> np.ndarray:
        with self._lock:
            w, h = ctypes.c_int(), ctypes.c_int()
            rc = self.dll.nemu_capture_display(
                self.handle, self.display, len(self._buf), ctypes.byref(w), ctypes.byref(h), self._buf
            )
            if rc != 0:
                raise DeviceError(f"nemu_capture_display failed ({rc})")
            if (w.value, h.value) != (self.width, self.height):
                # Orientation or resolution changed; resize the buffer and retry once.
                self.width, self.height = w.value, h.value
                self._buf = (ctypes.c_ubyte * (self.width * self.height * 4))()
                return self.capture()
            px = np.frombuffer(self._buf, np.uint8).reshape(self.height, self.width, 4)
            return px[::-1, :, :3].copy()  # rows arrive bottom-up

    def touch_down(self, x: int, y: int) -> None:
        self.dll.nemu_input_event_touch_down(self.handle, self.display, int(x), int(y))

    def touch_up(self) -> None:
        self.dll.nemu_input_event_touch_up(self.handle, self.display)

    def close(self) -> None:
        if self.handle:
            self.dll.nemu_disconnect(self.handle)
            self.handle = 0


class Device:
    def __init__(self, serial: str, adb: str, nemu: NemuIPC | None = None, read_only: bool = False):
        self.serial = serial
        self.adb = adb
        self.nemu = nemu
        # Read-only devices only capture the screen: every input method raises. The coach
        # runs this way so it can never touch the game (Supercell's fair play rules ban
        # gameplay automation; watching the screen is what a friend looking on does).
        self.read_only = read_only
        self.width = self.height = 0
        self._proc: subprocess.Popen | None = None
        self._seq = 0
        self._input_lock = threading.Lock()

    @property
    def backend(self) -> str:
        return "nemu" if self.nemu else "adb"

    @classmethod
    def connect(cls, serial: str | None = None, instance: int = 0, backend: str | None = None,
                read_only: bool = False) -> "Device":
        """Connect to a MuMu instance. backend: 'nemu', 'adb' or None (nemu if available)."""
        backend = backend or os.environ.get("CR_BACKEND")
        dev = cls(serial=serial or find_mumu_serial(instance), adb=find_adb(), read_only=read_only)
        if ":" in dev.serial:
            dev._adb("connect", dev.serial, use_serial=False, timeout=15)
        state = dev._adb("get-state", timeout=10).strip()
        if state != "device":
            raise DeviceError(f"{dev.serial} is not ready (state={state!r}); is MuMuPlayer running?")
        if backend in (None, "nemu"):
            root = _mumu_root()
            try:
                if root is None:
                    raise DeviceError("MuMuPlayer install folder not found (set CR_MUMU_ROOT)")
                dev.nemu = NemuIPC(root, instance)
            except (DeviceError, OSError, AttributeError):
                if backend == "nemu":
                    raise
        dev.width, dev.height = dev.screen_size()
        return dev

    def close(self) -> None:
        if self.nemu:
            self.nemu.close()
        self._close_shell()

    # ------------------------------------------------------------------ adb
    def _adb(self, *args: str, use_serial: bool = True, timeout: float = 20, binary: bool = False):
        cmd = [self.adb] + (["-s", self.serial] if use_serial else []) + list(args)
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
        except subprocess.TimeoutExpired as e:
            raise DeviceError(f"adb timed out: {' '.join(args)}") from e
        if res.returncode != 0:
            raise DeviceError(f"adb {' '.join(args)} failed: {res.stderr.decode(errors='replace').strip()}")
        return res.stdout if binary else res.stdout.decode(errors="replace")

    def shell(self, command: str, timeout: float = 20) -> str:
        return self._adb("shell", command, timeout=timeout)

    def run_fast(self, command: str) -> None:
        """Run a shell command through a persistent `adb shell`, avoiding per-call process spawn.

        Blocks until the command has finished on the device.
        """
        for attempt in range(2):
            try:
                proc = self._persistent_shell()
                self._seq += 1
                marker = f"__crh_done_{self._seq}__"
                proc.stdin.write(f"{command}; echo {marker}\n".encode())
                proc.stdin.flush()
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        raise OSError("adb shell closed")
                    if marker.encode() in line:
                        return
            except OSError:
                self._close_shell()
                if attempt:
                    self.shell(command)  # last resort: one-shot shell
                    return

    def _persistent_shell(self) -> subprocess.Popen:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [self.adb, "-s", self.serial, "shell"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW,
            )
        return self._proc

    def _close_shell(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
            except OSError:
                pass
        self._proc = None

    # ------------------------------------------------------------ screen
    def screen_size(self) -> tuple[int, int]:
        if self.nemu:
            return self.nemu.width, self.nemu.height
        out = self.shell("wm size")
        # "Physical size: 900x1600" (an "Override size" line may follow; last one wins)
        size = out.strip().splitlines()[-1].split(":")[-1].strip()
        w, h = (int(v) for v in size.split("x"))
        return w, h

    def screenshot(self) -> np.ndarray:
        """Return the current frame as an RGB uint8 array of shape (H, W, 3)."""
        if self.nemu:
            return self.nemu.capture()
        # Raw framebuffer (no PNG encode on the device) is several times faster than `screencap -p`.
        raw = self._adb("exec-out", "screencap", binary=True, timeout=10)
        if len(raw) < 16:
            raise DeviceError("empty screencap")
        w, h, fmt = np.frombuffer(raw[:12], dtype="<u4")
        header = len(raw) - int(w) * int(h) * 4
        if header not in (12, 16):
            raise DeviceError(f"unexpected screencap layout ({len(raw)} bytes for {w}x{h}, fmt={fmt})")
        px = np.frombuffer(raw[header:], dtype=np.uint8).reshape(int(h), int(w), 4)
        return px[:, :, :3].copy()

    # ------------------------------------------------------------- input
    def _check_writable(self) -> None:
        if self.read_only:
            raise DeviceError("this device is read-only (coach mode never sends input)")

    def tap(self, x: float, y: float) -> None:
        self._check_writable()
        if self.nemu:
            with self._input_lock:
                self.nemu.touch_down(x, y)
                time.sleep(0.04)
                self.nemu.touch_up()
            return
        self.run_fast(f"input tap {int(x)} {int(y)}")

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 150) -> None:
        """Press at (x1, y1), move to (x2, y2) over duration_ms, release. Used for card drags."""
        self._check_writable()
        if self.nemu:
            steps = max(2, int(duration_ms / 16))
            with self._input_lock:
                for i in range(steps + 1):
                    t = i / steps
                    self.nemu.touch_down(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
                    time.sleep(duration_ms / 1000 / steps)
                self.nemu.touch_up()
            return
        self.run_fast(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration_ms)}")

    def key(self, keycode: str | int) -> None:
        self._check_writable()
        self.run_fast(f"input keyevent {keycode}")

    def back(self) -> None:
        self.key("KEYCODE_BACK")

    # --------------------------------------------------------------- app
    def foreground_package(self) -> str:
        out = self.shell("dumpsys window | grep mCurrentFocus")
        # mCurrentFocus=Window{835b52 u0 com.supercell.clashroyale/com.supercell.titan.GameApp}
        try:
            return out.split(" u0 ")[1].split("/")[0].strip()
        except IndexError:
            return ""

    def launch_game(self, wait: float = 0) -> None:
        self._check_writable()
        self.shell(f"am start -n {CR_PACKAGE}/{CR_ACTIVITY}")
        if wait:
            time.sleep(wait)

    def stop_game(self) -> None:
        self._check_writable()
        self.shell(f"am force-stop {CR_PACKAGE}")

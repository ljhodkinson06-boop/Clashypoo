"""Any Windows desktop window: GDI capture of the client area, SendInput keyboard and mouse.

Capture tries PrintWindow first (works while the window is covered), then falls back to
copying the window's area from the screen (needs it visible). Games in exclusive
fullscreen often capture as black: switch them to windowed or borderless.

Input goes through SendInput, the same path as a real keyboard and mouse, so the window is
brought to the front before each action. Keys are sent as scan codes, which DirectInput
and raw-input games read.
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

import numpy as np

from .. import keys as K
from .base import Backend, HarnessError

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

H = ctypes.c_void_p
for fn, args, res in [
    (user32.GetDC, [wintypes.HWND], H),
    (user32.ReleaseDC, [wintypes.HWND, H], ctypes.c_int),
    (user32.PrintWindow, [wintypes.HWND, H, wintypes.UINT], wintypes.BOOL),
    (gdi32.CreateCompatibleDC, [H], H),
    (gdi32.CreateCompatibleBitmap, [H, ctypes.c_int, ctypes.c_int], H),
    (gdi32.SelectObject, [H, H], H),
    (gdi32.DeleteObject, [H], wintypes.BOOL),
    (gdi32.DeleteDC, [H], wintypes.BOOL),
    (gdi32.BitBlt, [H] + [ctypes.c_int] * 4 + [H, ctypes.c_int, ctypes.c_int, wintypes.DWORD], wintypes.BOOL),
    (gdi32.GetDIBits, [H, H, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
    (kernel32.OpenProcess, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], H),
    (kernel32.CloseHandle, [H], wintypes.BOOL),
    (kernel32.QueryFullProcessImageNameW, [H, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
]:
    fn.argtypes, fn.restype = args, res


def _dpi_aware() -> None:
    """Make window and cursor coordinates physical pixels, so capture and clicks line up."""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


_dpi_aware()

# ------------------------------------------------------------------ windows

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
DWMWA_CLOAKED = 14


def _title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


def _client_size(hwnd: int) -> tuple[int, int]:
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def _client_origin(hwnd: int) -> tuple[int, int]:
    p = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y


def list_windows() -> list[dict]:
    """Visible top-level windows with a title, as {hwnd, title, exe, pid, width, height}."""
    found: list[dict] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        cloaked = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        title = _title(hwnd)
        if cloaked.value or not title:
            return True
        w, h = _client_size(hwnd)
        pid = _pid(hwnd)
        found.append({
            "hwnd": int(hwnd), "title": title, "exe": _exe(pid), "pid": pid, "width": w, "height": h,
            "minimized": bool(user32.IsIconic(hwnd)),
        })
        return True

    user32.EnumWindows(cb, 0)
    return found


def find_window(title: str | None = None, exe: str | None = None, hwnd: int | None = None) -> dict:
    """Pick a window by handle, title substring and/or exe name (case-insensitive).

    Several matches: the largest wins.
    """
    wins = list_windows()
    if hwnd is not None:
        match = [w for w in wins if w["hwnd"] == hwnd]
    else:
        if not title and not exe:
            raise HarnessError("give a window title, an exe name or a handle")
        t = (title or "").lower()
        e = (exe or "").lower()
        if e and not e.endswith(".exe"):
            e += ".exe"
        match = [
            w for w in wins
            if (not t or t in w["title"].lower()) and (not e or w["exe"].lower() == e)
        ]
    if not match:
        sample = ", ".join(f"{w['title']!r} ({w['exe']})" for w in wins[:25])
        raise HarnessError(f"no window matches title={title!r} exe={exe!r}. Open windows: {sample}")
    return max(match, key=lambda w: w["width"] * w["height"])


# ------------------------------------------------------------------ capture

SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
PW_CLIENTONLY, PW_RENDERFULLCONTENT = 0x1, 0x2


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


def _grab(hwnd: int, w: int, h: int, method: str) -> np.ndarray:
    """'printwindow': ask the window to paint its client area. 'screen': copy it off the desktop."""
    src_hwnd = hwnd if method == "printwindow" else 0
    src = user32.GetDC(src_hwnd)
    if not src:
        raise HarnessError("GetDC failed")
    mem = gdi32.CreateCompatibleDC(src)
    bmp = gdi32.CreateCompatibleBitmap(src, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if method == "printwindow":
            ok = user32.PrintWindow(hwnd, mem, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        else:
            x, y = _client_origin(hwnd)
            ok = gdi32.BitBlt(mem, 0, 0, w, h, src, x, y, SRCCOPY | CAPTUREBLT)
        gdi32.SelectObject(mem, old)  # GetDIBits needs the bitmap deselected
        if not ok:
            raise HarnessError(f"{method} capture failed")
        bi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                              biPlanes=1, biBitCount=32, biCompression=0)
        buf = (ctypes.c_ubyte * (w * h * 4))()
        if gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0) != h:
            raise HarnessError("GetDIBits failed")
        return np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, 2::-1].copy()  # BGRA -> RGB
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(src_hwnd, src)


# -------------------------------------------------------------------- input

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x1, 0x800, 0x8000, 0x4000
BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send(*events: INPUT) -> None:
    arr = (INPUT * len(events))(*events)
    if user32.SendInput(len(events), arr, ctypes.sizeof(INPUT)) != len(events):
        raise HarnessError(f"SendInput was blocked (error {ctypes.get_last_error()})")


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    return INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0))


def _key(name: str, up: bool) -> INPUT:
    vk = K.vk(name)
    scan = user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
    flags = (KEYEVENTF_SCANCODE if scan else 0) | (KEYEVENTF_KEYUP if up else 0)
    if name in K.EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, 0))


def _unicode(unit: int, up: bool) -> INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, unit, flags, 0, 0))


def _abs_move(sx: int, sy: int) -> INPUT:
    """Absolute move to screen pixel (sx, sy) across all monitors."""
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    nx = round((sx - vx) * 65535 / max(1, vw - 1))
    ny = round((sy - vy) * 65535 / max(1, vh - 1))
    return _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)


class WindowBackend(Backend):
    kind = "window"

    def __init__(self, title: str | None = None, exe: str | None = None, hwnd: int | None = None,
                 capture: str | None = None, focus: bool = True):
        info = find_window(title, exe, hwnd)
        self.hwnd = info["hwnd"]
        self.title, self.exe, self.pid = info["title"], info["exe"], info["pid"]
        # auto: PrintWindow, switching to screen copy for good if it returns black frames
        self.capture = capture or os.environ.get("GH_CAPTURE", "auto")
        self.auto_focus = focus
        self._held: list[str] = []

    # ------------------------------------------------------------ helpers
    def _check(self) -> None:
        if not user32.IsWindow(self.hwnd):
            raise HarnessError(f"window {self.title!r} has closed")

    def focus(self) -> None:
        self._check()
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, 9)  # SW_RESTORE
            time.sleep(0.3)
        if user32.GetForegroundWindow() == self.hwnd:
            return
        # Only the foreground thread may hand over focus; borrow its input state briefly.
        fg_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        me = kernel32.GetCurrentThreadId()
        attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
        try:
            user32.BringWindowToTop(self.hwnd)
            user32.SetForegroundWindow(self.hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(me, fg_thread, False)
        for _ in range(10):
            if user32.GetForegroundWindow() == self.hwnd:
                time.sleep(0.05)
                return
            time.sleep(0.03)
        raise HarnessError(f"could not bring {self.title!r} to the front; click it once and retry")

    def _ready(self) -> None:
        if self.auto_focus:
            self.focus()
        else:
            self._check()

    def _to_screen(self, x: float, y: float) -> tuple[int, int]:
        w, h = self.size()
        if not (0 <= x < w and 0 <= y < h):
            raise HarnessError(f"({x:.0f}, {y:.0f}) is outside the {w}x{h} window")
        ox, oy = _client_origin(self.hwnd)
        return ox + int(x), oy + int(y)

    # ---------------------------------------------------------- Backend
    def size(self) -> tuple[int, int]:
        self._check()
        return _client_size(self.hwnd)

    def screenshot(self) -> np.ndarray:
        w, h = self.size()
        if w <= 0 or h <= 0:
            raise HarnessError(f"{self.title!r} has no visible client area (minimized?)")
        if self.capture == "screen":
            return _grab(self.hwnd, w, h, "screen")
        try:
            frame = _grab(self.hwnd, w, h, "printwindow")
        except HarnessError:
            if self.capture == "printwindow":
                raise
            frame = None
        if self.capture == "auto" and (frame is None or frame.max() < 8):
            alt = _grab(self.hwnd, w, h, "screen")
            if frame is None or alt.max() >= 8:
                self.capture = "screen"
                return alt
        return frame

    def click(self, x, y, button="left", count=1, hold_ms=0):
        down, up = BUTTONS[button]
        self._ready()
        _send(_abs_move(*self._to_screen(x, y)))
        time.sleep(0.02)
        for i in range(max(1, count)):
            _send(_mouse(down))
            time.sleep(max(hold_ms, 30) / 1000)
            _send(_mouse(up))
            if i + 1 < count:
                time.sleep(0.05)

    def drag(self, x1, y1, x2, y2, duration_ms=300, button="left"):
        down, up = BUTTONS[button]
        a, b = self._to_screen(x1, y1)
        c, d = self._to_screen(x2, y2)
        self._ready()
        _send(_abs_move(a, b))
        time.sleep(0.03)
        _send(_mouse(down))
        steps = max(2, duration_ms // 10)
        try:
            for i in range(1, steps + 1):
                t = i / steps
                _send(_abs_move(round(a + (c - a) * t), round(b + (d - b) * t)))
                time.sleep(duration_ms / 1000 / steps)
        finally:
            _send(_mouse(up))

    def mouse_to(self, x, y):
        self._ready()
        _send(_abs_move(*self._to_screen(x, y)))

    def scroll(self, x, y, amount):
        self._ready()
        _send(_abs_move(*self._to_screen(x, y)))
        time.sleep(0.02)
        step = 1 if amount > 0 else -1
        for _ in range(abs(int(amount))):
            _send(_mouse(MOUSEEVENTF_WHEEL, data=120 * step))
            time.sleep(0.03)

    def mouse_move(self, dx, dy):
        self._ready()
        _send(_mouse(MOUSEEVENTF_MOVE, int(dx), int(dy)))

    def press(self, keys, hold_ms=60):
        for k in keys:
            K.vk(k)  # validate before pressing anything
        self._ready()
        _send(*[_key(k, False) for k in keys])
        try:
            time.sleep(max(hold_ms, 20) / 1000)
        finally:
            _send(*[_key(k, True) for k in reversed(keys)])

    def key_down(self, keys):
        for k in keys:
            K.vk(k)
        self._ready()
        _send(*[_key(k, False) for k in keys])
        self._held += [k for k in keys if k not in self._held]

    def key_up(self, keys):
        self._ready()
        _send(*[_key(k, True) for k in reversed(keys)])
        self._held = [k for k in self._held if k not in keys]

    def release_all(self):
        if self._held and user32.IsWindow(self.hwnd):
            try:
                _send(*[_key(k, True) for k in reversed(self._held)])
            except HarnessError:
                pass
        self._held = []

    def type_text(self, text):
        self._ready()
        for ch in text:
            if ch == "\n":
                self.press(["enter"], 20)
                continue
            units = ch.encode("utf-16-le")
            codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
            _send(*[_unicode(u, False) for u in codes], *[_unicode(u, True) for u in codes])
            time.sleep(0.01)

    def describe(self):
        d = super().describe()
        d.update(title=self.title, exe=self.exe, pid=self.pid, hwnd=self.hwnd, capture=self.capture)
        return d

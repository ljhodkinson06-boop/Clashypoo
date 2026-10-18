"""Key names shared by every backend.

A key spec is one or more names joined by '+', e.g. "w", "space", "ctrl+s", "shift+f5".
Names are case-insensitive. Single characters (letters, digits, punctuation) are their own name.
"""

from __future__ import annotations

# Windows virtual-key codes.
VK: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "space": 0x20, "pageup": 0x21,
    "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27,
    "down": 0x28, "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E, "win": 0x5B,
    "menu": 0x5D, "numlock": 0x90, "scrolllock": 0x91,
    "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3, "lalt": 0xA4, "ralt": 0xA5,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    "num*": 0x6A, "num+": 0x6B, "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
}
VK.update({chr(c): c for c in range(ord("0"), ord("9") + 1)})
VK.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({f"num{i}": 0x60 + i for i in range(10)})

# Keys whose scan code needs the E0 prefix (KEYEVENTF_EXTENDEDKEY).
EXTENDED = {
    "insert", "delete", "home", "end", "pageup", "pagedown", "left", "up", "right", "down",
    "rctrl", "ralt", "num/", "win", "menu", "printscreen",
}

ALIASES = {
    "escape": "esc", "return": "enter", "control": "ctrl", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "arrowleft": "left", "arrowright": "right",
    "arrowup": "up", "arrowdown": "down", "spacebar": "space", "bksp": "backspace",
    "cmd": "win", "super": "win", "option": "alt", "plus": "=", "minus": "-",
}

# Android KEYCODE_* names for the keys that make sense on a touch device.
ANDROID: dict[str, str] = {
    "back": "KEYCODE_BACK", "esc": "KEYCODE_BACK", "home": "KEYCODE_HOME",
    "menu": "KEYCODE_MENU", "appswitch": "KEYCODE_APP_SWITCH", "enter": "KEYCODE_ENTER",
    "backspace": "KEYCODE_DEL", "delete": "KEYCODE_FORWARD_DEL", "tab": "KEYCODE_TAB",
    "space": "KEYCODE_SPACE", "up": "KEYCODE_DPAD_UP", "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT", "right": "KEYCODE_DPAD_RIGHT", "volumeup": "KEYCODE_VOLUME_UP",
    "volumedown": "KEYCODE_VOLUME_DOWN", "power": "KEYCODE_POWER",
}
ANDROID.update({chr(c).lower(): f"KEYCODE_{chr(c)}" for c in range(ord("A"), ord("Z") + 1)})
ANDROID.update({str(d): f"KEYCODE_{d}" for d in range(10)})


def normalize(name: str) -> str:
    n = name.strip().lower()
    if not n and name:
        return "space"  # " " typed as a key
    return ALIASES.get(n, n)


def parse(spec: str) -> list[str]:
    """'Ctrl+Shift+S' -> ['ctrl', 'shift', 's']. A literal '+' key is written 'plus'."""
    parts = [normalize(p) for p in spec.split("+")] if spec.strip() != "+" else ["="]
    if not parts or any(not p for p in parts):
        raise ValueError(f"bad key spec {spec!r}")
    return parts


def vk(name: str) -> int:
    try:
        return VK[name]
    except KeyError:
        raise ValueError(f"unknown key {name!r}; known: {', '.join(sorted(VK))}") from None


def android_keycode(name: str) -> str:
    if name in ANDROID:
        return ANDROID[name]
    if name.upper().startswith("KEYCODE_"):
        return name.upper()
    raise ValueError(f"no Android key for {name!r}; use one of {', '.join(sorted(ANDROID))} or a KEYCODE_* name")

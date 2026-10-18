"""gameharness logic against a fake backend (no game or window needed)."""

import json

import cv2
import numpy as np
import pytest

from gameharness import keys as K
from gameharness.backends import Backend, HarnessError
from gameharness.harness import GameHarness, change_fraction, connect, match_template
from gameharness.profile import Profile


class FakeBackend(Backend):
    kind = "fake"

    def __init__(self, w=2560, h=1440):
        rng = np.random.default_rng(0)
        self.img = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
        self.calls = []

    def size(self):
        return self.img.shape[1], self.img.shape[0]

    def screenshot(self):
        return self.img.copy()

    def click(self, x, y, button="left", count=1, hold_ms=0):
        self.calls.append(("click", round(x), round(y), button, count))

    def drag(self, x1, y1, x2, y2, duration_ms=300, button="left"):
        self.calls.append(("drag", round(x1), round(y1), round(x2), round(y2)))

    def press(self, keys, hold_ms=60):
        self.calls.append(("press", tuple(keys)))

    def key_down(self, keys):
        self.calls.append(("down", tuple(keys)))

    def key_up(self, keys):
        self.calls.append(("up", tuple(keys)))

    def release_all(self):
        self.calls.append(("release_all",))

    def mouse_move(self, dx, dy):
        self.calls.append(("move", dx, dy))

    def type_text(self, text):
        self.calls.append(("type", text))


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_PROFILES", str(tmp_path))
    return tmp_path


@pytest.fixture
def g(profiles):
    return GameHarness(FakeBackend(), Profile.scratch("Fake Game", {"type": "fake"}))


def test_key_parse():
    assert K.parse("Ctrl+Shift+S") == ["ctrl", "shift", "s"]
    assert K.parse("Escape") == ["esc"]
    assert K.parse("+") == ["="]
    with pytest.raises(ValueError):
        K.parse("ctrl+")
    with pytest.raises(ValueError):
        K.vk("hyperdrive")
    assert K.android_keycode("back") == "KEYCODE_BACK"
    assert K.android_keycode("q") == "KEYCODE_Q"


def test_view_scale_and_click_mapping(g):
    assert g.view_size() == (1280, 720)
    assert g.look().size == (1280, 720)
    g.click(640, 360)
    assert g.backend.calls[-1] == ("click", 1280, 720, "left", 1)


def test_small_targets_are_not_upscaled(profiles):
    h = GameHarness(FakeBackend(800, 600), Profile.scratch("x", {}))
    assert h.scale == 1.0 and h.look(grid=True).size == (800, 600)


def test_zoom_returns_full_resolution(g):
    img = g.zoom(100, 100, 50, 25, grid=False)
    assert img.size == (400, 200)  # 100x50 backend px, upscaled 4x
    with pytest.raises(HarnessError):
        g.zoom(5000, 5000, 10, 10)


def test_sequence_runs_and_releases(g):
    done = g.run([{"down": "w"}, {"wait": 0}, {"press": "space"}, {"click": [10, 20], "button": "right"}])
    assert len(done) == 4
    calls = g.backend.calls
    assert calls[0] == ("down", ("w",))
    assert calls[1] == ("press", ("space",))
    assert calls[2] == ("click", 20, 40, "right", 1)
    assert calls[-1] == ("release_all",)


def test_sequence_reports_failing_step(g):
    with pytest.raises(HarnessError, match="step 1"):
        g.run([{"press": "a"}, {"fly": True}])
    assert g.backend.calls[-1] == ("release_all",)


def test_mouse_move_splits_exactly(g):
    g.mouse_move(101, -37, duration_ms=50)
    moves = [c for c in g.backend.calls if c[0] == "move"]
    assert sum(m[1] for m in moves) == 101 and sum(m[2] for m in moves) == -37


def test_profile_keys_points_and_save(g, profiles):
    g.set_key("jump", "space")
    g.set_point("play", 640, 180)
    g.set_notes("Press jump on the title screen.")
    g.press("jump")
    assert g.backend.calls[-1] == ("press", ("space",))
    assert g.point("play") == (640, 180)

    saved = json.loads((profiles / "fake-game" / "profile.json").read_text())
    assert saved["keys"] == {"jump": "space"} and saved["points"]["play"] == [0.5, 0.25]
    again = Profile.load("fake-game")
    assert again.notes == "Press jump on the title screen." and again.folder == profiles / "fake-game"


def test_connect_picks_up_saved_profile(profiles, monkeypatch):
    Profile(name="Fake", target={"type": "fake"}, notes="hi").save()
    monkeypatch.setattr("gameharness.backends.open_target", lambda t: FakeBackend())
    monkeypatch.setattr("gameharness.harness._default_name", lambda b: "Fake")
    assert connect({"type": "fake"}).profile.notes == "hi"
    assert connect(profile="fake").profile.target == {"type": "fake"}


def test_template_roundtrip(g):
    g.save_template("icon", 200, 100, 40, 30)  # view coords -> 80x60 backend crop at (400, 200)
    assert g.list_templates() == ["icon"]
    hits = g.find("icon")
    assert hits and hits[0]["score"] > 0.99
    assert (hits[0]["x"], hits[0]["y"], hits[0]["w"], hits[0]["h"]) == (220, 115, 40, 30)
    assert g.find("icon", region=(150, 50, 200, 200))[0]["x"] == 220
    assert g.find("icon", region=(600, 400, 200, 200)) == []
    assert g.forget_template("icon") and g.list_templates() == []


def test_template_survives_resize(g):
    g.backend.img = cv2.GaussianBlur(g.backend.img, (0, 0), 6)  # real screens are smooth, not noise
    g.save_template("patch", 300, 300, 60, 60)
    g.backend.img = cv2.resize(g.backend.img, (1280, 720), interpolation=cv2.INTER_AREA)  # window halved
    hits = g.find("patch", threshold=0.6)
    assert hits and abs(hits[0]["x"] - 330) <= 2 and abs(hits[0]["y"] - 330) <= 2


def test_match_template_suppresses_overlaps():
    frame = np.zeros((100, 200, 3), np.uint8)
    tpl = np.zeros((10, 10, 3), np.uint8)
    tpl[2:8, 2:8] = 255
    frame[20:30, 20:30] = tpl
    frame[60:70, 150:160] = tpl
    hits = match_template(frame, tpl, 0.9)
    assert sorted((m.x, m.y) for m in hits) == [(25, 25), (155, 65)]


def test_change_fraction():
    a = np.zeros((200, 200, 3), np.uint8)
    b = a.copy()
    assert change_fraction(a, b) == 0
    b[:100] = 255
    assert change_fraction(a, b) == pytest.approx(0.5, abs=0.02)


def test_wait_for_change_times_out_when_static(g):
    r = g.wait_for_change(timeout=0.3)
    assert r["changed"] is False

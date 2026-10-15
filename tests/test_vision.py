"""Vision readers against real 900x1600 screenshots in tests/fixtures."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from crharness import vision as V
from crharness.layout import Layout

FIX = Path(__file__).parent / "fixtures"
LAY = Layout()


def load(name: str) -> np.ndarray:
    return np.asarray(Image.open(FIX / name).convert("RGB"))


@pytest.mark.parametrize(
    "name, screen",
    [
        ("home.png", "home"),
        ("battle_8elixir.png", "battle"),
        ("battle_6elixir_emptyslot.png", "battle"),
        ("battle_card_selected.png", "battle"),
        ("end_loss.png", "battle_end"),
        ("loading_vs.png", "loading"),
    ],
)
def test_classify(name, screen):
    assert V.classify_screen(load(name), LAY) == screen


def test_elixir():
    assert V.read_elixir(load("battle_8elixir.png"), LAY) == pytest.approx(8.97, abs=0.05)
    assert V.read_elixir(load("battle_6elixir_emptyslot.png"), LAY) == pytest.approx(6.0, abs=0.05)


def test_empty_slot():
    img = load("battle_6elixir_emptyslot.png")
    assert [V.slot_is_empty(img, LAY, s) for s in range(4)] == [False, True, False, False]


def test_selected_slot():
    assert V.selected_slot(load("battle_card_selected.png"), LAY) == 3
    assert V.selected_slot(load("battle_8elixir.png"), LAY) is None


def test_crowns():
    assert V.read_crowns(load("end_loss.png"), LAY) == {"you": 0, "opponent": 3}


def test_card_thumbnail_self_match():
    img = load("battle_8elixir.png")
    thumbs = [V.card_thumbnail(img, LAY, s) for s in range(4)]
    for i, a in enumerate(thumbs):
        for j, b in enumerate(thumbs):
            score = float((a * b).sum())
            assert (score > 0.99) if i == j else (score < 0.8)


def test_tile_mapping_roundtrip():
    for tx, ty in [(0, 0), (3.5, 6.5), (9, 16), (17.5, 31.5)]:
        px = LAY.tile_to_px(tx, ty)
        back = LAY.px_to_tile(*px)
        assert back == pytest.approx((tx, ty), abs=0.03)
    # Princess towers and river line up with the measured screenshot.
    assert LAY.tile_to_px(3.5, 15.5)[0] == pytest.approx(216, abs=3)
    assert LAY.tile_to_px(9, 16)[1] == pytest.approx(690, abs=4)

"""MCP server exposing Clash Royale (on MuMuPlayer) as tools for LLM agents.

Run:  python -m crharness serve        (stdio transport; see .mcp.json)
"""

from __future__ import annotations

import io
import os
import threading
import time

from mcp.server.mcpserver import Image, MCPServer

from . import layout as L
from .bot import play_battle
from .game import ClashRoyale
from .strategy import Strategy

SHOT_SCALE = float(os.environ.get("CR_SHOT_SCALE", "0.5"))
ALLOW_LADDER = os.environ.get("CR_ALLOW_LADDER") == "1"

INSTRUCTIONS = f"""
You are controlling Clash Royale running in the MuMuPlayer Android emulator.

Screens: `screen` in every state is one of battle, battle_end, home, loading, unknown.
For anything the structured state does not cover (popups, menus, rewards), call `look`
and use `tap` with pixel coordinates of the screenshot you were shown.

ARENA COORDINATES (used by play_card): 18 x 32 tile grid, origin at YOUR bottom-left.
  x: 0 (left edge) .. 18 (right edge); lanes: left ~3.5, centre 9, right ~14.5
  y: 0 (your back wall) .. 32 (enemy back wall)
  Rows 0-14 are your side, 15-16 the river, 17-31 the enemy side.
  Fractional values are fine; tile (c, r) centre is (c + 0.5, r + 0.5).
  Troops/buildings may only be dropped on your side (the game snaps illegal drops to
  the nearest legal tile, usually the bridge). Spells can target anywhere. When an enemy
  princess tower falls, its lane's pocket on the enemy side becomes deployable.
  Landmarks you can pass as `landmark`: {", ".join(sorted(L.LANDMARKS))}.
  `look(grid=True)` draws this grid with labels on the screenshot.

CARDS: hand slots are 0-3 from left to right. The harness only knows card names after
they are labelled: during a battle, call `label_card(slot, name)` once per card in the
deck (read names from the screenshot; cost and kind come from the built-in card table,
or pass them). Evolution cards look different once their evolution is charged (a purple
glow): label that look too when you see it. After that, `hand` entries carry name, cost,
kind and `playable` (enough elixir).

STATE also carries `enemies` / `allies` (troops seen by their health bars, as tile
positions with a rough `size` and an `air` flag) and `towers` (princess tower health 0..1).

Elixir: starts at 5, max 10, ~1 per 2.8 s (2x in the last minute, 3x in overtime).
A battle lasts 3:00 plus overtime. Everything is real time: a Hog Rider reaches a tower
~4 s after crossing the bridge, faster than you can look and decide.

So DON'T micro-manage with play_card. Use `autoplay(seconds)`: the built-in strategy
engine defends, counter-pushes, spends spells and manages elixir in real time. You steer
it between calls: `lane` (where to attack), `aggression` (0 defensive .. 1 all-in), and
read back what it did. `suggest_move` shows what it would do right now. Call
`strategy_guide` once for the principles (elixir trades, pulling with buildings,
counter-pushing, spell value, game phases) and how the engine applies them.

Typical loop: start_training_match -> label your cards -> repeat autoplay(45) and adjust
lane/aggression from the returned summary -> finish_battle.
"""

mcp = MCPServer("clash-royale", instructions=INSTRUCTIONS)

_game: ClashRoyale | None = None
_game_lock = threading.Lock()


def game() -> ClashRoyale:
    """Connect lazily so the server starts even if MuMu is not up yet."""
    global _game
    with _game_lock:
        if _game is None:
            _game = ClashRoyale()
        return _game


def _jpeg(scale: float, grid: bool) -> tuple[bytes, tuple[int, int], dict]:
    from PIL import Image as PILImage

    g = game()
    frame = g.frame()
    st = g.state(frame)
    png = g.screenshot_png(scale=scale, grid=grid, img=frame)
    pil = PILImage.open(io.BytesIO(png)).convert("RGB")
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=85)
    return buf.getvalue(), pil.size, st.to_dict()


def _shot_to_device(x: float, y: float) -> tuple[int, int]:
    return round(x / SHOT_SCALE), round(y / SHOT_SCALE)


# ----------------------------------------------------------------- perception

@mcp.tool()
def get_state() -> dict:
    """Fast structured state (~20 ms): screen, elixir, hand (slot, card, cost, kind,
    playable, empty), next_card, selected_slot, battle_elapsed_s, crowns (on battle_end)."""
    return game().state().to_dict()


@mcp.tool(structured_output=False)
def look(grid: bool = False) -> list:
    """Screenshot of the emulator plus the structured state.

    grid=True overlays the 18x32 arena tile grid with coordinate labels (bottom-origin),
    useful for choosing play_card targets. Pixel coordinates in this image are the
    coordinate frame used by `tap` and `swipe`.
    """
    data, (w, h), st = _jpeg(SHOT_SCALE, grid)
    note = f"Screenshot is {w}x{h}px (tap/swipe use this frame). State: {st}"
    return [Image(data=data, format="jpeg"), note]


# -------------------------------------------------------------------- actions

@mcp.tool()
def play_card(slot: int, x: float | None = None, y: float | None = None, landmark: str | None = None) -> dict:
    """Drag the card in hand slot 0-3 onto the arena at tile (x, y), or at a named landmark.

    Returns ok/reason plus elixir before/after. Rejections (not enough elixir, empty slot)
    cost nothing; the card stays in hand.
    """
    if landmark:
        target = landmark
    elif x is not None and y is not None:
        target = (x, y)
    else:
        return {"ok": False, "reason": "give x and y, or a landmark"}
    return game().play_card(slot, target)


@mcp.tool()
def tap(x: float, y: float) -> dict:
    """Tap a point given in the pixel frame of the last `look` screenshot.

    Use for menus, popups and buttons. In battle prefer play_card: if a card is
    selected (state.selected_slot), a tap on the arena deploys it.
    """
    dx, dy = _shot_to_device(x, y)
    game().tap(dx, dy)
    time.sleep(0.3)
    return game().state().to_dict()


@mcp.tool()
def swipe(x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> dict:
    """Swipe/drag between two points in the `look` screenshot frame (e.g. scrolling menus)."""
    a, b = _shot_to_device(x1, y1)
    c, d = _shot_to_device(x2, y2)
    game().device.swipe(a, b, c, d, duration_ms)
    time.sleep(0.3)
    return game().state().to_dict()


@mcp.tool()
def press_back() -> dict:
    """Android back button (closes most popups/menus)."""
    game().back()
    time.sleep(0.5)
    return game().state().to_dict()


@mcp.tool()
def wait(seconds: float = 1.0) -> dict:
    """Let the game run for up to 10 s, then return the state."""
    time.sleep(max(0.0, min(seconds, 10.0)))
    return game().state().to_dict()


@mcp.tool()
def wait_for_elixir(amount: float, timeout_s: float = 10.0) -> dict:
    """Block until elixir >= amount (or the battle ends / timeout, max 30 s); returns the state."""
    g = game()
    deadline = time.time() + max(0.0, min(timeout_s, 30.0))
    while True:
        st = g.state()
        if st.screen != "battle" or (st.elixir or 0) >= amount or time.time() > deadline:
            return st.to_dict()
        time.sleep(0.1)


# ------------------------------------------------------------------- strategy

_strategy: Strategy | None = None
_strategy_battle: float | None = None


def strategy() -> Strategy:
    """One Strategy per battle, so its memory (plays, flyers seen) carries across calls."""
    global _strategy, _strategy_battle
    g = game()
    if _strategy is None or g._battle_started_at != _strategy_battle:
        _strategy, _strategy_battle = Strategy(), g._battle_started_at
    return _strategy


@mcp.tool()
def autoplay(seconds: float = 45, lane: str | None = None, aggression: float | None = None) -> dict:
    """Let the strategy engine play the current battle for up to `seconds` (max 120), or
    until it ends. lane: "left"/"right" to focus attacks there (None = engine picks the
    weaker enemy tower). aggression: 0 = defend and counter-push only, 0.5 = default,
    1 = push whenever possible. Settings persist for the rest of the battle.
    Returns the plays made (with reasons), whether the battle ended, and the last state."""
    g = game()
    st = g.state()
    if st.screen != "battle":
        return {"ok": False, "reason": f"not in a battle (screen={st.screen})"}
    strat = strategy()
    if lane is not None:
        strat.preferred_lane = lane if lane in ("left", "right") else None
    if aggression is not None:
        strat.p.aggression = max(0.0, min(1.0, aggression))
    out = play_battle(g, strat, duration_s=max(1.0, min(seconds, 120.0)), log=lambda _line: None)
    last = out["last_state"] or {}
    return {"ok": True, "ended": out["ended"], "plays": out["plays"],
            "towers": last.get("towers"), "elixir": last.get("elixir"),
            "battle_elapsed_s": last.get("battle_elapsed_s")}


@mcp.tool()
def suggest_move() -> dict:
    """What the strategy engine would play right now (slot, card, target tile, intent,
    reason), without playing it. Pass the result to play_card to follow it."""
    g = game()
    st = g.state()
    strat = strategy()
    strat.observe(st)
    move = strat.decide(st)
    return {"move": move.to_dict() if move else None, "state": st.to_dict()}


@mcp.tool()
def strategy_guide() -> str:
    """The Clash Royale strategy guide (STRATEGY.md): principles and how the engine uses them."""
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "STRATEGY.md"
    return path.read_text(encoding="utf-8") if path.exists() else "STRATEGY.md not found"


# ----------------------------------------------------------------- navigation

@mcp.tool()
def start_training_match() -> dict:
    """Go to the home screen and start a Training Camp match vs the AI (no trophies at stake).
    Returns the state once the battle has started (or whatever screen it got stuck on)."""
    return game().start_training_match().to_dict()


@mcp.tool()
def start_ladder_match() -> dict:
    """Press Battle on the home screen: a real online match where trophies are won or lost.
    Disabled unless the server was started with CR_ALLOW_LADDER=1."""
    if not ALLOW_LADDER:
        return {"ok": False, "reason": "ladder matches are disabled; the user must set CR_ALLOW_LADDER=1"}
    return game().start_ladder_match().to_dict()


@mcp.tool()
def finish_battle() -> dict:
    """Wait for the battle to end, read the crowns, and tap OK to return home."""
    st = game().finish_battle().to_dict()
    crowns = st.get("crowns") or {}
    if crowns:
        you, opp = crowns.get("you", 0), crowns.get("opponent", 0)
        st["result"] = "win" if you > opp else "loss" if opp > you else "draw"
    return st


@mcp.tool()
def go_home() -> dict:
    """Dismiss end screens/popups until the home screen shows (won't leave a live battle)."""
    return game().go_home().to_dict()


# ---------------------------------------------------------------------- cards

@mcp.tool()
def label_card(slot: int, name: str, cost: int | None = None, kind: str | None = None) -> dict:
    """Teach the recogniser the card in hand slot 0-3 (battle only). Cost and kind (troop,
    spell, building) default to the built-in card table; pass them for cards it lacks.
    Use slot=-1 for the small 'Next' card. Labelling the same name again adds another sample."""
    return game().label_card(None if slot == -1 else slot, name, cost, kind)


@mcp.tool()
def list_cards() -> list:
    """Cards the recogniser knows."""
    return game().library.summary()


@mcp.tool()
def forget_card(name: str) -> dict:
    """Remove a (mis)labelled card from the library."""
    return {"removed": game().library.forget(name)}


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()

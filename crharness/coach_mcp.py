"""Read-only MCP server: lets an LLM watch a Clash Royale game and coach the player.

Run:  python -m crharness coach-serve        (stdio; see .mcp.json, server "cr-coach")

Unlike the `clash-royale` server it has no input tools at all, and the device is opened
read-only, so nothing here can play for the player.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

from mcp.server.mcpserver import Image, MCPServer

from . import knowledge as K
from .coach import Coach, connect_read_only
from .game import ClashRoyale
from .voice import Voice

SHOT_SCALE = float(os.environ.get("CR_SHOT_SCALE", "0.5"))
GUIDE = Path(__file__).resolve().parent.parent / "COACHING.md"

INSTRUCTIONS = """
You are a Clash Royale coach watching a human play in the MuMuPlayer emulator. You can
see the game but cannot touch it: there are no input tools, by design (Supercell's fair
play rules ban automation; a coach that only watches is like a friend looking on).

`start_coaching` runs the built-in coach: it detects each card the player places, judges
it against the rules in COACHING.md and speaks a short verdict aloud. `coach_report`
returns the moves and comments so far; `look` shows the screen; `say` speaks your own
line through the same voice. Keep spoken lines under ~10 words, about a move the player
already made, and only when it adds something the built-in coach didn't say.

Read `coaching_guide` once: it holds the researched knowledge with a reliability grade
(A verified mechanic .. D volatile) for every point. Prefer A/B points when advising.
"""

mcp = MCPServer("cr-coach", instructions=INSTRUCTIONS)

_cr: ClashRoyale | None = None
_coach: Coach | None = None
_voice: Voice | None = None


def cr() -> ClashRoyale:
    global _cr
    if _cr is None:
        _cr = connect_read_only()
    return _cr


def voice() -> Voice:
    global _voice
    if _voice is None:
        _voice = Voice("sapi", log=lambda *a: None)
    return _voice


@mcp.tool()
def get_state() -> dict:
    """Structured state: screen, elixir, hand, units (tile positions), tower health."""
    return cr().state().to_dict()


@mcp.tool(structured_output=False)
def look(grid: bool = False) -> list:
    """Screenshot of the game (grid=True overlays the 18x32 arena tile grid)."""
    from PIL import Image as PILImage

    g = cr()
    frame = g.frame()
    st = g.state(frame)
    pil = PILImage.open(io.BytesIO(g.screenshot_png(scale=SHOT_SCALE, grid=grid, img=frame))).convert("RGB")
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=85)
    return [Image(data=buf.getvalue(), format="jpeg"), f"State: {st.to_dict()}"]


@mcp.tool()
def start_coaching(deck: list[str] | None = None, verbosity: int = 2, speak: bool = True) -> dict:
    """Start the live coach in the background. deck: the player's 8 card names (lets it
    learn their art). verbosity 1 (mistakes) .. 3 (everything). speak=False logs only."""
    global _coach
    if _coach and _coach.running:
        _coach.stop()
    v = voice() if speak else Voice("none")
    _coach = Coach(cr(), v, deck, verbosity, log=lambda *a: None)
    _coach.start()
    return {"ok": True, "deck_unlearned": _coach.watcher.learner.unlearned()}


@mcp.tool()
def stop_coaching() -> dict:
    """Stop the live coach."""
    if _coach:
        _coach.stop()
    return {"ok": True}


@mcp.tool()
def coach_report(since_s: float | None = None) -> dict:
    """The player's moves and the coach's comments this battle (optionally the last since_s
    battle seconds), plus elixir and tower health."""
    if _coach is None:
        return {"running": False, "events": []}
    return _coach.report(since_s)


@mcp.tool()
def say(text: str) -> dict:
    """Speak a short coaching line to the player."""
    voice().say(text, priority=2)
    return {"ok": True}


@mcp.tool()
def coaching_guide() -> str:
    """The coach's knowledge base (COACHING.md): graded mechanics, strategy and rules."""
    return GUIDE.read_text(encoding="utf-8")


@mcp.tool()
def card_info(name: str) -> dict:
    """Cost, type, targets and roles of a card, plus tips and the researched `facts`:
    level-11 stats with 2026 patches, Deck Shop counters/synergies, what a spell kills and
    when it finishes a tower (grades and sources in `coaching_guide`)."""
    c = K.lookup(name)
    f = K.facts(name)
    if c is None and f is None:
        return {"found": False}
    out = {"found": True, "name": c.name if c else f["name"]}
    if c:
        out.update(cost=c.cost, kind=c.kind, targets=c.targets, flying=c.flying, roles=sorted(c.roles),
                   tips=K.tips(c.name))
    if f:
        out["facts"] = f
    return out


def main() -> None:
    mcp.run("stdio")

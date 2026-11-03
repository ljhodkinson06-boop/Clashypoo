"""Command line: python -m crharness <command> ...

  state                         print the structured game state as JSON
  shot [out.png] [--grid]       save a screenshot (optionally with the tile grid)
  play SLOT X Y | play SLOT LANDMARK
  label SLOT NAME COST KIND     teach the recogniser a card in hand (battle only)
  cards [--show out.png]        list labelled cards (--show: image of all samples, to audit)
  train                         start a Training Camp match
  home                          return to the home screen
  bot [--matches N] [--lane left|right] [--aggression 0..1] [--ladder]
                                play with the strategy engine (Training Camp by default)
  serve                         run the MCP server on stdio
  coach [--deck A,B,...] [--voice sapi|print|none] [--verbosity 1..3]
                                live voice coach (read-only: watches, never plays)
  coach-serve                   read-only coaching MCP server on stdio
"""

from __future__ import annotations

import json
import sys


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]

    if cmd == "serve":
        from .mcp_server import main as serve

        serve()
        return 0
    if cmd == "coach":
        from .coach import main as coach

        return coach(args)
    if cmd == "coach-serve":
        from .coach_mcp import main as coach_serve

        coach_serve()
        return 0
    if cmd == "bot":
        from .bot import main as bot

        return bot(args)

    from .game import ClashRoyale

    cr = ClashRoyale()
    if cmd == "state":
        print(json.dumps(cr.state().to_dict(), indent=2))
    elif cmd == "shot":
        out = next((a for a in args if not a.startswith("--")), "screenshot.png")
        with open(out, "wb") as f:
            f.write(cr.screenshot_png(scale=1, grid="--grid" in args))
        print(out)
    elif cmd == "play":
        slot = int(args[0])
        target = args[1] if len(args) == 2 else (float(args[1]), float(args[2]))
        print(json.dumps(cr.play_card(slot, target)))
    elif cmd == "label":
        slot = None if args[0] in ("next", "-1") else int(args[0])
        print(json.dumps(cr.label_card(slot, args[1], int(args[2]), args[3] if len(args) > 3 else None)))
    elif cmd == "cards":
        if "--show" in args:
            out = args[args.index("--show") + 1] if len(args) > args.index("--show") + 1 else "cards.png"
            cr.library.render(out)
            print(out)
        else:
            print(json.dumps(cr.library.summary(), indent=2))
    elif cmd == "train":
        print(json.dumps(cr.start_training_match().to_dict()))
    elif cmd == "home":
        print(json.dumps(cr.go_home().to_dict()))
    else:
        print(f"unknown command {cmd!r}\n{__doc__}")
        return 2
    return 0


def _entry() -> None:
    sys.exit(main(sys.argv[1:]))


if __name__ == "__main__":
    _entry()

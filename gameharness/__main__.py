"""Command line: python -m gameharness <command> [target] ...

  targets                               list windows, Android devices and saved profiles
  shot [out.png] [--grid]               save a view-scale screenshot of the target
  click X Y | press KEYS | type TEXT    one action, in view coordinates
  serve                                 run the MCP server on stdio

Target options (for shot/click/press/type, and to pre-connect serve):
  --profile NAME   --window TITLE   --exe NAME.exe   --android SERIAL   --mumu N   --package PKG
"""

from __future__ import annotations

import json
import os
import sys

TARGET_FLAGS = ("--profile", "--window", "--exe", "--android", "--mumu", "--package")


def split_args(args: list[str]) -> tuple[dict, list[str]]:
    opts, rest = {}, []
    it = iter(args)
    for a in it:
        if a in TARGET_FLAGS:
            opts[a[2:]] = next(it, None)
        else:
            rest.append(a)
    return opts, rest


def target_from(opts: dict) -> tuple[dict | None, str | None]:
    if opts.get("window") or opts.get("exe"):
        return {"type": "window", "title": opts.get("window"), "exe": opts.get("exe")}, opts.get("profile")
    if opts.get("android") or opts.get("mumu") is not None:
        t = {"type": "android", "serial": opts.get("android"), "instance": int(opts.get("mumu") or 0)}
        if opts.get("package"):
            t["package"] = opts["package"]
        return t, opts.get("profile")
    return None, opts.get("profile")


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    opts, args = split_args(argv[1:])
    target, profile = target_from(opts)

    if cmd == "targets":
        from .backends import list_targets
        from .profile import list_profiles

        t = list_targets()
        t["profiles"] = list_profiles()
        print(json.dumps(t, indent=2))
        return 0
    if cmd == "serve":
        if profile:
            os.environ["GH_PROFILE"] = profile
        if target:
            os.environ["GH_TARGET"] = json.dumps(target)
        from .mcp_server import main as serve

        serve()
        return 0

    from .harness import connect

    g = connect(target, profile)
    try:
        if cmd == "shot":
            out = next((a for a in args if not a.startswith("--")), "screenshot.png")
            g.look(grid="--grid" in args).save(out)
            print(out)
        elif cmd == "click":
            g.click(float(args[0]), float(args[1]))
        elif cmd == "press":
            g.press(args[0])
        elif cmd == "type":
            g.type_text(" ".join(args))
        else:
            print(f"unknown command {cmd!r}\n{__doc__}")
            return 2
    finally:
        g.close()
    return 0


def _entry() -> None:
    sys.exit(main(sys.argv[1:]))


if __name__ == "__main__":
    _entry()

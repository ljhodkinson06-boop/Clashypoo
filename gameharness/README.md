# gameharness — an agent harness for any game

Lets agents (LLMs over MCP, Python scripts) see and play **any game** in one of two places:

* **a Windows window**: any PC game or app, found by title or exe name;
* **an Android app**: on MuMuPlayer (fast nemu path, ~20 ms frames) or any emulator/phone on ADB.

Unlike `crharness`, it knows nothing about a specific game. It gives an agent eyes and hands,
and a per-game **profile** where the agent saves what it learns: notes, named keys, button
positions and image templates. The next session for that game starts from them.

## Quick start

```bash
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m gameharness targets                       # windows, devices, profiles
.venv\Scripts\python -m gameharness shot out.png --grid --exe "Stardew Valley.exe"
```

In Claude Code opened in this folder, the `game` MCP server is registered in `.mcp.json`. Ask
something like *"connect to the Stardew Valley window and start a new game"*.

## MCP tools

| group | tools |
|---|---|
| session | `list_targets`, `connect(profile \| window_title/exe \| android_serial/mumu_instance, package)`, `status` |
| seeing | `look(grid)`, `zoom(x, y, w, h)`, `find_image(name)` |
| acting | `click` (x/y or a saved `point`), `click_image`, `drag`, `hover`, `scroll`, `press("ctrl+s")`, `key_down`/`key_up`/`release_keys`, `type_text`, `mouse_move(dx, dy)` (camera), `launch_app` (Android) |
| timing | `sequence([...])` (several actions with no round trip between them), `wait`, `wait_for_change`, `wait_for_still`, `wait_for_image` |
| learning | `save_template`, `forget_template`, `remember_point`, `remember_key`, `set_notes` |

Coordinates are always pixels of the screenshot the agent was shown (longest side ≤ 1280 by
default). The harness maps them to the real window/device. Action tools return a fresh
screenshot unless `look_after=False`.

`sequence` is what makes real-time games playable at LLM speed:

```json
[{"down": "w"}, {"wait": 1.2}, {"press": "space"}, {"up": "w"}, {"click": [640, 360]}]
```

## Profiles

`profiles/<game>/profile.json` plus `profiles/<game>/templates/*.png`. They're created
automatically the first time an agent saves something for a game. With no `--profile`, a
connection picks up the saved profile for that exe or package name. You can also write one
by hand:

```json
{
  "name": "Stardew Valley",
  "target": {"type": "window", "exe": "Stardew Valley.exe"},
  "notes": "WASD moves, C uses the tool, X interacts. Goal: water every crop each morning.",
  "keys": {"use_tool": "c", "interact": "x", "inventory": "e"},
  "points": {"new_game": [0.31, 0.78]},
  "max_side": 1280
}
```

Then run `connect(profile="stardew-valley")`, or `python -m gameharness serve --profile stardew-valley`
to connect at startup. Points are stored as fractions of the frame, and templates are rescaled
if the window size changes.

## Python API

```python
from gameharness import connect

g = connect({"type": "window", "exe": "Stardew Valley.exe"})
g.look(grid=True).save("view.png")
g.run([{"down": "d"}, {"wait": 0.8}, {"up": "d"}, {"press": "c"}])
if hits := g.find("ok_button"):
    g.click(hits[0]["x"], hits[0]["y"])
```

Target dicts: `{"type": "window", "title": ..., "exe": ..., "hwnd": ..., "capture": "auto|printwindow|screen"}`,
`{"type": "android", "serial": ..., "package": ...}`, `{"type": "mumu", "instance": 0, "package": ...}`.

## Things worth knowing

* **Use windowed or borderless mode.** Exclusive fullscreen usually captures black.
  Capture tries `PrintWindow` first, which works while the window is covered, then falls
  back to copying the window's area off the screen, which needs it visible.
* **Input takes focus.** Keyboard and mouse go through `SendInput`, like real hardware, so
  the game window comes to the front before each action. Don't use the PC while an agent
  plays. Keys are sent as scan codes, which DirectInput and raw-input games read.
* **Elevated games** (run as administrator) ignore input from a non-elevated harness.
  Run the harness elevated too.
* **Relative mouse** (`mouse_move`) is raw counts. How far that turns the camera depends on
  the game's sensitivity, so have the agent calibrate once and note it in the profile.
* **Android** has no hover, right-click, held keys or chords. `scroll` is a swipe.
  `GH_PROFILES` moves the profiles folder. The `CR_*` variables in the main README pick the
  emulator.
* **Play fair.** Use it for single-player games, your own games and test builds, and
  offline modes. Automating online multiplayer games, especially ones with anti-cheat
  (BattlEye, EAC, Vanguard), breaks their terms, can get the account banned, and spoils the
  game for other people. The harness makes no attempt to hide from anti-cheat.

## Layout

```
gameharness/
  keys.py              key names -> Windows VK / scan codes, Android KEYCODE_*
  backends/base.py     the Backend interface
  backends/window.py   Windows: window lookup, GDI capture, SendInput
  backends/android.py  Android: wraps crharness.device (MuMu nemu or plain ADB)
  harness.py           GameHarness: view scaling, grid/zoom, sequences, waits, templates
  profile.py           per-game profiles
  mcp_server.py        MCP tools
tests/test_gameharness.py
```

# crharness — Clash Royale agent harness for MuMuPlayer

A Python harness that lets agents (LLMs over MCP, scripts, RL loops) see and play
Clash Royale running in MuMuPlayer on Windows.

> For any other game (a Windows window or any Android app), see
> [gameharness/README.md](gameharness/README.md).

* **Perception**: ~20 ms screenshots through MuMu's own `external_renderer_ipc.dll`
  (ADB `screencap` fallback, ~450 ms), plus pixel readers for screen type, elixir
  (with fraction), hand slots, the selected card, and end-of-battle crowns.
* **Action**: card deployment by drag-and-drop onto an 18×32 tile grid, verified by
  watching elixir drop (~0.25 s per play), plus raw tap, swipe and back.
* **Card recognition**: learned on the fly. Label each deck card once and it's
  recognised from then on, even when greyed out.
* **Interfaces**: an MCP server (`clash-royale`), a Python API (`ClashRoyale`), a
  CLI, and an example rule-based bot.

Calibrated on a 900×1600 portrait instance (MuMu's default for this game). Other
16:9 resolutions are scaled automatically.

## Setup

```bash
# from D:\Claude Pookie
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
```

MuMuPlayer must be running with Clash Royale installed. The harness finds MuMu's
`adb.exe`, the instance's ADB port (via `MuMuManager.exe`) and the capture DLL
automatically. Overrides:

| env var | meaning |
|---|---|
| `CR_MUMU_ROOT` | MuMu install folder (default `C:\Program Files\Netease\MuMuPlayer`) |
| `CR_ADB` / `CR_SERIAL` | adb executable / device serial (e.g. `127.0.0.1:16384`) |
| `CR_BACKEND` | `nemu` (fast, default when available) or `adb` |
| `CR_SHOT_SCALE` | MCP screenshot scale (default `0.5` → 450×800) |
| `CR_ALLOW_LADDER` | `1` lets agents start real Trophy Road matches (off by default) |

## Using it from Claude Code (MCP)

`.mcp.json` in this folder registers the server, so a Claude Code session opened here
gets the tools automatically. Try asking it to *"start a training match and play it"*.

| tool | what it does |
|---|---|
| `get_state` | screen, elixir, hand (name/cost/kind/playable/empty), next card, selected slot, crowns |
| `look(grid)` | screenshot (+ optional labelled tile grid) and state |
| `play_card(slot, x, y \| landmark)` | drag a hand card onto a tile; verifies elixir was spent |
| `wait(seconds)`, `wait_for_elixir(amount)` | pacing |
| `tap`, `swipe`, `press_back` | raw input in the `look` screenshot's pixel frame |
| `start_training_match`, `start_ladder_match`, `finish_battle`, `go_home` | navigation |
| `label_card`, `list_cards`, `forget_card` | card recognition library (`data/cards.json`) |

The server's instructions explain the coordinate system to the model. In short:
x runs 0→18 left to right, y runs 0→32 from **your** back wall to the enemy's, and
rows 0–14 are your side. Landmarks include `left_bridge`, `right_bridge`,
`enemy_left_princess`, `enemy_right_princess`, `enemy_king` and `own_king`.

## Python API

```python
from crharness import ClashRoyale

cr = ClashRoyale()
cr.start_training_match()
cr.label_card(0, "Mini P.E.K.K.A", 4, "troop")   # once per card, during a battle
while (st := cr.state()).screen == "battle":
    if st.elixir >= 7:
        cr.play_card(0, "left_bridge")
print(cr.finish_battle().crowns)
```

`play_card` returns `{"ok", "reason", "elixir_before", "elixir_after", ...}`.

## CLI

```bash
python -m crharness state
python -m crharness shot out.png --grid
python -m crharness train
python -m crharness play 2 9 8
python -m crharness label 0 "Mini P.E.K.K.A" 4 troop
python -m crharness bot --matches 3          # training camp; --ladder for real matches
python -m crharness serve                    # MCP over stdio
```

## Voice coach (you play, it talks)

```bash
python -m crharness coach --deck "Hog Rider,Musketeer,Cannon,Fireball,The Log,Ice Spirit,Skeletons,Ice Golem"
python -m crharness coach --voice print --verbosity 3      # console only, every comment
```

The coach watches the emulator **read-only** (the device refuses every input call) and
speaks a short verdict on each card you place: "Mini P.E.K.K.A into a swarm gets
surrounded", "Good punish in the other lane", "Great Fireball value", "You're leaking
elixir", plus a summary after the battle. It never plays, reads game memory or network
traffic, and only comments on moves already made, like a friend watching. What it knows,
where each fact came from and how reliable it is: [COACHING.md](COACHING.md).

* **Seeing your plays:** a hand slot empties, then elixir drops (cost), and the game's
  magenta "-N" bubble over the drop gives the tile (tracked as it rises, read ~1 s after).
  Measured against the bot's own plays in Training Camp: 28/29 plays caught, costs right,
  median landing error 0.7 tiles, right lane 23/24.
* **Naming your cards:** labelled cards are recognised; with `--deck` the coach learns
  the rest itself from each play's cost. Unknown cards are judged by cost only.
* **Voice:** natural neural voices by default (`--voice-name andrew|ava|emma|brian|ryan...`,
  via `edge-tts`; each new line goes to Microsoft's online speech service, and every line the
  coach can say for your deck is voiced at startup and cached in `runs/voice_cache`).
  `--voice sapi` uses Windows' offline voices. Stale lines are dropped.
* **Logs:** every battle's moves and comments go to `runs/coach/*.jsonl`.
* **MCP:** the `cr-coach` server (`python -m crharness coach-serve`) gives an agent the
  same eyes with no input tools: `look`, `start_coaching`, `coach_report`, `say`,
  `coaching_guide`, `card_info` (level-11 stats with every 2026 patch, counters, synergies,
  what each spell kills and when it finishes a tower: `data/knowledge/cards.json`, rebuilt
  by the scripts in [research/](research/README.md)).

## Things worth knowing

* **Dragging, not tapping.** Tapping a card selects it, and nothing in the game
  deselects it except deploying. A later tap on the arena then plays it.
  `play_card` drags instead, so a bad drop costs nothing. `state.selected_slot`
  flags a card left selected by a raw `tap`.
* **Illegal drops snap.** A troop dropped on the enemy side lands at the nearest
  legal tile (usually the bridge) instead of being rejected.
* **The bottom-left ✕ in Training Camp means "leave match"** (it's the emote button
  in online battles). The harness never taps it.
* **Training Camp vs ladder.** Training is free and safe to iterate on. Ladder
  matches cost or earn trophies, so they're disabled for MCP agents unless
  `CR_ALLOW_LADDER=1`.
* Automating play may breach Supercell's Terms of Service and could put the account at
  risk; use an account you're prepared to lose.

## Layout

```
crharness/
  device.py      MuMu discovery, nemu DLL capture/touch, ADB fallback
  layout.py      calibrated screen geometry and tile grid
  vision.py      screen classifier, elixir/hand/selection/crown readers
  cards.py       learned card library (thumbnail NCC matching)
  game.py        ClashRoyale high-level API
  mcp_server.py  MCP tools for LLM agents
  bot.py         example rule-based bot
  coach.py       read-only voice coach (watcher.py sees plays, judge.py grades them, voice.py speaks)
data/knowledge/  researched card facts (see COACHING.md for sources and grades)
research/        scrapers that rebuild data/knowledge after a balance update
tests/           vision tests against real screenshots in tests/fixtures
```

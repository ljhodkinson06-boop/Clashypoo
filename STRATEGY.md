# Clash Royale strategy for agents

What the harness's strategy engine (`crharness/strategy.py`) does, and why. It is also
written for LLM agents: the MCP tool `strategy_guide` returns this file.

## 1. Why an engine, and how an agent should use it

Clash Royale is real time. A Hog Rider reaches a tower about four seconds after it
crosses the bridge, and elixir regenerates every 2.8 s (1.4 s in double elixir). An LLM
that screenshots, thinks and acts takes 7 to 40 seconds per card. That figure was
measured by [claude-royale](https://github.com/houseworthe/claude-royale), whose Haiku
agents beat Sonnet and Opus *because* they were faster, and which ran three agents in
parallel just to play a card every 2-3 s.

So the harness splits the work:

* **The engine** handles real-time play: perception at ~10 Hz, defence, counter-pushes,
  spells and elixir. It decides in milliseconds.
* **The agent** handles strategy between calls: `autoplay(seconds, lane, aggression)`,
  reading the returned plays and tower health, and adjusting. It can call `suggest_move`
  to see what the engine would do, and `look` for anything the structured state misses.

## 2. Fundamentals

| Concept | What matters |
|---|---|
| Elixir | Starts at 5, max 10. ~1 per 2.8 s; double elixir in the last 60 s of regulation and in overtime, triple late in overtime. **Elixir at 10 is wasted regeneration.** |
| Elixir trade | Answer a 5-elixir push with 3 elixir and you are 2 ahead. Positive trades win games far more than flashy pushes. |
| Cycle | Hand of 4 plus a queue of 4. The card you play goes to the back, and the card that refills a slot is the one played four plays earlier. Cheap cards cycle back to your win condition. |
| Towers | Princess towers (range ~7.5 tiles) cover the area in front of them. Fight there so the tower helps. A downed tower opens a *pocket* for deploying on their side. |
| Win condition | The card that actually takes towers (Hog Rider, Giant, Balloon, Minion Giant, Goblin Barrel...). Everything else exists to protect it or to defend. |

## 3. Defence first

1. **Defend the lane that's threatened.** If a tower is under attack, answer it there.
   Never start a push in the other lane while troops are hitting a tower.
2. **Pull with buildings, early.** Building-targeters (Giant, Hog Rider, Balloon, Ram)
   walk to the nearest building. A building 4-5 tiles from the river and ~1-2 tiles from
   the centre drags them across, into range of both princess towers and the king. It
   only works if placed *before* they cross or lock on. The engine places one as soon as
   a big unit comes within 23 rows.
3. **The right tool:**
   * **Tanks:** high single-target damage (Mini P.E.K.K.A, P.E.K.K.A, Inferno). Never use these on swarms; they get surrounded.
   * **Groups of ground troops:** melee splash on top of them (Valkyrie, Dark Prince), or ranged splash from *behind* the fight (Wizard, Bomber).
   * **Swarms:** a small spell (Log, Zap, Arrows) or splash.
   * **Air:** only air-capable cards help (ranged troops, spawners like Goblin Hut and Furnace, towers). Ground melee can't touch a Balloon.
   * **A single heavy hitter at the tower:** a 1-2 elixir distraction (Skeletons).
4. **Don't overpay.** Never spend 3+ elixir on a lone 1-2 elixir unit (the tower kills
   it). Once you've committed about the push's value, stop adding. If your troops
   already outnumber a small threat, let them finish it.
5. **Fragile ranged troops never defend alone** in a lane whose tower has fallen.

## 4. Offence

1. **Counter-push.** After a good defence your surviving troops walk up the lane while
   the opponent is low on elixir. That's the cheapest push you'll get: put the win
   condition in front of them at the bridge.
2. **Build pushes behind a tank.** Tank or win condition first, damage and splash behind
   it. Support troops alone at the bridge just feed the opponent elixir.
3. **Lane choice:** the weaker enemy tower. A tower at 30% or less is worth pushing at
   lower elixir. Once a tower falls, deploy in the pocket and go for the king.
4. **Into a defensive building,** lead with high damage (Mini P.E.K.K.A) to break it.
5. **When the push is already hitting the tower, wait.** Adding more cards to a
   winning push is overcommitting, unless the tower is about to fall.
6. **Spells:** a big spell (Lightning, Fireball, Poison) on 2+ support troops clumped at
   their tower, or on 3+ units anywhere. Finish a tower with Lightning-class spells at
   ≤8% (~400 HP); the Log does ~1%. Spells are for value, never for "something".

## 5. Elixir and tempo

| Situation | Rule |
|---|---|
| Match start | **First card within ~4 s** (a spawner in the middle or a cheap troop behind the tower). Waiting for the opponent just caps your elixir. |
| Single elixir | Keep ~4 in reserve after offensive plays. A win-condition push from 7. |
| Double/triple | Keep ~2. Spend from 9 (double) or 8.5 (triple). Pushes from 6. |
| At 10 | Play something now. Leaked elixir loses games. |
| Overtime | More aggressive pushes; chip with spells if you're not ahead. |
| Last 30 s of regulation, not ahead | Spell the weakest enemy tower when you can afford it plus defence. |

## 6. Common matchups

| Opponent | Answer |
|---|---|
| Giant / Golem beatdown | Middle building, tank killer on the tank, ranged support behind; then counter-push the other lane while they're low. |
| Hog Rider / Battle Ram | Building placed before it crosses; tank killer or cheap swarm on it. |
| Balloon / Lava Hound | Air-capable damage only. A middle building pulls the Balloon off the tower. |
| Swarms | Small spell or splash; no single-target troops. |
| Split push | Defend each lane reactively, counter-push ONE lane. |
| Spawner spam | Defend efficiently, out-push them in double elixir. |

Card-by-card notes live in `crharness/knowledge.py` (`CARD_TIPS`, `MATCHUPS`).

## 7. How the engine decides

Each tick (about 8 per second) it reads the state and tries these steps in order. The
first that returns a play wins:

1. **Defend.** Cluster enemies into groups (3-tile linkage). Each group gets a value
   (big unit 5.5, medium 3, small 1.2), an air flag and an urgency (past row 9.5). Every
   card in hand is scored for that group by role (`knowledge.py`), minus cost and minus
   overpaying for the threat. If the best answer is about a second away, wait for it;
   otherwise play the best affordable one.
2. **Opener.** No card played yet after 4 s.
3. **Finish towers.** A tower at ≤8%, or late-game chip.
4. **Value spell.** Clumps on their side, preferably at a tower.
5. **Support.** Put the win condition in front of survivors, or back up our own fresh push.
6. **Push.** Win-condition card at 7 elixir (6 in double), anything sensible at 9.3.
7. **Leak.** Cheapest sensible card at 9.6 (9.0 in double, 8.5 in triple).

Everything numeric is in `Params` (and `aggression`, `lane` via `autoplay`).

### What it sees (and doesn't)

* **Enemies and allies:** from their level badges and health bars (crimson or blue).
  Positions are accurate to about a tile. Size comes from background subtraction
  (Giant/Balloon ~0.95, Knight ~0.5, Skeletons < 0.2).
* **Flyers:** a detached shadow, or crossing the river away from a bridge, remembered
  for 4 s. Unconfirmed big units are treated as possibly air.
* **Tower health:** the printed number is read exactly; the bar is a fallback. A tower
  counts as destroyed only after its badge has been gone for 1.5 s.
* **Your hand:** learned card thumbnails. Evolution cards have a second look once
  charged; label both. Deck-cycle inference fills in greyed cards.
* **Not seen:** enemy card names, enemy elixir and the king towers' health.

## 8. Testing

* `tests/test_scenarios.py` replays 21 expert-labelled situations from claude-royale's
  eval set (transcribed into what the vision layer reports). The engine agrees on 18;
  the 3 differences are documented judgement calls.
* `python -m crharness bot --matches N` plays Training Camp and appends each result to
  `runs/matches.jsonl`.

## 9. Lessons borrowed from claude-royale

From Ethan Houseworth's [claude-royale](https://github.com/houseworthe/claude-royale)
(MIT), an LLM-agent harness on BlueStacks that reached ~1800 trophies:

* **Latency:** speed beats deliberation. Their 7 s loop is why this harness keeps the
  loop inside the engine.
* **Opening and leaking:** open within seconds, and never sit at 10 elixir. This was
  their #1 cause of losses.
* **Elixir reserves:** keep ~4 in single elixir and ~2 in double.
* **Building placement:** pull buildings belong 4 tiles from the river near the centre,
  placed before the attacker crosses, closer to your own towers and never forward.
* **Cards:** never Mini P.E.K.K.A into swarms. Support troops never go alone. Valkyrie
  drops on top of groups; Wizard and other ranged troops stay back.
* **Counter-push and patience:** counter-push right after defending. Don't overcommit
  to a push that's already winning.
* **The result screen** shows "WINNER!" for the winner's side even when that's the
  opponent. Read the crowns (this harness counts them per row).

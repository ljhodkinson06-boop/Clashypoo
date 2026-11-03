# Clash Royale coaching knowledge

What the coach (`python -m crharness coach`) knows, how sure we are of each piece, and
which rule in `crharness/judge.py` acts on it. Researched 3 November 2026, against the
**19 October 2026** balance state (Supercell announced no changes for the November
season). Per-card numbers live in [`data/knowledge/cards.json`](data/knowledge/cards.json)
(served by the `card_info` MCP tool); this file holds the reasoning. Re-run
[`research/`](research/README.md) and re-check §6 after every balance update.

## Grading

| Grade | Meaning |
|---|---|
| **A** | Primary source: Supercell release notes, or a number computed only from grade-A inputs. |
| **B** | Strong consensus or a well-maintained reference: the fandom wiki (it lags patches, so every 2026 change was re-applied from the official notes), Deck Shop, several guides agreeing, standard pro play. |
| **C** | One source, a small sample, or dated (e.g. pro stats from before the June/August changes). A default, not law. |
| **D** | Volatile or low quality (tier lists, SEO sites). Kept so it isn't mistaken for B. |

`J-*` tags mark the judge rule that acts on a fact. A rule only speaks when its evidence
is visible on screen (see *Limits* at the end).

## 0. Sources

| Source | What it gave | Grade | Notes |
|---|---|---|---|
| Supercell balance notes, Jan-Oct 2026 (10 posts incl. "Final August" 26 Aug) | Every 2026 stat change, applied in date order | A | September post returns 404; its items come from a digest (B), marked `sep*` |
| [Clash Royale fandom wiki](https://clashroyale.fandom.com) (127 card pages via its API) | Level-11 stats, mechanics, placement notes | B | Stale on 32 cards vs the official notes; the newer number wins, the old one is kept as `stale_wiki` |
| [Deck Shop](https://www.deckshop.pro) (123 cards) | Win rate, deck roles, counters (strong/partial), synergies | B | One curated site; its win rates are site-wide, not pro |
| [Liquipedia](https://liquipedia.net/clashroyale) CRL 2026 | Season 1-2 card statistics; Last Chance Qualifier (5-6 Sep) decks + results | A for who played what; C for what it means | S3-S5 statistic tables are still empty |
| Pro interviews and guides (Red Bull, TrophyCoach, Clash Coach) | Principles, a few placements | B-C | Cited where used |
| [claude-royale](https://github.com/houseworthe/claude-royale) match notes (MIT) | Card tips in `knowledge.py` | C | An LLM agent's learnings at ~1800 trophies |

**Not reachable this session:** YouTube transcripts (empty), RoyaleAPI (Cloudflare check),
Reddit (blocked). These hold most current pro commentary; nothing here relies on them.

## 1. Mechanics (what the coach treats as ground truth)

| Fact | Grade | Source |
|---|---|---|
| Battles start at 5 elixir, max 10. One elixir per **2.8 s**; **1.4 s** in double; **~0.9 s** in triple. | A | [Wiki: Elixir](https://clashroyale.fandom.com/wiki/Elixir) |
| Double elixir after **2:00 played** (last minute of regulation) and through overtime's first minute; **triple** after **4:00 played**. | A | Wiki: Elixir, history |
| At 10 elixir regeneration stops ("leaking"). Fine **only** while the opponent is also at 10. | A/B | Wiki; [Deck Shop glossary](https://www.deckshop.pro/guide/glossary) |
| Hand 4 + queue 4: a played card comes back after **four** other plays. | A | Wiki; harness observation |
| Princess tower (level 11): **3052 HP**, **109** damage every **0.8 s**, range **7.5**, hits air and ground. King tower: range **7**, **1.0 s**. Tower troops (Cannoneer, Dagger Duchess, Royal Chef) change these; the coach assumes Tower Princess (89 of 90 LCQ decks used her). | A/B | Wiki: Princess Towers, King's Tower; Liquipedia LCQ |
| The King tower fires only once **damaged** or a princess tower falls; activation takes **4 s**. | A | Wiki: King's Tower |
| Spells deal reduced **crown-tower damage** (fixed numbers since **1 June 2026**, see §5). | A | June 2026 notes |
| Destroying a princess tower opens that lane's pocket for deploying on the enemy side. | A | Wiki |
| Deck: 8 cards with special slots (one Evolution, one Hero, one wildcard). | C | Third-party guides; no official doc found |
| Hero and Champion abilities are **single-use** per deployment (Boss Bandit excepted) since **26 Aug 2026**. | A | [Final August notes](https://supercell.com/en/games/clashroyale/blog/release-notes/) |

## 2. Elixir and tempo

1. **Positive trades win games.** Answer a push with less elixir than it cost (Log on
   Goblin Gang +1, Arrows on Minion Horde +2). **B**. *J-TRADE, J-OVERCOMMIT*
2. **Some negative trades are right:** the defender survives to counter-push, it cycles
   you back to a key card, or a spell also chips the tower. **B**. The coach never calls
   a trade bad while your defenders are still alive and walking forward.
3. **Don't leak.** At 10 with nothing to attack with, drop a cheap card in the back, not an
   expensive one (the other lane gets rushed). **B**. *J-LEAK*
4. **Single elixir: be patient.** Let the opponent commit first ("always wait 'til they
   make a push before you push": Oxalate, CRL,
   [Red Bull](https://www.redbull.com/us-en/clash-royale-league-player-interviews)). **B**. *J-OPENER*
5. **Never sit at 0 in single elixir** without a reason; triple elixir is the exception. **B**.
6. **Double/triple:** refill is fast, so pressure more and use the opposite lane. **B**.
7. **Abilities are single-use now:** once a Hero or Champion has used its ability it is a
   normal troop. Spell or kill it *after* the ability is spent. **A** (rule) / **B** (advice).
8. **Pro decks are cheap.** Median average cost at the September LCQ was **3.4** elixir
   (range 2.4-4.4, 74 unique decks). **A** (data). Heavy decks have to win on trades, not
   tempo.

## 3. Defence

1. **Defend in the middle and early.** Building-targeters (Hog, Giant, Battle Ram, Balloon,
   Royal Hogs, Goblin Giant, Minion Giant, Royal Giant) walk to the nearest building. A
   building placed **before they lock on** drags them to the centre where both towers
   shoot. **B**. *J-PULL*
2. **Answer by job** (**B**, every major guide): tanks with high single-target DPS;
   swarms with a small spell or splash, **never** a single-target melee card (*J-SWARM*);
   air with air-targeting cards **or a kite** (see 6); ranged defenders **behind** the
   fight, in tower range (*J-RANGED*).
3. **Stop adding once a push is handled.** Throwing more at a push you've answered (or
   can't stop) is the classic overcommit; if it can't be stopped, take the damage and hit
   the other lane. **B**. *J-OVERCOMMIT*
4. **Keep defenders out of a spell that also reaches your tower**, or one Fireball/Poison
   kills them and chips the tower. **B**.
5. **Kite.** A building-targeting or slow troop placed ~4 tiles from the river, one tile
   into the *other* lane, drags melee attackers (Valkyrie, Mini P.E.K.K.A) across, giving
   both towers time to shoot. **B** (wiki, several cards).
6. **Ground cards can answer air by kiting it.** Troop-targeting air units (Bats, Minions,
   Baby Dragon, Mega Minion, E-Dragon) go for the nearest troop or building, so a cheap
   ground card or a building dropped *away* from them, toward the centre, drags them across
   while both princess towers shoot. Often cheaper than spending an air defender. It
   fails against building-targeting air (Balloon, Lava Hound, Minion Giant), which ignores
   troops, and a ground card dropped *right under* the air units just stands there being
   hit. **B** (standard play; raised by the player in review, 3 Nov 2026). *J-AIR* only
   speaks in the second case.

### Placement handbook (tile counts on your side; "from the river" = rows below it)

All grade **B** (fandom wiki placement notes, consistent across several card pages)
unless marked.

| Situation | Placement | Why |
|---|---|---|
| Cannon/Tesla vs Hog, Giant, Royal Hogs, Balloon (not Battle Ram) | **4 from the river, 3 from your princess tower** toward the centre | Pulls them to the middle where both towers hit. Matches the harness pull spot (6.5, 11). Also TrophyCoach (C). |
| Same, vs an edge-lane Hog / Prince / Ram Rider / Dark Prince | **4 from the river, 2 from the tower** | An edge drop otherwise slips past |
| Tesla, vs support troops too | **3 from the river** in the middle | Support troops lock on too; 4 from the river pulls only building-targeters |
| Building safe from a Fireball that also hits your tower | **3 from the river, 4 from the tower** (Tesla: 3 and 3) | Out of one spell radius |
| Golden Knight pull | **3 from the river, 2 from the tower**; defenders no more than 5 tiles from the river | His dash (5 tiles, Oct 2026) can't reach the tower |
| Bomb Tower vs Mega Knight | **4 from the river, 2 from the tower** | Drags him into the second tower's range |
| Tombstone vs building-targeters | **4 from the river**, staggered toward the weaker tower; one tile higher vs edge Hog | Not behind the towers, unlike other spawners |
| Tombstone baiting a Mega Knight onto your King | Right in front of the King on his side ("7-2") | Activates the King (§3.6) |
| X-Bow on offence | **1 tile from the river**, in front of the tower (at most 1 tile sideways) | Max reach onto their tower; 3 from the river gets sniped by 6-range troops |
| Royal Giant | **1 tile below** bridge-centre | Out of the King's range while deploying |
| Royal Hogs | **1 tile off centre** splits them 3/1 between lanes | Split push |
| Musketeer | Centre, slightly in the other lane | 6-tile range forces melee to walk to her and sets up the other lane |
| Skeletons vs a single ranged troop | On top of it | Removes its range advantage |
| Skeletons vs a melee troop | In the centre | Makes it walk while the tower hits it |
| Valkyrie vs Goblin Barrel | One tile up from the tower's bottom-outer corner | Catches two Goblins in one swing |

### King tower activation playbook

An active King is a third shooter for the rest of the game. That makes it the biggest single
defensive edge after a tower lead. **B** (wiki, many card pages).

* **Do it:** Tornado an enemy Hog/Miner/E-Wiz toward the King; a Log or Giant Snowball on a
  Miner placed on the tower corner nearest the King; Fisherman placed in front of the King
  slightly in the other lane (hooks into King range); a cheap unit between a Magic
  Archer/Firecracker/Bowler and the King, so its piercing shot clips the King.
* **Don't give it away:** never let your area spells (Arrows, Fireball, Zap, Snowball,
  Earthquake, Tornado) touch their King before a princess tower falls. It makes your
  Goblin Barrel, Graveyard, Wall Breakers and Miner far weaker. **A/B**. *J-KING*
  (not live yet: the King's state isn't read).
* Decks built on Graveyard, Goblin Barrel or Wall Breakers should avoid lone Electro Spirit,
  Magic Archer and Firecracker plays near their King.

## 4. Offence

1. **Counter-push.** Surviving defenders plus a win condition while they're low is the
   cheapest push in the game. **B**. *J-COUNTER*
2. **Punish the opposite lane** when they drop a tank in the back (Golem 8, Lava Hound 7,
   Electro Giant 7, Giant 5). **B**. *J-PUNISH*
3. **Tank or win condition first, support behind.** Support alone at the bridge just feeds
   the tower. **B**. *J-NAKED*
4. **Cycle around their counter.** When their answer to your win condition was just
   played, it's four plays away: that's your window. **B**.
5. **Bait.** Several cards sharing one counter (Log bait: Goblin Barrel, Princess, Goblin
   Gang); make them spend it, then play the card it was for. **B**.
6. **Don't add to a push that's already hitting the tower** unless the tower is about to fall. **B**.
7. **Goblin Barrel aim:** tower centre splits the Goblins round the tower; one tile to the
   side dodges a centred Barbarian Barrel but dies to a Log; "tricky barrel" 3 tiles past
   the tower looks like a centre barrel. Outer corner avoids a Tornado-to-King. **B**.
8. **Miner aim:** tower centre or the inner front corner to rush damage; avoid the corner
   nearest the King against Log/Snowball/Tornado decks. **B**.

## 5. Spells

1. **Spells are for value:** two or more troops, troops plus the tower, or finishing a
   tower. **B**. *J-SPELL*
2. **Value includes what's left afterwards.** A cast that removes the answer you need next
   is expensive even if it hit things
   ([Clash Coach](https://clash-coach.com/matchup-guides/clash-royale-spell-cycle-discipline/)). **C**.
3. **Two spells is the pro norm.** At the September LCQ almost every deck carried a small
   spell (Log, Barbarian Barrel, Arrows, Zap, Snowball) plus a big one (Fireball, Poison,
   Lightning, Earthquake). Top pairs: Barbarian Barrel + Fireball (14 of 90 decks),
   Snowball + Poison (11), Fireball + Log (7). **A** (data).

### What each spell kills at equal level (level 11)

Computed from patched HP and damage: **A** where both numbers are from 2026 notes, else
**B**. Ignores shields, death spawns and evolutions. Ground-only spells skip air units.

| Spell (damage) | Kills | Just survives (HP) |
|---|---|---|
| The Log (268, ground) | Skeletons, Skeleton Army, Goblins, Spear Goblins, Guards, Dart Goblin, Princess, all spirits | Archers, Bomber, Firecracker (304), Wall Breakers (330) |
| Barbarian Barrel (215, ground) | Skeletons, Goblins, Spear Goblins, Guards, all spirits | Dart Goblin, Princess (261); Wall Breakers (302, since Oct) |
| Zap (192) / Giant Snowball (179) | Skeletons, Skeleton Army, Bats, Spear Goblins, Guards | **All spirits (215, since Aug)**, Goblins (202), Minions (230) |
| Arrows (366, 3 waves) | Everything above + Minions, Minion Horde, Archers, Bomber, Firecracker, Princess, Wall Breakers | - |
| Earthquake (252 over 3 s, ground) | Spirits, Goblins, Skeletons, Guards | Archers, Bomber, Firecracker (304) |
| Fireball (688) | Arrows' list + Ice Wizard, Magic Archer, Zappies, Flying Machine, Royal Recruits, Skeleton Dragons | **Musketeer (721)**, Barbarians (716), Battle Ram (716), E-Wiz (714), Mega Minion, Royal Hogs (837), Wizard (832), Witch (839) |
| Poison (736 over 8 s) | Fireball's list + Barbarians, Battle Ram, E-Wiz, Musketeer | Royal Hogs, Mega Minion, Wizard, Witch (832-839), Three Musketeers (906) |
| Lightning (1057, 3 targets) | Poison's list + Wizard, Witch, Royal Hogs, Mega Minion, Three Musketeers, Bandit, Hunter, Fisherman, Berserker, E-Dragon, Archer Queen | Baby Dragon, Dark Prince, Miner, Executioner, Ice Golem (1150-1315) |
| Rocket (1484) | + Baby Dragon, Dark Prince, Miner, Mini P.E.K.K.A, Executioner, Sparky | Hog Rider (1697), Balloon (1679), Knight, Ram Rider, Golden Knight |
| Void (5 elixir since Aug): 1 target 2088, 2-4 targets 921 each | Almost any single non-tank; vs 2-4 targets like Lightning minus | Goblin Machine, Goblinstein, Mighty Miner, Monk |

**Spell + one tower shot (109)** kills: Fireball → Musketeer, Barbarians, Battle Ram,
E-Wiz; Poison → Wizard, Witch, Mega Minion, Royal Hogs; Log → Archers, Bomber,
Firecracker, Wall Breakers; Zap → all spirits, Goblins, Minions, Minion Horde, Princess.

### Finishing a tower (crown-tower damage since 1 June 2026, princess tower 3052 HP)

| Spell | Tower damage | Finishes a tower at or below |
|---|---|---|
| Rocket | 342 | 11% |
| Lightning | 265 | 8.7% |
| Poison | 168 | 5.5% |
| Fireball | 159 | 5.2% |
| Earthquake | 147 | 4.8% |
| Arrows | 75 | 2.5% |
| Vines | 70 | 2.3% |
| Zap | 48 | 1.6% |
| Giant Snowball / Rage | 45 | 1.5% |
| Freeze | 37 | 1.2% |
| The Log | 35 | 1.1% |

Grade **A** (official numbers; Fireball 159 is from September via a digest, **B**). Since
June, spells chip far less, so "spell cycling" a tower down is slow. *J-FINISH*

### Tower shots to kill (Tower Princess, 109 per 0.8 s)

1 shot: Skeletons, Bats, Guards (per unit), Skeleton Army. 2: Spirits, Goblins, Spear
Goblins. 3: Minions, Archers, Bomber, Firecracker, Dart Goblin, Princess. 7-8:
Musketeer, Wizard, Witch, E-Wiz, Battle Ram. 16: Hog Rider, Balloon (~13 s of fire). 30+:
Royal Giant, Giant, P.E.K.K.A, Mega Knight, Electro Giant. **A/B** (computed).

## 6. 2026 balance timeline (what changed under the old guides)

Grade **A** (official notes) unless marked. Full per-card lists are in `cards.json`
(`patches`, `stale_wiki`).

| Date | Highlights |
|---|---|
| 12 Jan | Mini P.E.K.K.A 1390 HP; Dart Goblin 151; Giant Skeleton hit speed 1.3; Graveyard 14 skeletons; Boss Bandit 245; Little Prince 104 |
| 2 Mar | Barbarians 691 HP/1.4 s; Royal Giant 1.8 s; E-Dragon 998; Executioner 179; Vines deploy 0.9 s |
| 4 May | Dark Prince 1.4 s; E-Giant 1.8 s; Spirit Empress 1121 HP; Skeleton Dragons 151 |
| **1 Jun** | **Fixed crown-tower damage for every spell** (Rocket 342, Lightning 265, Fireball 172, Poison 168, EQ 147, Arrows 75, Zap 48, Log 35...); Graveyard 12 skeletons; Tesla 25 s life; Furnace range 5.5; Goblin Giant 3110 |
| 6 Jul | P.E.K.K.A 842; Baby Dragon 168; E-Giant 3952 HP; Ram Rider 1766 HP; Miner 39 to towers |
| **4 Aug** | **Spirits 215 HP** (Zap/Snowball no longer kill them); Void **5 elixir**; Battle Healer reworked; Mortar 4.7 s; X-Bow 0.4 s/58; Goblin Machine 2265 HP |
| **26 Aug** | **Abilities single-use** (Boss Bandit excepted); Archer Queen 232; E-Giant 184; Goblinstein 2240 HP; Void 1.0 s |
| Sep | Fireball tower damage 159; Minion Giant 168 (**B**, digest only) |
| 6 Oct | Three Musketeers 906; Wall Breakers 302; Ram Rider 271; Royal Ghost 1152/263; Lava Hound 71 / 1.5 s; Golden Knight dash 5; Elixir Collector 15 s / 1:50; Goblin Barrel first hit 0.3 s; Barbarian Barrel 215 |
| 19 Oct | Skeletons always split in the middle; Skeleton Barrel death 163; Flying Machine 179; Minion Giant 153; Dart Goblin 143; Cannon Cart 202; Void 2-4 targets 921 |

**Card-type change worth knowing:** **Furnace is a walking ranged troop** (since August
2025), not a building. It no longer pulls building-targeters. **A** (wiki history).

**Unresolved:** Giant Skeleton. The May 2026 notes give HP 1413 → 1313 and death damage
209 → 269, while the wiki has 3361 HP / 688. The wiki values are kept, flagged
`conflict`.

## 7. Archetypes (grade B)

| Archetype | Plan | Typical weakness |
|---|---|---|
| Beatdown (Golem, Lava, E-Giant, Giant) | Big push behind a tank, usually from double elixir | Punished in the opposite lane while building it; fast cycle |
| Cycle (Hog 2.6, Miner, Royal Hogs, X-Bow cycle) | Cheap cards; replay the win condition before their counter cycles back | Heavy pushes once behind |
| Control (Miner/Graveyard control, Goblinstein) | Defend efficiently, chip with counter-pushes and spells | Overrun by beatdown in double elixir |
| Siege (X-Bow, Mortar) | Lock the building on a tower from your side and defend it | Tanks at the bridge, building killers, Earthquake |
| Bait (Log/Spell bait) | Several cards that share one counter | Many small spells or splash |
| Bridge spam (P.E.K.K.A BS, Ram, Bandit, Royal Ghost) | Constant pressure punishing every spend | Patient splash defence and a strong counter-push |

## 8. Pro meta

### September 2026: CRL Last Chance Qualifier (5-6 Sep, 45 games, 90 decks)

After the June tower-damage nerf and the August spirit/ability changes, so the most
current pro signal available. Pick rates **A** (data); win rates **C** (5-20 decks per
card: noise).

* **Win conditions:** Royal Hogs 21% of decks, Hog Rider 19%, Royal Ghost 18%,
  Goblinstein 14%, Mortar 10%, Graveyard 9%, Giant Skeleton 9%, Elite Barbarians 9%,
  Royal Giant / Goblin Drill / Mega Knight / Cannon Cart 8%, Golem 7%.
* **Most played cards:** Barbarian Barrel 34%, Ice Spirit 28%, Skeletons 26%, Fireball
  24%, The Log 22%, Electro Spirit 21%, Royal Hogs (evo) 21%, Hog Rider 19%, Lightning
  19%, Hero Valkyrie 18%, Mother Witch 17%, Monk 16%, Baby Dragon (evo) 16%, Poison 16%,
  Goblin Hut 14%, Goblinstein 14%.
* **Evolutions:** Royal Hogs, Baby Dragon, Giant Snowball, Wizard, Archers, Royal Ghost,
  Cannon, Mortar. **Heroes:** Valkyrie, Bowler, Dark Prince, Berserker.
* **Shape:** cheap (median 3.4 elixir), two spells, 1-elixir cycle cards (Ice Spirit,
  Skeletons, spirits) in most decks.
* Season 5 Monthly Finals (15-23 Aug): Mugi 1st, Dominik 2nd, Adriel 3rd, Pedro 4th (no
  deck data published).

### Spring 2026: CRL Seasons 1-2 (grade C now: before the June and August changes)

* Season 1 (April, ~163 decks): Fireball 51%, Poison 48%, Log 43%, Skeletons 40%, Giant
  Skeleton 38%, Skeleton Dragons 37%, Dark Prince 37%, Evo Mega Knight 37%, Electro Spirit
  36%, Evo Snowball 36%, Hero Barbarian Barrel 36%, Berserker 34%.
* Season 2 Monthly Finals (May, 30 decks): Electro Spirit 67%, Hero Dark Prince 60%,
  Berserker 57%, Barbarian Barrel 53%, Skeleton Dragons 50%.
* What carried over to September: Barbarian Barrel, Fireball, Log, Skeletons, Electro
  Spirit. What dropped: Poison-everywhere, Evo Mega Knight, Giant Skeleton, Berserker.

### Ladder-wide (Deck Shop win rates, grade C as a meta signal)

Highest: Cannon Cart 54.9%, Rascals 53.5%, Lava Hound 53.5%, Flying Machine 53.3%, Heal
Spirit 53.1%, Zap 53.0%, Log 52.4%, Earthquake 52.4%. Lowest: Barbarian Hut 40.5%,
Barbarians 41.4%, Elixir Golem 41.8%, Royal Hogs 42.7%, Minion Horde 43.0%, Rune Giant
43.0%. These are all-trophy numbers. Royal Hogs' 42.7% next to its #1 pro pick rate shows
how different ladder and pro play are.

### Next

**CRL 2026 World Finals: 6-8 November, Shanghai**, 16 players. Re-check
[Liquipedia](https://liquipedia.net/clashroyale/Clash_Royale_League/2026/World_Finals)
afterwards with `research/lq_games.py` for the best top-level signal of the year.

### Pro profile: Mohamed Light (researched 3 Nov 2026)

Mohamed "Mohamed Light" Tarek, Egypt, born 2004. **CRL World Champion 2022, 2024 and
2025** (2025: dropped to the lower bracket, came back through Ian77, Sandbox and PedroTM,
then beat Sub 6-0 across the final and bracket reset). Liquipedia lists **12 #1 finishes
on the monthly Ranked leaderboard** in 2023-2025 (it counts several accounts: January
2024 shows him at #1 to #5) and five #1 Ladder finishes in 2021-22. He won the **July 2026
Monthly Finals** (1st on the season leaderboard) and opens the **2026 World Finals against
JorZ on 6 Nov**. **A** (Liquipedia; 2025 final from CRL coverage, B).

**Decks.** In CRL's multi-deck format he has no single signature deck; he plays a
different archetype in each deciding game, chosen against the opponent's likely pool. **A**
(lists) / **C** (the "chosen against the opponent" reading is an article's).

| When | Deck |
|---|---|
| Jul 2026 final, title game | Hog Rider, Goblinstein, Evo Tesla, Hero Musketeer, Earthquake, The Log, Goblins, Berserker (3.3) |
| Jul 2026 final | Evo Royal Hogs, Goblinstein, Hero Musketeer, Lightning, Barbarian Barrel, Heal Spirit, Goblin Hut, Goblins |
| Jul 2026 final | Royal Giant, Evo Lumberjack, Phoenix, Evo Goblin Cage, Hero Barbarian Barrel, Fireball, Electro Spirit, Heal Spirit |
| Jul 2026 final | Goblin Drill, Bomb Tower, Evo Archers, Hero Dark Prince, Evo Giant Snowball, Poison, Ice Spirit, Guards |
| Jul 2026 final (lost) | Monk, Evo Royal Hogs, Evo Baby Dragon, Cannon, Skeletons, Fire Spirit, Lightning, Royal Delivery |
| Apr 2024 final | Evo Battle Ram + Mother Witch; Goblin Drill + Executioner + Tornado; Miner Poison cycle + Archer Queen |

Sources: [TrophyCoach July 2026 breakdown](https://trophycoach.com/guides/mohamed-light-crl-july-2026-monthly-finals-breakdown) (B),
[Sportskeeda, April 2024](https://www.sportskeeda.com/esports/all-decks-used-mohamed-light-win-april-monthly-final-clash-royale-league) (B),
[Royale Tracker](https://royaletracker.gg/famous-players) (C: undated snapshot of the title-game deck).

**What to copy** (the coachable parts):

1. **Every deck has a small spell and a big spell** (Log + Earthquake, Barbarian Barrel +
   Lightning/Fireball, Snowball + Poison, Royal Delivery + Lightning), plus 1-2 cheap cycle
   cards (Goblins, Heal Spirit, Ice/Fire/Electro Spirit, Skeletons). **A** (lists).
2. **Two threats in one deck.** The title-game deck pairs Hog Rider with Goblinstein; another
   pairs Royal Hogs with Goblinstein. A second win condition means one counter can't shut
   the deck down. **A** (lists) / **B** (reason).
3. **Hold the hard counter for their key card.** He kept Evo Tesla back for the opponent's
   Evo Royal Hogs, and it "melted everything" on the final defence. That's §4.4 (cycle
   around their counter) from the other side. **C** (casters via one article).
4. **Split pressure across lanes.** He placed Goblinstein so the monster pulled defenders
   into one lane while the Doctor supported the other. **C** (casters).
5. **Defence first, then constant pressure.** Commentators describe a defence that's hard
   to find openings against, followed by pressure that doesn't let up. **C-D** (commentary;
   no first-hand source).
6. **Composure.** Down 0-2 in the upper final, he lost the set 3-2, then won 6 of his next
   8 games against the same opponent. **B** (results) / **C** (the casters' reading).

**Relevance to a Barbarian Barrel + Lightning deck:** that is exactly the spell pair of his
Royal Hogs/Goblinstein list. The lessons that carry over are holding Lightning for a
troops-plus-tower hit and cycling cheap cards back to the win condition.

**Gaps:** no first-hand interview or tips found; his World Finals 2025 deck lists weren't
published in any source reached; video commentary (YouTube) not available as text this
session.

### Replay study 1: Ian77 (#3) vs Retired YN (#13), 3 Nov 2026

A TV Royale replay (Ultimate Champion, Ranked), recorded read-only (`python -m
crharness.record`) and read by `python -m crharness.replay`. **Ian77 won 1-0.** Decks
from the TV Royale entry (**A**):

* **Ian77 (Graveyard Poison control):** Graveyard, Poison, Ice Wizard (hero), Knight,
  Cannon, Barbarian Barrel, Skeletons, Fire Spirit.
* **Retired YN:** Minion Giant, Lightning, Barbarian Barrel, Knight, Cannon, Bats,
  Skeletons, Ice Wizard. That's **7 of the 8 cards in the deck this coach was built
  around** (Furnace there, Ice Wizard here).

The play-by-play comes from card art, elixir bars and the hands (73 and 68 plays). About
15% of plays break the 4-card cycle rule, so it has both misses and false plays: single
plays are **C**, and the patterns below are **C** (one game). Landing tiles aren't trusted
yet: the badge detector also catches ice effects.

1. **No leaking.** Ian77 played with a median of 7.0 elixir, and only 1 of 73 plays at 9.5
   or more. YN did the same (median 6.0).
2. **Cheap, quiet opening.** Ian77 cycled Fire Spirit, Skeletons and Ice Wizard in the first
   15 s. YN opened Minion Giant in the back corner at 12 s.
3. **Minion Giant met cheaply.** Against YN's 12 Minion Giants, Ian77's first answer
   (within ~3 s) was Ice Wizard 6 times, otherwise Skeletons, Fire Spirit or Knight. He never
   spent Poison first, and never more than one card at once.
4. **Graveyard as a punish.** 3 of his 8 Graveyards came within 4 s of YN committing a
   Minion Giant, and 3 when YN had 3 elixir or less. 4 of 8 were followed by Poison within
   3 s (to clear defenders off the skeletons), and 3 came with a Barbarian Barrel.
5. **Cannon in the middle.** His Cannons landed around tiles (9-11, 10-12) in his own
   frame: central, 3-5 tiles from the river (the §3 pull spot). Building tiles are the
   detector's most reliable ones, but still **C**.

**For this deck (Minion Giant, Lightning, Barbarian Barrel...) against Graveyard:**
committing Minion Giant gave Ian77 his Graveyard windows. Keep Barbarian Barrel (or
Skeletons) for the skeletons and Lightning for the Poison-covered defenders, and don't
go below ~3 elixir right after a Minion Giant when the opponent's Graveyard may be in hand.
**C** (one game, inferred).

### Coaching style: Ryley coaching Jynxzi (3 Nov 2026, grade C)

Source: three of Ryley's videos coaching Jynxzi on top ladder (YouTube `7Fa2CsEXXSM`,
`J1yHyGIWWS0`, `mOeD1O2_z18`; ~50 min), read from YouTube's auto-captions, which garble
card names ("expo" is X-Bow, "marcher" is Magic Archer). Jynxzi plays Giant Graveyard (Bowler, Witch, Minions, Arrows,
Evo Snowball, plus Furnace, Guards or Zappies). One coach, one deck family: grade C. Lessons
are paraphrased; nothing is quoted at length.

**How he coaches**
1. **Mostly forward-looking.** Most lines say what to do next or what to keep ready
   ("have the Bowler ready for their Wall Breakers"). Verdicts on a finished play are rare,
   short, and come with the reason.
2. **Short commands with exact spots:** "back right corner", "low", "at the bridge",
   "high middle", "one tile back". He repeats a command two or three times when it's urgent.
3. **Reads the opponent's deck early** and adjusts:
   - Ice Spirit suggests a cycle deck.
   - Goblin Cage usually means LavaLoon or Recruits, so keep the card that answers both.
   - Miner with Spear Goblins usually means Miner + Magic Archer control.
   - He also counts how many cards the opponent is from their evolution.
4. **Calms the player after setbacks:**
   - "It's fine, reset."
   - "That wasn't your fault."
   - Damage taken in the lane you're attacking is acceptable.
   - King activation hurts but doesn't lose the game.
5. **Warns against complacency when ahead.** The games easiest to lose are the ones you
   think you've won, so after taking a tower, lock in on defence.

**Tactical lessons**
- **Let them lock on first.** Spell only after the enemy troops lock on and stack:
  - Snowball after the E-Dragon locks on.
  - Arrows about 2 s later, so the units bunch up.
  - Minions once the troop has walked a second further.
  - Let the Archer lock onto the Giant before sending Minions.
- **Hold the win condition until double elixir in slow matchups**, especially with their
  King idle: a single-elixir push doesn't do enough damage to be worth the elixir.
  - In single elixir: defend and force them to spend.
  - In double elixir: overwhelm.
- **Against siege (X-Bow, Mortar):**
  - Defend low, never at the bridge; only cheap air goes to the bridge.
  - Don't cycle the card that answers the siege. Leak elixir rather than lose it.
- **Pre-place against Royal Giant.** Put the building (Furnace) in the pocket before the
  RG arrives.
- **Furnace (your deck):**
  - Furnace is a safe first play into almost anything.
  - Put Evo Furnace in the middle so it covers both lanes.
  - Furnace behind a tank (Giant) is strong; behind a Bowler it's weak.
- **Don't give spell value.** Hold swarms (Minions, Guards) until they've used the spell
  that kills them.
- **Prefer the cheaper of two answers that both work.**

**What it changed in the coach**
- **Two new lines when a princess tower falls:**
  - J-LOCKIN: "lock in on defence, don't throw the lead".
  - J-RESET: "it's fine, reset, defend, then hit back".
- **The live coach still grades plays after the fact.** It can't name enemy cards (it only
  sees health bars), so his predictive style ("have X ready for their Y") needs
  enemy-card recognition first.

## 9. Per-card data (`data/knowledge/cards.json`)

127 cards at level 11, each with: cost, type, rarity, targets, speed, range, hit speed,
HP, damage, crown-tower damage, 2026 `patches` (dated), `stale_wiki`, and Deck Shop's
`roles`, `countered_by`, `partly_countered_by`, `good_against` and `synergies`. Plus the
`spell_kills` and `tower` tables above. `card_info` in the `cr-coach` MCP server returns
all of it. Facts and short lists only; no wiki prose (CC-BY-SA).

## How the coach judges a move

| Rule | Fires when (on screen) | Says (example) |
|---|---|---|
| J-SWARM | Single-target melee lands within ~2.5 tiles of 3+ small enemies | "Mini P.E.K.K.A into a swarm gets surrounded." |
| J-AIR | A ground-only card lands within 2 tiles of an all-air group on your side (dropped *away* from it, it's a kite: praised at verbosity 3) | "Knight can't hit air." / "Good kite into tower range." |
| J-RANGED | A ranged support troop lands on top of enemies (< 1.5 tiles) | "Musketeer too close, keep ranged troops behind." |
| J-PULL | A building lands in the pull zone while a big enemy approaches (good), or after it's on your tower (late) | "Nice pull." / "Building came too late to pull." |
| J-PUNISH | Your win condition goes to the lane opposite a big enemy unit at their back | "Good punish in the other lane." |
| J-COUNTER | Your win condition joins surviving defenders in the same lane | "Nice counter-push." |
| J-NAKED | A support-only troop goes to the bridge with no tank and nothing of yours in that lane | "Support alone at the bridge just feeds elixir." |
| J-SPELL | A damage spell's result: 3+ units removed (great); wasted only with no tower in reach and every enemy 3+ tiles beyond the spell's reach (the drop spot can be misread) | "Great Fireball value." / "That Fireball hit nothing." |
| J-FINISH | Your spell takes a tower | "Tower down, nice finish!" |
| J-KING | Your area spell lands near their idle King | "Careful, that activated their King." (not implemented: the King's state isn't read yet) |
| J-TRADE | A defence ends and you spent clearly less than the push's estimated value | "Clean defence, plus two." |
| J-OVERCOMMIT | A defence ends and you spent far more than the push looked worth | "Overcommitted on that defence." |
| J-LEAK | 10 elixir for 2 s | "You're leaking elixir." |
| J-LOCKIN | An enemy princess tower falls (said ~3 s later; Ryley's lock-in habit) | "Tower's yours. Lock in on defence now, don't throw the lead." |
| J-RESET | Your princess tower falls | "Lost a tower, it's fine. Reset, defend, then hit back." |
| J-OPENER | Your first play in single elixir is a 5+ elixir bridge push in the first 20 s | "Risky opener; let them commit first." |

**Limits.** The coach sees health bars, not card art, for the enemy: it estimates their
pushes from unit size and count, so trade numbers are rough (that's why "plus two" is
only said when the gap is clear). Spell targets are inferred from what disappeared; the
King's activation isn't read yet. Your own card names come from labels or `--deck`;
unknown cards are judged by cost alone. Evolutions, hero abilities and tower troops other
than Tower Princess aren't modelled in the numbers.

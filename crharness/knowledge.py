"""Card knowledge the strategy layer reasons with.

Each card has its elixir cost, kind, whether it flies, what it attacks and a set of
strategic roles. When you label a card with `label_card` only the name is required:
cost and kind default to this table (the number printed on the card always wins, so
pass `cost` if a balance change ever makes this table stale).

Roles
  win_condition  the card that takes towers; build pushes around it
  tank           soaks tower/troop damage in front of a push (high HP)
  mini_tank      cheap, sturdy front-liner or defender (3-4 elixir)
  dps            high single-target damage: the answer to tanks
  splash         area damage: the answer to swarms
  swarm          several small units: distract tanks, die to splash/spells
  support        ranged troop that stays behind the tank
  cycle          cheap (1-2 elixir) card for distraction and cycling the deck
  spell_small    cheap spell for swarms and finishing low towers
  spell_big      damage spell for clumps of support troops (and tower chip)
  building       defensive building: pulls ground win conditions to the middle
  spawner        building that keeps producing troops
  siege          building that attacks towers from your own side (X-Bow, Mortar)
  champion       has an activated ability (one per deck)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

GROUND, AIR_GROUND, BUILDINGS = "ground", "air_ground", "buildings"


@dataclass(frozen=True)
class Card:
    name: str
    cost: int
    kind: str  # troop | spell | building
    targets: str = GROUND  # ground | air_ground | buildings (what its attacks can hit)
    flying: bool = False
    roles: frozenset[str] = frozenset()

    def has(self, *roles: str) -> bool:
        return any(r in self.roles for r in roles)

    @property
    def hits_air(self) -> bool:
        return self.targets == AIR_GROUND or self.kind == "spell"


def _t(name, cost, targets, roles, flying=False):
    return Card(name, cost, "troop", targets, flying, frozenset(roles.split()))


def _s(name, cost, roles):
    return Card(name, cost, "spell", AIR_GROUND, False, frozenset(roles.split()))


def _b(name, cost, targets, roles):
    return Card(name, cost, "building", targets, False, frozenset(roles.split()))


G, A, B = GROUND, AIR_GROUND, BUILDINGS
_CARDS = [
    # ---- troops
    _t("Knight", 3, G, "mini_tank"),
    _t("Archers", 3, A, "support"),
    _t("Goblins", 2, G, "swarm cycle dps"),
    _t("Giant", 5, B, "win_condition tank"),
    _t("P.E.K.K.A", 7, G, "tank dps"),
    _t("Minions", 3, A, "swarm support", flying=True),
    _t("Balloon", 5, B, "win_condition", flying=True),
    _t("Witch", 5, A, "support splash"),
    _t("Barbarians", 5, G, "swarm dps"),
    _t("Golem", 8, B, "win_condition tank"),
    _t("Skeletons", 1, G, "swarm cycle"),
    _t("Valkyrie", 4, G, "mini_tank splash"),
    _t("Skeleton Army", 3, G, "swarm dps"),
    _t("Bomber", 2, G, "splash cycle"),
    _t("Musketeer", 4, A, "support dps"),
    _t("Baby Dragon", 4, A, "splash support", flying=True),
    _t("Prince", 5, G, "dps win_condition"),
    _t("Wizard", 5, A, "splash support"),
    _t("Mini P.E.K.K.A", 4, G, "dps"),
    _t("Spear Goblins", 2, A, "swarm cycle support"),
    _t("Giant Skeleton", 6, G, "tank"),
    _t("Hog Rider", 4, B, "win_condition"),
    _t("Minion Horde", 5, A, "swarm dps", flying=True),
    _t("Ice Wizard", 3, A, "support splash"),
    _t("Royal Giant", 6, B, "win_condition tank"),
    _t("Guards", 3, G, "swarm"),
    _t("Princess", 3, A, "support splash"),
    _t("Dark Prince", 4, G, "mini_tank splash"),
    _t("Three Musketeers", 9, A, "support dps"),
    _t("Lava Hound", 7, B, "win_condition tank", flying=True),
    _t("Ice Spirit", 1, A, "cycle"),
    _t("Fire Spirit", 1, A, "cycle splash"),
    _t("Electro Spirit", 1, A, "cycle"),
    _t("Heal Spirit", 1, A, "cycle"),
    _t("Miner", 3, G, "win_condition mini_tank"),
    _t("Sparky", 6, G, "splash dps"),
    _t("Bowler", 5, G, "splash mini_tank"),
    _t("Lumberjack", 4, G, "dps"),
    _t("Battle Ram", 4, B, "win_condition"),
    _t("Inferno Dragon", 4, A, "dps", flying=True),
    _t("Ice Golem", 2, B, "mini_tank cycle"),
    _t("Mega Minion", 3, A, "support dps", flying=True),
    _t("Dart Goblin", 3, A, "support"),
    _t("Goblin Gang", 3, G, "swarm dps"),
    _t("Electro Wizard", 4, A, "support"),
    _t("Elite Barbarians", 6, G, "dps win_condition"),
    _t("Hunter", 4, A, "dps support"),
    _t("Executioner", 5, A, "splash support"),
    _t("Bandit", 3, G, "mini_tank dps"),
    _t("Royal Recruits", 7, G, "swarm mini_tank"),
    _t("Night Witch", 4, G, "support"),
    _t("Bats", 2, A, "swarm cycle dps", flying=True),
    _t("Royal Ghost", 3, G, "mini_tank splash"),
    _t("Ram Rider", 5, B, "win_condition"),
    _t("Zappies", 4, A, "support"),
    _t("Rascals", 5, A, "mini_tank support"),
    _t("Cannon Cart", 5, G, "dps"),
    _t("Mega Knight", 7, G, "tank splash"),
    _t("Skeleton Barrel", 3, B, "win_condition", flying=True),
    _t("Flying Machine", 4, A, "support", flying=True),
    _t("Wall Breakers", 2, B, "win_condition cycle"),
    _t("Royal Hogs", 5, B, "win_condition"),
    _t("Goblin Giant", 6, B, "win_condition tank"),
    _t("Fisherman", 3, G, "mini_tank"),
    _t("Magic Archer", 4, A, "support splash"),
    _t("Electro Dragon", 5, A, "support splash", flying=True),
    _t("Firecracker", 3, A, "support splash"),
    _t("Elixir Golem", 3, B, "win_condition tank"),
    _t("Battle Healer", 4, G, "mini_tank"),
    _t("Skeleton Dragons", 4, A, "support splash", flying=True),
    _t("Furnace", 4, A, "support spawner splash"),  # a walking troop since Aug 2025, no longer a building
    _t("Mother Witch", 4, A, "support"),
    _t("Electro Giant", 7, B, "win_condition tank"),
    _t("Phoenix", 4, A, "support splash", flying=True),
    _t("Suspicious Bush", 2, B, "win_condition cycle"),
    _t("Berserker", 2, G, "dps cycle"),
    # Newer card, not in the original table; observed in play: flies to the nearest
    # building and ignores troops (a flying Giant), so it's a tank win condition.
    _t("Minion Giant", 4, B, "win_condition tank", flying=True),
    # Cards added 2025-26 (costs and behaviour from the Clash Royale wiki, Nov 2026).
    _t("Rune Giant", 4, B, "win_condition tank"),  # also enchants 2 allies' every 3rd hit
    _t("Goblin Demolisher", 4, G, "splash mini_tank"),  # below 50% HP charges buildings
    _t("Ronin", 5, G, "mini_tank dps"),  # blocks melee hits and returns double damage
    _t("Goblin Machine", 5, A, "mini_tank splash"),  # melee mech + air-hitting rocket launcher
    # 3 elixir as a ground fighter, 6 (flying, ranged) when played with 6+ elixir banked.
    _t("Spirit Empress", 3, A, "mini_tank dps"),
    # ---- champions
    _t("Golden Knight", 4, G, "champion mini_tank dps"),
    _t("Skeleton King", 4, G, "champion mini_tank splash"),
    _t("Archer Queen", 5, A, "champion support dps"),
    _t("Mighty Miner", 4, G, "champion dps mini_tank"),
    _t("Monk", 5, G, "champion mini_tank"),
    _t("Little Prince", 3, A, "champion support"),
    _t("Boss Bandit", 6, G, "champion mini_tank dps"),
    _t("Goblinstein", 5, A, "champion win_condition tank"),  # doctor hits air, monster hits buildings
    # ---- spells
    _s("Arrows", 3, "spell_small"),
    _s("Zap", 2, "spell_small"),
    _s("Giant Snowball", 2, "spell_small"),
    _s("Barbarian Barrel", 2, "spell_small"),
    _s("The Log", 2, "spell_small"),
    _s("Royal Delivery", 3, "spell_small"),
    _s("Goblin Curse", 2, "spell_small"),
    _s("Tornado", 3, "spell_small"),
    _s("Fireball", 4, "spell_big"),
    _s("Poison", 4, "spell_big"),
    _s("Earthquake", 3, "spell_big"),
    _s("Void", 5, "spell_big"),  # 3 -> 5 elixir in the August 2026 update
    _s("Lightning", 6, "spell_big"),
    _s("Rocket", 6, "spell_big"),
    _s("Freeze", 4, "spell_big"),
    _s("Rage", 2, ""),
    _s("Clone", 3, ""),
    _s("Vines", 3, ""),  # roots the 3 highest-HP troops (air ones are pulled down) for 2.5 s
    _s("Goblin Barrel", 3, "win_condition"),
    _s("Graveyard", 5, "win_condition"),
    # ---- buildings
    _b("Cannon", 3, G, "building"),
    _b("Tesla", 4, A, "building"),
    _b("Inferno Tower", 5, A, "building dps"),
    _b("Bomb Tower", 4, G, "building splash"),
    _b("Tombstone", 3, G, "building spawner"),
    _b("Goblin Cage", 4, G, "building"),
    _b("Goblin Hut", 4, A, "building spawner"),
    _b("Elixir Collector", 6, G, "spawner"),
    _b("Barbarian Hut", 6, G, "building spawner"),
    _b("Mortar", 4, G, "siege win_condition building"),
    _b("X-Bow", 6, G, "siege win_condition building"),
    _b("Goblin Drill", 4, G, "win_condition spawner"),
]

# Spells that only hit ground units.
GROUND_ONLY_SPELLS = {"The Log", "Barbarian Barrel", "Earthquake"}

# Troops that attack from range: on defence they go *behind* the fight (in tower range),
# never on top of the enemy. Melee splash troops (Valkyrie, Dark Prince...) go on top.
RANGED = {
    "Archers", "Musketeer", "Wizard", "Witch", "Ice Wizard", "Princess", "Three Musketeers", "Dart Goblin",
    "Electro Wizard", "Hunter", "Executioner", "Magic Archer", "Firecracker", "Spear Goblins", "Bomber",
    "Mother Witch", "Archer Queen", "Little Prince", "Zappies", "Flying Machine", "Electro Dragon",
    "Baby Dragon", "Mega Minion", "Minions", "Skeleton Dragons", "Phoenix", "Inferno Dragon",
    "Goblin Demolisher", "Furnace",
}

# Card-specific rules of thumb. Several come from the match learnings of Ethan
# Houseworth's claude-royale (MIT, https://github.com/houseworthe/claude-royale), an
# LLM-agent harness that reached ~1800 trophies; the rest are standard play.
CARD_TIPS = {
    "Hog Rider": "Always at the bridge (fast, targets buildings); pick the weaker or less defended lane. "
                 "Cycle cheap cards to get back to it; drop it right after a defence.",
    "Giant": "Tank in front of a push. Behind the king tower in single elixir to build a big push; at the "
             "bridge to finish a low tower or in double elixir. Never without support elixir.",
    "Minion Giant": "Flying tank that only hits buildings: lead pushes with it, support behind.",
    "Mini P.E.K.K.A": "Tank killer (Giant, Hog, Knight, Valkyrie). Never into swarms: it gets surrounded. "
                      "Also the answer to a defensive building in front of a low tower.",
    "P.E.K.K.A": "Tank killer; keep cheap swarm/air support near it.",
    "Valkyrie": "Drop directly on top of a group of ground troops (e.g. Knight + Musketeer).",
    "Wizard": "Splash from range: on defence place it back from the enemies, on offence behind the tank.",
    "Witch": "Splash vs air and ground plus skeleton spawns: behind the tank on offence.",
    "Bomber": "Ground splash only (can't hit air). Behind other troops, never alone.",
    "Archers": "Cheap ranged DPS that also hits air; support only, too fragile alone.",
    "Mega Minion": "Air defence and single-target support; kills the air defence that stops your tank.",
    "Tombstone": "Pulling building: 4 tiles from the river, ~2 from the centre, placed BEFORE the "
                 "attacker crosses the bridge. Closer to your towers, never forward.",
    "Goblin Hut": "Spawner: in the middle it pulls building-targeters and its spear goblins hit air.",
    "Furnace": "Ranged troop (since Aug 2025) that keeps sending fire spirits; they splash air and ground. "
               "Behind a tank or in the back to build a push. It no longer pulls building-targeters.",
    "Fire Spirit": "1-elixir cycle card with splash vs swarms (air and ground); pairs with a win condition.",
    "Skeletons": "1-elixir distraction for a single heavy hitter once it reaches your tower.",
    "The Log": "Ground swarms; it rolls forward from where it lands, so aim just behind the group.",
    "Lightning": "Hits the 3 toughest units in its radius: support troops clumped at a tower, or the last "
                 "few hundred hit points of a tower.",
    "Royal Ghost": "Invisible until it attacks; splash. Good bridge pressure and vs ground support.",
}

# How to answer common pushes (also from those learnings + standard play).
MATCHUPS = {
    "Giant / Golem beatdown": "Pulling building in the middle, tank killer (Mini P.E.K.K.A) on the tank, ranged "
                              "support behind it; then counter-push the other lane while they are low.",
    "Hog Rider / Battle Ram": "Place the pulling building BEFORE it crosses; tank killer or cheap swarm on it.",
    "Balloon / Lava Hound": "Air-capable damage only (spawners, ranged troops, towers); a middle building "
                            "pulls the Balloon away from the tower.",
    "Swarms (Skeleton Army, Goblins, Minion Horde)": "Small spell or splash; don't drop single-target troops into them.",
    "Split push (both lanes)": "Defend reactively in each lane, then counter-push ONE lane.",
    "Spawner spam (Barbarian Hut, Furnace...)": "Defend efficiently, then out-push them in double elixir.",
}


def tips(name: str | None) -> str | None:
    card = lookup(name)
    return CARD_TIPS.get(card.name if card else name or "")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


CARDS: dict[str, Card] = {c.name: c for c in _CARDS}
_BY_NORM = {_norm(c.name): c for c in _CARDS}
_ALIASES = {"log": "The Log", "pekka": "P.E.K.K.A", "minipekka": "Mini P.E.K.K.A", "mp": "Mini P.E.K.K.A",
            "xbow": "X-Bow", "ewiz": "Electro Wizard", "edrag": "Electro Dragon", "bbdragon": "Baby Dragon",
            "babyd": "Baby Dragon", "barbbarrel": "Barbarian Barrel", "snowball": "Giant Snowball",
            "skarmy": "Skeleton Army", "hog": "Hog Rider", "mk": "Mega Knight", "ghost": "Royal Ghost",
            "firespirits": "Fire Spirit", "icewiz": "Ice Wizard", "egiant": "Electro Giant"}
_BY_NORM.update({_norm(k): CARDS[v] for k, v in _ALIASES.items()})


def lookup(name: str | None) -> Card | None:
    """Find a card by name, ignoring case, spaces and punctuation ("mini pekka" works)."""
    if not name:
        return None
    return _BY_NORM.get(_norm(name))


def canonical_name(name: str) -> str:
    card = lookup(name)
    return card.name if card else name


# Researched per-card facts (level 11, 2026 patches applied, Deck Shop counters): see
# COACHING.md for sources and grades, research/ to rebuild.
FACTS_PATH = Path(__file__).resolve().parent.parent / "data" / "knowledge" / "cards.json"
TOWER_HP = 3052  # princess tower at level 11 (Tower Princess)


@lru_cache(maxsize=1)
def _facts() -> dict:
    try:
        data = json.loads(FACTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"cards": {}, "spell_kills": {}, "tower": {}}
    data["_by_norm"] = {_norm(n): n for n in data["cards"]}
    return data


def facts(name: str | None) -> dict | None:
    """Researched facts for a card: stats, 2026 patches, counters, synergies, what it kills.

    Accepts the same loose names as `lookup` ("mini pekka", "log").
    """
    if not name:
        return None
    data = _facts()
    card = lookup(name)
    key = data["_by_norm"].get(_norm(card.name if card else name))
    if key is None:
        return None
    out = {"name": key, **data["cards"][key]}
    kills = {k: v for k, v in data["spell_kills"].items() if k == key or k.startswith(key + " (")}
    if kills:
        out["spell_kills"] = kills
    if key in data["tower"].get("shots_to_kill", {}):
        out["tower_shots_to_kill"] = data["tower"]["shots_to_kill"][key]
    ct = out.get("ct_damage")
    if out.get("type") == "spell" and ct:
        out["finishes_tower_below"] = round(ct / TOWER_HP, 3)
    return out


def finishes_tower(spell: str | None, tower_frac: float | None) -> bool | None:
    """Would this spell's crown-tower damage take a princess tower at `tower_frac` health?"""
    f = facts(spell)
    if f is None or tower_frac is None or not f.get("finishes_tower_below"):
        return None
    return tower_frac <= f["finishes_tower_below"]

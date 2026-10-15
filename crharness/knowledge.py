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

import re
from dataclasses import dataclass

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
    _t("Mother Witch", 4, A, "support"),
    _t("Electro Giant", 7, B, "win_condition tank"),
    _t("Phoenix", 4, A, "support splash", flying=True),
    _t("Suspicious Bush", 2, B, "win_condition cycle"),
    _t("Berserker", 2, G, "dps cycle"),
    # Newer card, not in the original table; observed in play: flies to the nearest
    # building and ignores troops (a flying Giant), so it's a tank win condition.
    _t("Minion Giant", 4, B, "win_condition tank", flying=True),
    # ---- champions
    _t("Golden Knight", 4, G, "champion mini_tank dps"),
    _t("Skeleton King", 4, G, "champion mini_tank splash"),
    _t("Archer Queen", 5, A, "champion support dps"),
    _t("Mighty Miner", 4, G, "champion dps mini_tank"),
    _t("Monk", 5, G, "champion mini_tank"),
    _t("Little Prince", 3, A, "champion support"),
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
    _s("Void", 3, "spell_big"),
    _s("Lightning", 6, "spell_big"),
    _s("Rocket", 6, "spell_big"),
    _s("Freeze", 4, "spell_big"),
    _s("Rage", 2, ""),
    _s("Clone", 3, ""),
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
    _b("Furnace", 4, A, "building spawner splash"),
    _b("Elixir Collector", 6, G, "spawner"),
    _b("Mortar", 4, G, "siege win_condition building"),
    _b("X-Bow", 6, G, "siege win_condition building"),
    _b("Goblin Drill", 4, G, "win_condition spawner"),
]

# Spells that only hit ground units.
GROUND_ONLY_SPELLS = {"The Log", "Barbarian Barrel", "Earthquake"}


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

"""The coach's card table against the researched facts in data/knowledge/cards.json."""

from crharness import knowledge as K

# Cards whose cost isn't a single number in the game data.
VARIABLE_COST = {"Spirit Empress", "Mirror"}


def test_table_matches_researched_costs_and_kinds():
    wrong = []
    for c in K.CARDS.values():
        f = K.facts(c.name)
        assert f is not None, f"{c.name} missing from data/knowledge/cards.json"
        if c.name not in VARIABLE_COST and f.get("cost") is not None and int(f["cost"]) != c.cost:
            wrong.append((c.name, "cost", c.cost, f["cost"]))
        if f.get("type") and f["type"] != c.kind:
            wrong.append((c.name, "kind", c.kind, f["type"]))
    assert not wrong


def test_facts_resolve_loose_names_and_carry_patches():
    f = K.facts("mini pekka")
    assert f["name"] == "Mini P.E.K.K.A" and f["hp"] == 1390  # 12 Jan 2026 buff
    assert "Cannon" in K.facts("hog")["deckshop"]["countered_by"]
    assert K.facts("not a card") is None


def test_spell_facts():
    fb = K.facts("Fireball")
    kills = fb["spell_kills"]["Fireball"]["kills"]
    assert "Archers" in kills and "Musketeer" not in kills  # 688 vs 721 HP
    assert fb["ct_damage"] == 159
    zap = K.facts("Zap")["spell_kills"]["Zap"]
    assert "Ice Spirit" not in zap["kills"]  # spirits have 215 HP since Aug 2026
    assert set(K.facts("Void")["spell_kills"]) == {"Void (1 target)", "Void (2-4 targets)"}


def test_finishes_tower():
    assert K.finishes_tower("Fireball", 0.05) is True
    assert K.finishes_tower("Fireball", 0.06) is False
    assert K.finishes_tower("Rocket", 0.11) is True
    assert K.finishes_tower("Hog Rider", 0.01) is None

"""Merge the research into data/knowledge/cards.json for the coach.

Inputs: cards_l11.json (wiki stats + 2026 patches + computed interactions) and deckshop.json
(win rates, roles, counters, synergies). Only facts and short lists go into the repo; wiki
prose stays out (CC-BY-SA text).

Usage: python merge_knowledge.py CARDS_L11 DECKSHOP OUT
"""
import json
import re
import sys


def norm(n: str) -> str:
    return re.sub(r"[^a-z0-9]", "", n.lower().replace("p.e.k.k.a.", "pekka").replace("p.e.k.k.a", "pekka"))


def base_name(card: str) -> str:
    return re.sub(r"^(Evo|Hero) ", "", card)


def names(cards, strong=True, section=None) -> list:
    """Base card names (evo/hero forms folded in), deduped, order kept."""
    out = []
    for c in cards:
        if c["strong"] == strong and (section is None or c.get("section", "").startswith(section)):
            n = base_name(c["card"])
            if n not in out:
                out.append(n)
    return out


def main(cards_path, ds_path, out_path):
    base = json.load(open(cards_path, encoding="utf-8"))
    ds = json.load(open(ds_path, encoding="utf-8"))
    ds_by = {norm(k): v for k, v in ds.items()}
    # Invert "counters to Y" into "X is good against Y" (strong entries only).
    good_against = {}
    for y, d in ds.items():
        for x in names(d["counters"]):
            good_against.setdefault(norm(x), [])
            if y not in good_against[norm(x)]:
                good_against[norm(x)].append(y)
    out_cards = {}
    keep = ("cost", "type", "rarity", "target", "transport", "speed", "speed_value", "range_tiles", "melee",
            "hit_speed", "first_hit", "deploy_time", "count", "hp", "damage", "area_damage", "ct_damage", "radius",
            "lifetime", "death_damage", "damage_1", "damage_2_4", "patches", "stale_wiki", "conflict")
    for name, c in base["cards"].items():
        entry = {k: c[k] for k in keep if c.get(k) not in (None, [], {}, "")}
        if "area_damage" in entry and (c.get("stale_wiki") or {}).get("damage") == entry["area_damage"]:
            entry["area_damage"] = entry["damage"]  # the patch changed the one damage number both fields hold
        d = ds_by.get(norm(name))
        if d:
            entry["deckshop"] = {
                "win_rate": d["win_rate"],
                "roles": d["roles"],
                "countered_by": names(d["counters"]),
                "partly_countered_by": [n for n in names(d["counters"], strong=False)
                                        if n not in names(d["counters"])],
                "good_against": good_against.get(norm(name), []),
                "synergies": names(d["synergies"]),
            }
        out_cards[name] = entry
    out = {
        "_about": {
            "level": "All numbers at level 11 (tournament standard).",
            "stats": base["_about"],
            "deckshop": "Deck Shop (deckshop.pro, by pavelfi), scraped 2026-11-03: win rate across its tracked "
                        "battles, the site's deck-building roles, and its counter/synergy lists (attack and "
                        "defence lists merged; evo/hero forms folded into the base card). Grade B: curated + "
                        "usage data from one site. 'partly_countered_by' are its dimmed entries; "
                        "'good_against' is the inverse of other cards' strong counter lists.",
            "spell_kills": "Computed from the stats above: per-unit HP vs the spell's damage at equal level. Grade A "
                           "where both numbers are patched/official, else B. Ignores shields, spawns and death "
                           "effects; ground-only spells skip air units.",
            "tower": "Princess tower (Tower Princess, level 11): 109 damage every 0.8 s, range 7.5 (wiki).",
        },
        "cards": out_cards,
        "spell_kills": base["spell_kills"],
        "tower": base["tower"],
    }
    json.dump(out, open(out_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    missing = [n for n in out_cards if "deckshop" not in out_cards[n]]
    print(f"cards {len(out_cards)}, with deckshop {len(out_cards) - len(missing)}; no deckshop: {missing}")


if __name__ == "__main__":
    main(*sys.argv[1:])

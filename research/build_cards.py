"""Normalise the wiki scrape into level-11 card facts, overlay official patch numbers,
and compute which units each damage spell kills outright.

Usage: python build_cards.py WIKI_JSON OUT_JSON
"""
import json
import math
import re
import sys

# Official 2026 balance notes (level 11), applied in date order over the wiki numbers.
# Supercell release notes: Jan 12, Mar 2, May 4, Jun 1, Jul 6, Aug 4 + Aug 26, Oct 6 + Oct 19.
# September (8 + 16) items come from a search digest citing the official post, which
# wasn't retrievable directly: marked "sep*".
CONFLICTS = {"Giant Skeleton": "May 2026 notes give HP 1413 -> 1313 and death bomb 209 -> 269; the wiki "
                                  "has HP 3361 / death damage 688. Unresolved; wiki kept."}
PATCHES = [
    ("2026-01-12", "Mini P.E.K.K.A", {"hp": 1390}), ("2026-01-12", "Boss Bandit", {"damage": 245, "hit_speed": 1.1}),
    ("2026-01-12", "Dart Goblin", {"damage": 151}), ("2026-01-12", "Little Prince", {"damage": 104}),
    ("2026-01-12", "Furnace", {"hit_speed": 1.7}), ("2026-01-12", "Giant Skeleton", {"hit_speed": 1.3}),
    ("2026-01-12", "Graveyard", {"count": 14}),
    ("2026-03-02", "Royal Giant", {"hit_speed": 1.8}), ("2026-03-02", "Vines", {"deploy_time": 0.9}),
    ("2026-03-02", "Bats", {"hit_speed": 1.2}), ("2026-03-02", "Electro Dragon", {"hp": 998}),
    ("2026-03-02", "Executioner", {"damage": 179}), ("2026-03-02", "Barbarians", {"hp": 691, "hit_speed": 1.4}),
    ("2026-05-04", "Dark Prince", {"hit_speed": 1.4}), ("2026-05-04", "Skeleton Dragons", {"damage": 151}),
    ("2026-05-04", "Spirit Empress", {"hp": 1121, "hit_speed": 1.2}),
    ("2026-05-04", "Electro Giant", {"hit_speed": 1.8, "first_hit": 1.0}),
    # May 4 also lists Giant Skeleton "Hitpoints 1413 -> 1313" and death bomb 209 -> 269, which
    # doesn't match his ~3,300 HP anywhere else; left out (see CONFLICTS).
    ("2026-06-01", "Furnace", {"range_tiles": 5.5}), ("2026-06-01", "Graveyard", {"count": 12}),
    ("2026-06-01", "Tesla", {"lifetime": 25, "hp": 1182}), ("2026-06-01", "Electro Dragon", {"hp": 1049}),
    ("2026-06-01", "Goblin Giant", {"hp": 3110}), ("2026-06-01", "Rune Giant", {"damage": 153}),
    ("2026-06-01", "Arrows", {"ct_damage": 75}), ("2026-06-01", "Earthquake", {"ct_damage": 147}),
    ("2026-06-01", "Fireball", {"ct_damage": 172}), ("2026-06-01", "Freeze", {"ct_damage": 37}),
    ("2026-06-01", "Giant Snowball", {"ct_damage": 45}), ("2026-06-01", "Lightning", {"ct_damage": 265}),
    ("2026-06-01", "Poison", {"ct_damage": 168}), ("2026-06-01", "Rage", {"ct_damage": 45}),
    ("2026-06-01", "Rocket", {"ct_damage": 342}), ("2026-06-01", "The Log", {"ct_damage": 35}),
    ("2026-06-01", "Vines", {"ct_damage": 70}), ("2026-06-01", "Zap", {"ct_damage": 48}),
    ("2026-07-06", "Miner", {"ct_damage": 39}), ("2026-07-06", "Baby Dragon", {"damage": 168}),
    ("2026-07-06", "Electro Giant", {"hp": 3952}), ("2026-07-06", "P.E.K.K.A", {"damage": 842}),
    ("2026-07-06", "Ram Rider", {"hp": 1766}),
    ("2026-08-04", "Fire Spirit", {"hp": 215}), ("2026-08-04", "Ice Spirit", {"hp": 215}),
    ("2026-08-04", "Heal Spirit", {"hp": 215}), ("2026-08-04", "Electro Spirit", {"hp": 215}),
    ("2026-08-04", "X-Bow", {"hit_speed": 0.4, "damage": 58}), ("2026-08-04", "Battle Healer",
     {"damage": 268, "hit_speed": 2.0, "hp": 1920}), ("2026-08-04", "Goblin Machine", {"damage": 232, "hp": 2265}),
    ("2026-08-04", "Rune Giant", {"hp": 2816}), ("2026-08-04", "Mortar", {"hit_speed": 4.7}),
    ("2026-08-04", "Barbarians", {"hp": 716}), ("2026-08-04", "Void", {"cost": 5}),
    ("2026-08-26", "Goblinstein", {"hp": 2240}), ("2026-08-26", "Archer Queen", {"damage": 232}),
    ("2026-08-26", "Electro Giant", {"damage": 184}), ("2026-08-26", "Void", {"hit_speed": 1.0}),
    ("sep*", "Minion Giant", {"damage": 168}), ("sep*", "Fireball", {"ct_damage": 159}),
    ("2026-10-06", "Barbarian Barrel", {"damage": 215}), ("2026-10-06", "Elixir Collector",
     {"lifetime": 110, "production_s": 15}), ("2026-10-06", "Minion Giant", {"hit_speed": 1.7}),
    ("2026-10-06", "Royal Ghost", {"hp": 1152, "damage": 263}), ("2026-10-06", "Goblin Barrel", {"first_hit": 0.3}),
    ("2026-10-06", "Lava Hound", {"damage": 71, "hit_speed": 1.5}), ("2026-10-06", "Ram Rider", {"damage": 271}),
    ("2026-10-06", "Wall Breakers", {"damage": 302}), ("2026-10-06", "X-Bow", {"damage": 61}),
    ("2026-10-06", "Three Musketeers", {"hp": 906}), ("2026-10-06", "Golden Knight", {"damage": 168, "dash_range": 5.0}),
    ("2026-10-19", "Cannon Cart", {"damage": 202}), ("2026-10-19", "Dart Goblin", {"damage": 143}),
    ("2026-10-19", "Minion Giant", {"damage": 153}), ("2026-10-19", "Flying Machine", {"damage": 179}),
    ("2026-10-19", "Void", {"damage_2_4": 307 * 3}), ("2026-10-19", "Skeleton Barrel", {"death_damage": 163}),
]

NUM = re.compile(r"-?\d+(?:\.\d+)?")


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "")
    total = re.search(r"\((\d+(?:\.\d+)?)\)", s)  # "122 x3 (366)": waves/ticks with their total
    if total and "x" in s:
        return float(total.group(1))
    m = NUM.search(s)
    return float(m.group()) if m else None


def first(rows, *keys):
    for k in keys:
        for r in rows:
            for rk, v in r.items():
                if rk.lower() == k.lower() and v not in ("", "Unknown", "N/A"):
                    return v
    return None


# Pages whose wiki infobox didn't parse; values from the same page's intro (Skeleton Dragons:
# "spawns two fast, area-damage, air-targeting ... air troops") and the in-game card.
INFOBOX_FALLBACK = {"Skeleton Dragons": {"Cost": "4", "Rarity": "Common", "Type": "Troop"}}
ROW_FALLBACK = {"Skeleton Dragons": {"Target": "Air & Ground", "Transport": "Air", "Count": "2"}}


def norm(name, page):
    rows = page["stats"] + [ROW_FALLBACK[name]] if name in ROW_FALLBACK else page["stats"]
    info = {**INFOBOX_FALLBACK.get(name, {}), **page["infobox"]}
    kind = (info.get("Type") or first(rows, "Type") or "").lower()
    c = {"name": name.replace("P.E.K.K.A.", "P.E.K.K.A"), "cost": num(info.get("Cost") or first(rows, "Cost")),
         "type": kind, "rarity": info.get("Rarity") or first(rows, "Rarity"),
         "target": first(rows, "Target"), "transport": first(rows, "Transport"),
         "speed": first(rows, "Speed"), "range": first(rows, "Range"),
         "hit_speed": num(first(rows, "Hit Speed")), "first_hit": num(first(rows, "First Hit Speed")),
         "deploy_time": num(first(rows, "Deploy Time")), "count": num(first(rows, "Count")),
         "hp": num(first(rows, "Hitpoints")),
         "damage": num(first(rows, "Royal Delivery Area Damage", "Area Damage", "Damage") if kind == "spell"
                       else first(rows, "Damage", "Area Damage")),
         "area_damage": num(first(rows, "Area Damage")), "ct_damage": num(first(rows, "Crown Tower Damage")),
         "radius": num(first(rows, "Radius", "Splash Radius")), "lifetime": num(first(rows, "Lifetime")),
         "death_damage": num(first(rows, "Death Damage")), "source": "wiki (fandom), level 11"}
    if kind == "spell" and name == "Void":
        for r in rows:
            for k, v in r.items():
                if k.startswith("Single Target Damage"):
                    c["damage_1"] = num(v)
                if k.startswith("2-4 Targets Damage"):
                    c["damage_2_4"] = num(v)
                if k.startswith("5 Or More"):
                    c["damage_5"] = num(v)
    rng = c["range"] or ""
    c["melee"] = rng.lower().startswith("melee") if rng else None
    c["range_tiles"] = num(rng)
    c["patches"], c["stale_wiki"] = [], {}
    wiki = dict(c)
    for date, card, vals in PATCHES:
        if card != c["name"]:
            continue
        c.update(vals)
        c["patches"].append(f"{date}: " + ", ".join(f"{k}={v}" for k, v in vals.items()))
    c["stale_wiki"] = {k: wiki[k] for k in c if k in wiki and wiki[k] is not None and k not in ("patches", "stale_wiki")
                       and isinstance(c[k], (int, float)) and float(wiki[k]) != float(c[k])}
    if c["name"] in CONFLICTS:
        c["conflict"] = CONFLICTS[c["name"]]
    sp = num(re.search(r"\((\d+)\)", c["speed"] or "") and re.search(r"\((\d+)\)", c["speed"]).group(1))
    c["speed_value"] = sp  # 45 slow, 60 medium, 90 fast, 120 very fast
    return c


# Burst damage spells, and the ones whose damage comes over time (still a kill if it all lands).
BURST = {"Arrows", "Zap", "Giant Snowball", "Royal Delivery", "Fireball", "Rocket", "Lightning",
         "Barbarian Barrel", "The Log", "Void"}
OVER_TIME = {"Poison": "over 8 s", "Earthquake": "over 3 s"}


def kills(spells, units):
    """Which units each damage spell kills outright at equal level (per unit, ignoring spawns
    and death effects). Ground-only spells skip air units."""
    out = {}
    for s in spells:
        if s["name"] not in BURST and s["name"] not in OVER_TIME:
            continue
        cases = {"": s.get("damage")}
        if s["name"] == "Void":
            cases = {" (1 target)": s.get("damage_1"), " (2-4 targets)": s.get("damage_2_4")}
        ground_only = (s.get("target") or "").strip().lower() == "ground"
        for label, dmg in cases.items():
            if not dmg:
                continue
            pool = [u for u in units if u.get("hp") and not (ground_only and (u.get("transport") or "").lower() == "air")]
            out[s["name"] + label] = {
                "damage": dmg, "when": OVER_TIME.get(s["name"], "instant"), "ground_only": ground_only,
                "kills": sorted(u["name"] for u in pool if u["hp"] <= dmg),
                "survives_barely": sorted(f"{u['name']} ({int(u['hp'])})" for u in pool if dmg < u["hp"] <= dmg * 1.25)}
    return out


TOWER_DAMAGE, TOWER_PERIOD = 109, 0.8  # Tower Princess, level 11 (wiki)


def tower_facts(units):
    """Princess tower shots needed per unit, and what a spell plus one tower shot finishes."""
    shots = {u["name"]: math.ceil(u["hp"] / TOWER_DAMAGE) for u in units if u.get("hp")}
    combos = {}
    for spell, dmg in (("Fireball", 688), ("Poison", 736), ("The Log", 268), ("Zap", 192), ("Arrows", 366)):
        combos[spell + " + 1 tower shot"] = sorted(n for n, u in ((u["name"], u) for u in units if u.get("hp"))
                                                  if dmg < u["hp"] <= dmg + TOWER_DAMAGE)
    return {"damage": TOWER_DAMAGE, "hit_period_s": TOWER_PERIOD, "range": 7.5,
            "shots_to_kill": dict(sorted(shots.items(), key=lambda kv: kv[1])), "spell_plus_one_shot": combos}


def main(src, dst):
    raw = json.load(open(src, encoding="utf-8"))
    cards = {}
    for name, page in raw.items():
        if not page["infobox"] and not page["stats"]:
            continue
        c = norm(name, page)
        if c["cost"] is None and c["type"] not in ("tower troop",):
            continue
        cards[c["name"]] = c
    spells = [c for c in cards.values() if c["type"] == "spell"]
    units = [c for c in cards.values() if c["type"] in ("troop",)]
    out = {"_about": "Level-11 (tournament standard) card facts. Base numbers: Clash Royale fandom wiki, "
                     "scraped 2026-11-03 (grade B: it lags patches). Every 2026 balance change from Supercell's "
                     "release notes is applied on top in date order and listed per card in 'patches' (grade A; "
                     "'sep*' = September items seen only via a digest of the official post, grade B). "
                     "'stale_wiki' keeps the wiki value a patch replaced.",
           "cards": cards, "spell_kills": kills(spells, units), "tower": tower_facts(units)}
    json.dump(out, open(dst, "w", encoding="utf-8"), indent=1)
    print("cards", len(cards))
    stale = {n: c["stale_wiki"] for n, c in cards.items() if c["stale_wiki"]}
    print(f"wiki values replaced by a newer official number on {len(stale)} cards:")
    for n, v in stale.items():
        print(f"   {n:18s} wiki {v} -> {dict((k, cards[n][k]) for k in v)}")
    for k, v in out["spell_kills"].items():
        print(f"{k:16s} {int(v['damage']):5d}  kills {len(v['kills']):2d}: {', '.join(v['kills'])[:150]}")
        if v["survives_barely"]:
            print(f"{'':22s} survives: {', '.join(v['survives_barely'])[:150]}")


if __name__ == "__main__":
    main(*sys.argv[1:])

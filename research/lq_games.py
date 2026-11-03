"""Per-game decks and results from a Liquipedia bracket page (saved parse JSON).

Usage: python lq_games.py PAGE_JSON OUT_JSON  -> games [{decks: [[8 cards], [8]], towers, results}],
plus card pick/win rates per deck played.
"""
import collections, json, re, sys

sys.stdout.reconfigure(encoding="utf-8")
TOWERS = {"Tower Princess", "Cannoneer", "Dagger Duchess", "Royal Chef"}
html = json.load(open(sys.argv[1], encoding="utf-8"))["parse"]["text"]["*"]
parts = html.split('brkts-popup-body-element brkts-popup-body-game"')[1:]
games = []
for part in parts:
    part = part.split("brkts-popup-body-element ")[0]
    imgs = re.findall(r'<img[^>]*alt="([^"]+)"', part)
    res = re.findall(r'data-label-type="result-(\w+)"', part)
    cards = [a for a in imgs if a not in TOWERS]
    towers = [a for a in imgs if a in TOWERS]
    if len(cards) == 16 and len(res) >= 2:
        games.append({"decks": [cards[:8], cards[8:]], "towers": towers, "results": res[:2]})
played, won = collections.Counter(), collections.Counter()
for g in games:
    for deck, r in zip(g["decks"], g["results"]):
        for c in deck:
            played[c] += 1
            won[c] += r == "win"
n = 2 * len(games)
table = [{"card": c, "played": k, "pick": round(100 * k / n, 1), "win": round(100 * won[c] / k, 1)}
         for c, k in played.most_common()]
json.dump({"games": games, "decks_played": n, "cards": table}, open(sys.argv[2], "w", encoding="utf-8"), indent=1)
print("games", len(games), "decks", n, "parts", len(parts))
print("; ".join(f"{t['card']} {t['pick']}% (W {t['win']}%)" for t in table[:45]))
tw = collections.Counter(t for g in games for t in g["towers"]); print(tw)

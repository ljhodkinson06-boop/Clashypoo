"""Card usage tables from Liquipedia CRL 2026 season statistics pages (saved parse JSON).

Usage: python lq_stats.py OUT_JSON PAGE_JSON...  -> {season title: [{section, total, cards: [...]}]}
"""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from wiki_cards import Tables

sys.stdout.reconfigure(encoding="utf-8")
out = {}
for path in sys.argv[2:]:
    page = json.load(open(path, encoding="utf-8"))["parse"]
    html = page["text"]["*"]
    heads = [(m.start(), re.sub(r"<[^>]+>|\[edit\]|\s+", " ", m.group(1)).strip())
             for m in re.finditer(r"<h[234][^>]*>(.*?)</h[234]>", html, re.S)]
    res = []
    for m in re.finditer(r"<table", html):
        sec = [h for p, h in heads if p < m.start()]
        tp = Tables(); tp.feed(html[m.start():html.find("</table>", m.start()) + 8])
        t = tp.tables[-1] if tp.tables else []
        if t and t[0][:3] == ["Card", "Played", "Pick rate"]:
            rows = [r for r in t[1:] if len(r) >= 5]
            picks = [int(r[1]) for r in rows]
            res.append({"section": " / ".join(sec[-2:]), "cards": [
                {"card": r[0], "played": int(r[1]), "pick": r[2], "wins": int(r[3]), "win": r[4]} for r in rows]})
    out[page["title"]] = res
    print("==", page["title"])
    for r in res:
        print("  [", r["section"], "]")
        print("   ", "; ".join(f"{c['card']} {c['pick']} (W {c['win']})" for c in r["cards"][:16]))
json.dump(out, open(sys.argv[1], "w", encoding="utf-8"), indent=1)

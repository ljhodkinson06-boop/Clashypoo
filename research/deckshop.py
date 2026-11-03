"""Scrape Deck Shop per-card data: win rate, deck-building roles, counters and synergies.

Base cards only (evo/hero forms appear in the lists but aren't scraped themselves). The
counters page is split by its <h2>/<h3> headings ("Counters to attacking X", "X attack
synergies", ...), never by the first matching word, which also occurs in <head>.
Usage: python deckshop.py CARD_LIST_HTML OUT_JSON
  CARD_LIST_HTML: a saved copy of https://www.deckshop.pro/card/list
"""
import json
import re
import sys
import time
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
BASE = "https://www.deckshop.pro/card/detail/"
CARD = re.compile(r'<a href="/card/detail/([a-z0-9-]+)"[^>]*>\s*<div[^>]*class="([^"]*)"[^>]*>\s*<img[^>]*alt="([^"]+)"')


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def text(s: str) -> str:
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))


def sections(page: str) -> dict:
    """{heading: [cards]} for every heading followed by a card list. Dimmed = not strong."""
    heads = [(m.start(), re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip())
             for m in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", page, re.S)]
    out = {}
    for (a, title), (b, _) in zip(heads, heads[1:] + [(len(page), "")]):
        cards = [{"card": m.group(3), "slug": m.group(1), "strong": "opacity" not in m.group(2)}
                 for m in CARD.finditer(page[a:b])]
        if cards:
            out[re.sub(r"\s+\d+\s*/\s*\d+$", "", title)] = cards
    return out


def main(list_html: str, out_path: str) -> None:
    slugs = sorted(set(re.findall(r'href="/card/detail/([a-z0-9-]+)"', open(list_html, encoding="utf-8").read())))
    slugs = [s for s in slugs if not s.startswith(("evo-", "hero-"))]
    data = {}
    for slug in slugs:
        try:
            det = fetch(BASE + slug)
            time.sleep(0.8)
            sec = sections(fetch(BASE + slug + "/synergies-and-counters"))
            time.sleep(0.8)
        except Exception as e:
            print("FAIL", slug, e)
            continue
        dt = text(det)
        name = re.search(r"<h1[^>]*>(.*?)</h1>", det, re.S)
        name = re.sub(r"<[^>]+>|\s+", " ", name.group(1)).strip() if name else slug
        wr = re.search(r"([\d.]+)% win rate", dt)
        roles = re.search(r"These roles and properties are used by Deck Shop to build and check decks\.(.*?)Support Deck Shop", dt)
        data[name] = {"slug": slug, "win_rate": float(wr.group(1)) if wr else None,
                      "roles": roles.group(1).strip() if roles else "",
                      "counters": [c for t, v in sec.items() if t.lower().startswith("counters to") for c in v],
                      "synergies": [c for t, v in sec.items() if "synerg" in t.lower() for c in v],
                      "sections": {t: len(v) for t, v in sec.items()}}
        print(f"ok {name}: wr {data[name]['win_rate']}, {data[name]['sections']}")
    json.dump(data, open(out_path, "w", encoding="utf-8"), indent=1)
    print("saved", len(data))


if __name__ == "__main__":
    main(*sys.argv[1:])

"""Pull every current Clash Royale card page from the fandom wiki API.

Saves, per card: infobox fields, the level-11 row of each stats table, the Strategy
section text and the dated history lines. Usage: python wiki_cards.py OUT_DIR
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
API = "https://clashroyale.fandom.com/api.php"

CARDS = """Minions|Archers|Knight|Spear Goblins|Goblins|Bomber|Skeletons|Barbarians|Electro Spirit|Skeleton Dragons|
Fire Spirit|Bats|Royal Recruits|Royal Giant|Ice Spirit|Berserker|Skeleton Barrel|Goblin Gang|Elite Barbarians|
Minion Horde|Firecracker|Rascals|Mini P.E.K.K.A.|Musketeer|Giant|Valkyrie|Mega Minion|Battle Ram|Wizard|
Flying Machine|Hog Rider|Minion Giant|Royal Hogs|Three Musketeers|Battle Healer|Ice Golem|Dart Goblin|Furnace|
Zappies|Goblin Demolisher|Heal Spirit|Suspicious Bush|Elixir Golem|Guards|Baby Dragon|Skeleton Army|Witch|
P.E.K.K.A.|Dark Prince|Prince|Balloon|Giant Skeleton|Rune Giant|Goblin Giant|Hunter|Golem|Electro Dragon|
Wall Breakers|Electro Giant|Bowler|Executioner|Cannon Cart|Mega Knight|Ram Rider|Electro Wizard|Inferno Dragon|
Sparky|Miner|Princess|Phoenix|Royal Ghost|Ice Wizard|Magic Archer|Bandit|Lava Hound|Night Witch|Lumberjack|Ronin|
Spirit Empress|Goblin Machine|Mother Witch|Fisherman|Golden Knight|Skeleton King|Boss Bandit|Archer Queen|
Mighty Miner|Monk|Little Prince|Goblinstein|Arrows|Zap|Giant Snowball|Royal Delivery|Fireball|Rocket|Earthquake|
Goblin Barrel|Vines|Lightning|Freeze|Barbarian Barrel|Poison|Goblin Curse|Rage|Void|Clone|Tornado|Mirror|The Log|
Graveyard|Cannon|Mortar|Tesla|Goblin Cage|Goblin Hut|Tombstone|Bomb Tower|Inferno Tower|Barbarian Hut|
Elixir Collector|X-Bow|Goblin Drill|Tower Princess|Cannoneer|Dagger Duchess|Royal Chef|
Card Evolution|Heroes|Champions|Basics of Battle|Elixir|King's Tower|Princess Towers|Ranked|Arenas"""


def get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "redirects": 1})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


class Tables(HTMLParser):
    """Collect every <table> as rows of cell text."""

    def __init__(self):
        super().__init__()
        self.tables, self._stack, self._cell, self._row = [], [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._stack.append([])
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._stack:
            if self._row:
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            self.tables.append(self._stack.pop())

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def strip_wikitext(t: str) -> str:
    t = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", "", t, flags=re.S)
    t = re.sub(r"\{\{[Cc]ard[Ll]ink\|([^}|]+)[^}]*\}\}", r"\1", t)
    for _ in range(3):
        t = re.sub(r"\{\{(?:[^{}]|\{[^{}]*\})*\}\}", lambda m: _tmpl(m.group(0)), t)
    t = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", t)
    t = re.sub(r"'''?", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(re.sub(r"[ \t]+", " ", t)).strip()


def _tmpl(s: str) -> str:
    """Keep the visible text of simple inline templates (links, numbers), drop the rest."""
    inner = s[2:-2]
    parts = inner.split("|")
    name = parts[0].strip().lower()
    if len(parts) > 1 and name in ("cardlink", "card", "link", "tooltip", "nowrap", "color", "colour", "pagelink"):
        return parts[1]
    if len(parts) > 1 and len(inner) < 60 and not name.startswith(("infobox", "card infobox", "quote")):
        return parts[-1]
    return ""


def sections(wikitext: str) -> dict:
    out, cur, buf = {}, "_intro", []
    for line in wikitext.splitlines():
        m = re.match(r"^(={2,4})\s*(.+?)\s*\1\s*$", line)
        if m:
            out[cur] = "\n".join(buf)
            cur, buf = m.group(2), []
        else:
            buf.append(line)
    out[cur] = "\n".join(buf)
    return out


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = [n.strip() for n in CARDS.replace("\n", "").split("|") if n.strip()]
    result = {}
    for name in names:
        try:
            wt = get({"action": "parse", "page": name, "prop": "wikitext"})["parse"]["wikitext"]["*"]
            ht = get({"action": "parse", "page": name, "prop": "text"})["parse"]["text"]["*"]
        except Exception as e:
            print("FAIL", name, e)
            continue
        info = dict(re.findall(r"\|\s*(\w+)\s*=\s*([^|}\n]+)", (re.search(r"\{\{Card Infobox(.*?)\}\}", wt, re.S)
                                                                or re.search(r"(.{0})", "")).group(1)))
        sec = sections(wt)
        strat = "\n".join(strip_wikitext(v) for k, v in sec.items() if "strateg" in k.lower() or k.lower() in
                          ("tips", "how to use", "basics", "elixir trades", "elixir"))
        intro = strip_wikitext(sec.get("_intro", ""))
        hist = [strip_wikitext(l) for l in wt.splitlines() if re.search(r"20(2[3-6])", l) and
                re.search(r"(increas|decreas|buff|nerf|reduc|changed|rework|added)", l, re.I)]
        tp = Tables()
        tp.feed(ht)
        tables = [t for t in tp.tables if len(t) >= 2 and len(t[0]) >= 2]
        lvl11 = []
        for t in tables:
            head = t[0]
            if head and head[0].lower().startswith("level"):
                row = next((r for r in t[1:] if r and r[0].strip() in ("11",)), None)
                if row:
                    lvl11.append(dict(zip(head, row)))
            elif len(t) == 2 and len(t[0]) == len(t[1]) and len(t[0]) <= 12:  # one-row stat tables
                lvl11.append(dict(zip(t[0], t[1])))
        result[name] = {"infobox": {k: v.strip() for k, v in info.items()}, "intro": intro[:1500],
                        "strategy": strat[:9000], "history_2023_26": hist[-25:], "stats": lvl11[:8],
                        "sections": [k for k in sec if k != "_intro"]}
        print(f"ok {name}: strategy {len(strat)} chars, {len(lvl11)} stat rows, {len(hist)} history")
        time.sleep(0.4)
    (out / "wiki_cards.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print("saved", len(result))


if __name__ == "__main__":
    main(sys.argv[1])

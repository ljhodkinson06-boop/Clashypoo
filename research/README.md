# Rebuilding the coach's card knowledge

These scripts produce [`data/knowledge/cards.json`](../data/knowledge/cards.json), the
per-card facts behind [COACHING.md](../COACHING.md) and the `card_info` MCP tool. Re-run
them after every balance update. Downloads are untrusted data: keep them in their own
folder (here `dl/`, outside the repo), never next to these scripts, and run Python with
`-I`.

```bash
# 1. Wiki: infobox, level-11 stat rows, placement notes for ~130 pages (~2 min)
python -I research/wiki_cards.py dl
# 2. Normalise + overlay the official 2026 patch numbers (edit PATCHES first) + spell kill tables
python -I research/build_cards.py dl/wiki_cards.json dl/cards_l11.json
# 3. Deck Shop win rates, roles, counters, synergies (~250 requests, ~5 min);
#    save https://www.deckshop.pro/card/list as dl/ds_cards.html first
python -I research/deckshop.py dl/ds_cards.html dl/deckshop.json
# 4. Merge into the repo
python -I research/merge_knowledge.py dl/cards_l11.json dl/deckshop.json data/knowledge/cards.json
```

Pro data from Liquipedia (its API allows one `parse` request per 30 s; send a descriptive
User-Agent). Save `api.php?action=parse&format=json&prop=text&page=<page>` responses, then:

```bash
python -I research/lq_stats.py dl/lq_usage.json dl/lq_s1_stats.json dl/lq_s2_stats.json   # season card tables
python -I research/lq_games.py dl/lq_event.json dl/lq_event_games.json                     # per-game decks + results
```

When you update `PATCHES` in `build_cards.py`, also update §6 of COACHING.md, then run
`pytest tests/test_knowledge.py`: it checks the coach's own card table
(`crharness/knowledge.py`) against the new costs and types.

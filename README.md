# Twelfth

**Who carries your passing game — and who can stand in.** A coach's question answered from one
Relate graph: cut a player's links, measure how much of the team's attacking supply disappears,
then find the squad member whose place in the network comes closest to his.

Live demo (runs the WebAssembly build of Relate in the page, nothing to install):
**https://infplabofficial.github.io/twelfth/**

![The passing network with a player selected, the share of supply that depends on him, and the ranked stand-ins](docs/screenshot.png)

---

## Use case

A club without a data department still asks one question every match week: *if our most important
passer is out, what actually breaks, and who in the squad can take his place?*

Shape charts show where a player stood. They do not answer what the team loses when his connections
are cut, and they cannot compare two players as **positions in a network**. Twelfth answers both
halves:

1. **What he carries.** The passing network is a flow network: pass counts are capacities, the
   defensive line is the source and the forward line is the sink. The max-flow through the graph is
   the team's attacking supply; remove one player's links and re-run it, and the difference is the
   share of the team's progression that depends on him. In South Korea's four 2022 World Cup matches
   the defence moves 444 units of supply into the forward line; 26% of it depends on Heung-Min Son and
   21% on the defensive midfielder In-Beom Hwang, whose 237 passes are the most in the squad.
2. **Who stands in.** Every player is also a vector: how much of his passing he makes from and
   receives into each of nine pitch zones. A vector index over that style retrieves the players who
   occupy the pitch the same way; the graph then re-ranks them by how much of the absent player's
   actual links they already hold. For In-Beom Hwang the answer is Woo-Young Jung — the other
   defensive midfielder: 0.88 style cosine, 84% of the same neighbours, covering 57% of his outgoing
   pass volume. By style cosine alone Jae-Sung Lee is the closer match (0.93 to 0.88); what puts the
   other defensive midfielder on top is the graph's view of who each player actually feeds.

The intended user is a grassroots or semi-pro coach or analyst with an event feed and a laptop, not a
platform team: the whole thing is one file and a static page, and it works offline on the touchline.

The relationships that matter:

- `(:Player)-[:PASSED_TO {passes, progressive, shot_assists, matches}]->(:Player)` — who looks for
  whom, and how often. The network, the flows and the stand-in ranking all live here.
- `(:Player)-[:OPERATED_IN {made, received}]->(:Zone)` — the nine-zone style profile each player's
  vector is built from.
- `(:Player)-[:APPEARED_IN {minutes, started}]->(:Match)` — who was actually on the pitch, and for how
  long, so a five-minute substitute cannot outrank a starter.
- `(:Competition)-[:HAS_MATCH]->(:Match)`, `(:Team)-[:PLAYED]->(:Match)` — the season the squad was
  chosen from.

## How it uses Relate

- **Mode: single file.** The app opens `data/twelfth.rl`, one file that holds the whole graph, with
  `relate.connect(..., read_only=True)`. The browser demo uses the WebAssembly build with an
  in-memory store, seeded from `data/seed.cypher`.
- **Why this mode:** a club's analyst has no server to run and no DBA. One file can be mailed to the
  head coach, kept beside the video, or committed per match week; opening it read-only means the
  Cypher console on the page can run anything without a write slipping through. The same graph, the
  same statements, works in a process (`relate-db`), in the browser (WASM), or from the `relate` CLI.
- **What the graph models:** players, the passes between them with their counts and qualities, the
  nine pitch zones each player operates in, the matches each appeared in, and the competition above
  them. 21 players, 261 weighted links, 1,872 passes, 4 matches, 9 zones.

Relate features the app leans on:

| Feature | Where |
| --- | --- |
| Cypher over weighted relationships | the network, the link-share queries, the zone profile |
| `CREATE VECTOR INDEX` + `db.index.vector.queryNodes` | stand-in retrieval by style cosine |
| Variables, maps and lists as parameters | every statement in `twelfth/server.py` and `docs/app.js` |
| Single-file store, read-only open | `data/twelfth.rl`, opened by `python -m twelfth serve` |
| WebAssembly build in a module worker | `docs/worker.js`, `docs/wasm/` |
| `executeScript` | the browser demo replays `data/seed.cypher` in one call |
| MCP over the same store | `relate serve --mcp stdio --database ./data/twelfth.rl --read-only` lets a coding agent ask the squad's graph directly |

## Setup and run

Prerequisites: Python 3.9+ and `pip`. Nothing else — no Node, no Docker, no Neo4j server.

```bash
pip install -r requirements.txt      # relate-db 1.6.0 (the engine is in the wheel)
python -m twelfth serve             # http://127.0.0.1:8000
```

The committed store `data/twelfth.rl` is all the app needs. Open the address, click a player on the
pitch, and the supply number, the stand-in ranking and the link proof are computed from the graph in
front of you. The **Cypher console** tab runs any statement against the same read-only store.

Rebuild the graph from the open data (optional):

```bash
python -m twelfth fetch    # StatsBomb open data → data/team.json (network, ~12 MB of raw JSON)
python -m twelfth build    # data/team.json → data/twelfth.rl
python -m twelfth seed     # data/twelfth.rl → data/seed.cypher (what the browser replays)
```

Or stay in the CLI, with the single binary:

```bash
curl -sSfL https://relatedb.ai/install.sh | bash
relate --database ./data/twelfth.rl --read-only --mode table \
  "MATCH (p:Player) RETURN p.name AS player, p.passes AS passes ORDER BY passes DESC LIMIT 5"
```

### The queries that carry the idea

Stand-ins, retrieved through the vector index and filtered to the same role:

```cypher
MATCH (p:Player {name: $name})
CALL db.index.vector.queryNodes('player_style', $k, p.style) YIELD node, score
WHERE node.role = p.role AND node.name <> p.name
RETURN node.name AS name, score ORDER BY score DESC
```

Links only one player holds — the passes a stand-in would have to invent:

```cypher
MATCH (p:Player {name: $name})-[r:PASSED_TO]->(target:Player)
OPTIONAL MATCH (other:Player)-[o:PASSED_TO]->(target) WHERE other.name <> p.name
WITH target, r.passes AS his, coalesce(sum(o.passes), 0) AS others
RETURN target.name AS target, his, others, round(toFloat(his) / (his + others), 2) AS share
ORDER BY his DESC
```

The supply number itself is a max-flow over `:PASSED_TO` (capacities = `r.passes`) from the
defensive line to the forward line, recomputed with one player's links cut. It runs in the page
(`docs/app.js`, `maxFlow`) on the edges the graph returns, for every player on load.

## Where the data lives

- **The persistent store: [`data/twelfth.rl`](data/twelfth.rl)** — one file, 160 KB, the whole graph,
  committed to this repository. Judges can open it with `relate --database ./data/twelfth.rl`
  or with `python -m twelfth serve` and explore it immediately.
- `data/team.json` — the compact event data the store is built from (4 matches, 1,872 passes).
- `data/seed.cypher` — the same graph as 445 readable `CREATE` statements; the browser demo replays
  it into WebAssembly, and `relate query --database ./graph.rl < data/seed.cypher` rebuilds it anywhere.

## Repository map

```
twelfth/statsbomb.py      fetch and compact StatsBomb open data
twelfth/model.py          build the Relate store (schema, aggregation, style vectors, vector index)
twelfth/export_cypher.py  store → seed.cypher
twelfth/server.py         local server: static page + one read-only /api/query endpoint
docs/                     the app itself (index.html, app.js, worker.js, wasm/)
tests/                    store, query and seed-replay tests
```

## Tests

```bash
python -m pytest tests -q
```

The tests rebuild the store from `data/team.json`, check the graph's counts against the raw event
data, run the vector index and the link-share query, and replay `data/seed.cypher` into a fresh
in-memory store to prove the browser demo and the `.rl` file hold the same graph.

## Data and attribution

Event data is **StatsBomb Open Data** (competition 43, season 106 — FIFA World Cup 2022), used under
StatsBomb's open-data terms: free for public research and non-commercial use, attribution required.
All match data in this project is StatsBomb's. Coordinates are StatsBomb's 120×80 grid, where a
team's own left touchline is `y = 0` — verified here: in these four matches the left back's passes
sit at mean `y` 7.6 and the right back's at 72.1.

Not affiliated with, endorsed by, or sponsored by StatsBomb, Neo4j, or any club or federation.

## AI tools

This project was built with an AI assistant: it wrote the code and the text with the author, and
the graph is generated from real StatsBomb data rather than invented. No language model runs inside
the app — the stand-in ranking is a vector index and Cypher, and the supply number is max-flow. There
are no paid services to configure and no API keys to supply.

## License

MIT — see [LICENSE](LICENSE). The bundled `docs/wasm/` build of Relate is Apache-2.0, from
`@relate/relate-wasm` 1.6.0.

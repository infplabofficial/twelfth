# Working in this repository

Twelfth is a coach's passing-graph app on **Relate by Neo4j** (relatedb.ai), the embedded Cypher
graph engine. If you are an agent asked to change or query it, read this first.

## relate

relate is an embedded Cypher graph database; there is no server to start.

- Install the CLI: `curl -sSfL https://relatedb.ai/install.sh | bash` (installs to `~/.local/bin`)
- Python client: `pip install relate-db` (the engine ships in the wheel; `import relate`)
- Check: `relate --version`
- Query the committed store, read-only:
  `relate --database ./data/twelfth.rl --read-only --mode table "MATCH (p:Player) RETURN p.name, p.passes ORDER BY p.passes DESC LIMIT 5"`
- Bind values as `$parameters` (`--param name=value`); never paste values into the statement.

## The graph

`data/twelfth.rl` is the whole store, one file:

- `(:Player {name, id, position, role, minutes, passes, receives, progressive, shot_assists, avg_x, avg_y, style})`
- `(:Player)-[:PASSED_TO {passes, progressive, shot_assists, matches}]->(:Player)`
- `(:Player)-[:OPERATED_IN {made, received}]->(:Zone {name, third, lane})` — nine pitch zones
- `(:Player)-[:APPEARED_IN {minutes, started}]->(:Match)`
- `(:Competition)-[:HAS_MATCH]->(:Match)`, `(:Team)-[:PLAYED]->(:Match)`

`style` is an 18-value vector (nine zones made, nine received, normalised) with a vector index named
`player_style`. Coordinates are StatsBomb's 120×80 grid; a team's own left touchline is `y = 0`.

## Where things run

- `python -m twelfth serve` — the local app and its read-only `/api/query` endpoint (`twelfth/server.py`)
- `docs/` — the same page for the hosted demo; it replays `docs/seed.cypher` into the WebAssembly
  build of relate in a module worker (`docs/worker.js`)
- `data/team.json` is the source of truth for the graph; `python -m twelfth build` regenerates the
  store, `python -m twelfth seed` regenerates `data/seed.cypher` and `docs/seed.cypher`
- Tests: `python -m pytest tests -q`

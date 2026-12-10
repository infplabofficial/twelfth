## Inspiration

I play amateur football and I spend my weekdays around coaches at the grassroots level. Every match week the same question comes up in a group chat: *our best passer is out — what actually breaks, and who steps in?*

The tools that answer it are built for clubs with a data department. A shape chart tells you where a player stood. It does not tell you what the team loses when his connections are cut, and it cannot say which squad member sits in the same place in the network. That is a graph question, and it should not need a server, a cluster, or a subscription to answer.

## What it does

Twelfth turns a team's passing into a graph and answers both halves of that question in one screen.

**1. What he carries.** The pass network is a flow network: pass counts are edge capacities, the defensive line is the source and the forward line is the sink. The max-flow through the graph is the team's attacking supply. Cut one player's links and re-run it; the difference is the share of the team's progression that depends on him. In South Korea's four 2022 World Cup matches the defence moves 444 units of supply into the forward line. 26% of it depends on Heung-Min Son; 21% on the defensive midfielder In-Beom Hwang, whose 237 passes are the most in the squad.

**2. Who stands in.** Every player is also an 18-dimension vector: how much of his passing he makes from and receives into each of the nine pitch zones. A vector index over that style retrieves the players who occupy the pitch the same way, and the graph then re-ranks them by how much of the absent player's real links they already hold. For In-Beom Hwang the answer is Woo-Young Jung, the other defensive midfielder: 0.88 style cosine, 84% of the same neighbours, covering 57% of his outgoing pass volume. Style cosine alone prefers Jae-Sung Lee (0.93); what moves the other defensive midfielder to the top is the graph's view of who each player actually feeds.

Clicking a stand-in draws his links over the selected player's, states how many targets they share, and lists the targets the absent player supplies most of the ball to — the passes a replacement would have to invent.

## How it uses Relate

- **Mode: single file.** The app opens `data/twelfth.rl` — the whole graph in one file — with `relate.connect(..., read_only=True)`. The committed store is in the repository, so judges can clone it and query immediately.
- **Why this mode:** the user is an analyst with a laptop, not a platform team. One file can be mailed to the head coach, kept beside the video, or committed per match week. Opening it read-only lets the built-in Cypher console run any statement without a write slipping through.
- **The graph:** `(:Player)-[:PASSED_TO {passes, progressive, shot_assists, matches}]->(:Player)`, `(:Player)-[:OPERATED_IN {made, received}]->(:Zone)` over nine zones, `(:Player)-[:APPEARED_IN {minutes, started}]->(:Match)`, and the competition and team above them. 21 players, 261 weighted links from 1,872 passes, 4 matches.
- **Vector search inside the graph:** `CREATE VECTOR INDEX player_style` over the `style` property, queried with `db.index.vector.queryNodes(...)` filtered to the same role. No embedding service: the vector is computed from the player's own passing, so the app runs with no API key.
- **Also used:** `executeScript` to replay `seed.cypher` in the browser, parameters for every value, and the WebAssembly build of the same engine in a module worker, so the hosted demo is the real database, not a mock.

## How I built it

Python and `relate-db` for the pipeline: `python -m twelfth fetch` compacts StatsBomb open data, `build` writes the store, `seed` exports the same graph as 445 readable Cypher statements. The app is a static page with no framework and no build step, served either by a small Python server (`python -m twelfth serve`, one read-only `/api/query` endpoint) or straight from GitHub Pages on the WebAssembly build. The max-flow and the stand-in ranking run in the page over the edges the graph returns, so every number on screen can be traced to a Cypher result.

## Challenges

- **Antiparallel edges.** Football passing is symmetric: A→B 45 passes and B→A 42 exist at once. The flow implementation keeps both directions' residual capacity straight, or the supply numbers drift.
- **Dense graphs hide nothing.** Every player shares most neighbours with every other, so plain neighbour overlap ranks badly. Weighting by the volume each target actually receives is what makes the ranking agree with what a coach sees.
- **Labels on a crowded pitch.** Eight players land within twenty units of each other; labels are placed greedily against the other labels and the other players so the middle of the network stays readable.

## What I learned

The interesting part of "graph" here is not storage, it is *measurement*: a share of supply and a ranking of replacements are both statements about paths. Relate's single-file store is what makes that usable at a grassroots club — the analysis ships with the data instead of behind an API.

## What's next

The same store per opponent, to ask which of your links their pressing cuts; a season-long store to see a player's share drift; and a phone-sized layout for the touchline.

## Data and attribution

Match data is **StatsBomb Open Data** (FIFA World Cup 2022, competition 43 season 106), used under StatsBomb's open-data terms. All match data is StatsBomb's; the analysis, the graph and the app are mine. Not affiliated with StatsBomb, Neo4j or any club.

## AI tools

Built with an AI assistant (code and text written together with it). The graph is generated from real StatsBomb data rather than invented, and no language model runs inside the app — the stand-in ranking is a vector index plus Cypher, and the supply number is max-flow.

# 90-second demo (screen recording, no narration needed)

If you want a demo video alongside the live demo, this is the whole recording. Record the
screen at https://infplabofficial.github.io/twelfth/ — nothing to launch, the page runs the
WebAssembly build of Relate itself.

| Time | What to show | What it proves |
| --- | --- | --- |
| 0:00–0:10 | The landing view, "Start here" list on the right. | 21 players, 261 links, 4 matches — the whole 2022 World Cup squad as one graph. |
| 0:10–0:30 | Click **In-Beom Hwang** (20.5% in the list). Point at the green links leaving him. | The graph is live; clicking a player highlights every link he holds. |
| 0:30–0:45 | Read the big number: **20.5%**, and the line under it (444 → 353). | The share of the team's defensive-to-forward supply that depends on him (max-flow, recomputed without his links). |
| 0:45–1:05 | Point at the ranked stand-ins: **Woo-Young Jung** 81 (style 0.88 · shared links 0.84 · covers 57%), then **Jae-Sung Lee** 74 (style 0.93). | The vector index finds similar profiles; the graph's shared links change who wins. |
| 1:05–1:20 | Click **Woo-Young Jung**. Blue dashed links appear. Scroll to "Where he is the main supplier". | The comparison: who he already feeds, and which targets depend mostly on the absent player. |
| 1:20–1:30 | Open the **Cypher console** tab, run "Vector index: style neighbours". | It is the real engine: any Cypher runs against the same graph, read-only. |

Tips: hide the bookmarks bar, use a 1600×900 window, and keep the mouse still while talking or
while the text is on screen. If you add captions, keep them in English — the judges are the
Neo4j team.

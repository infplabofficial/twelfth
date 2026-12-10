"""Write the store back out as plain Cypher.

`data/seed.cypher` is the same graph the `.rl` store holds, as CREATE statements a
person can read and the browser demo can replay into its WebAssembly store.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import relate


def _literal(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key}: {_literal(item)}" for key, item in value.items()) + "}"
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"


def _props(row: dict, skip: tuple[str, ...] = ()) -> str:
    return "{" + ", ".join(f"{key}: {_literal(value)}" for key, value in row.items() if key not in skip) + "}"


def export(store_path: str = "data/twelfth.rl", out_path: str = "data/seed.cypher") -> None:
    """Write the store as Cypher. The browser demo needs its own copy under docs/."""
    conn = relate.connect(store_path, read_only=True)
    lines = [
        "// Twelfth — the whole graph, as Cypher.",
        "// Replay it into any relate store:  relate query --database ./graph.rl < data/seed.cypher",
        "",
        "CREATE CONSTRAINT player_name IF NOT EXISTS FOR (p:Player) REQUIRE p.name IS UNIQUE;",
        "CREATE CONSTRAINT match_id IF NOT EXISTS FOR (m:Match) REQUIRE m.id IS UNIQUE;",
        "CREATE CONSTRAINT zone_name IF NOT EXISTS FOR (z:Zone) REQUIRE z.name IS UNIQUE;",
        "CREATE VECTOR INDEX player_style IF NOT EXISTS FOR (p:Player) ON (p.style) "
        "OPTIONS {indexConfig: {`vector.dimensions`: 18, `vector.similarity_function`: 'cosine'}};",
        "",
    ]

    for row in conn.execute(
        "MATCH (c:Competition) RETURN c.name AS name, c.season AS season"
    ):
        lines.append(f"CREATE (:Competition {_props(dict(row))});")
    for row in conn.execute("MATCH (t:Team) RETURN t.name AS name"):
        lines.append(f"CREATE (:Team {_props(dict(row))});")
    for row in conn.execute(
        "MATCH (z:Zone) RETURN z.name AS name, z.third AS third, z.lane AS lane, "
        "z.x0 AS x0, z.y0 AS y0, z.x1 AS x1, z.y1 AS y1 ORDER BY z.name"
    ):
        lines.append(f"CREATE (:Zone {_props(dict(row))});")
    for row in conn.execute(
        "MATCH (m:Match) RETURN m.id AS id, m.date AS date, m.stage AS stage, m.venue AS venue, "
        "m.opponent AS opponent, m.home AS home, m.score_for AS score_for, m.score_against AS score_against "
        "ORDER BY m.date"
    ):
        lines.append(f"CREATE (:Match {_props(dict(row))});")
    for row in conn.execute(
        "MATCH (p:Player) RETURN p.name AS name, p.id AS id, p.position AS position, p.role AS role, "
        "p.minutes AS minutes, p.appearances AS appearances, p.starts AS starts, p.passes AS passes, "
        "p.receives AS receives, p.progressive AS progressive, p.shot_assists AS shot_assists, "
        "p.avg_x AS avg_x, p.avg_y AS avg_y, p.style AS style ORDER BY p.name"
    ):
        lines.append(f"CREATE (:Player {_props(dict(row))});")

    lines.append("")
    for row in conn.execute("MATCH (c:Competition)-[:HAS_MATCH]->(m:Match) RETURN m.id AS id"):
        lines.append(f"MATCH (c:Competition), (m:Match {{id: {_literal(dict(row)['id'])}}}) CREATE (c)-[:HAS_MATCH]->(m);")
    for row in conn.execute("MATCH (t:Team)-[:PLAYED]->(m:Match) RETURN m.id AS id"):
        lines.append(f"MATCH (t:Team), (m:Match {{id: {_literal(dict(row)['id'])}}}) CREATE (t)-[:PLAYED]->(m);")

    lines.append("")
    for row in conn.execute(
        "MATCH (p:Player)-[r:APPEARED_IN]->(m:Match) RETURN p.name AS player, m.id AS match, "
        "r.minutes AS minutes, r.started AS started ORDER BY p.name, m.date"
    ):
        item = dict(row)
        lines.append(
            f"MATCH (p:Player {{name: {_literal(item['player'])}}}), (m:Match {{id: {_literal(item['match'])}}}) "
            f"CREATE (p)-[:APPEARED_IN {{minutes: {_literal(item['minutes'])}, started: {_literal(item['started'])}}}]->(m);"
        )

    lines.append("")
    for row in conn.execute(
        "MATCH (a:Player)-[r:PASSED_TO]->(b:Player) RETURN a.name AS source, b.name AS target, "
        "r.passes AS passes, r.progressive AS progressive, r.shot_assists AS shot_assists, r.matches AS matches "
        "ORDER BY passes DESC"
    ):
        item = dict(row)
        props = {key: item[key] for key in ("passes", "progressive", "shot_assists", "matches")}
        lines.append(
            f"MATCH (a:Player {{name: {_literal(item['source'])}}}), (b:Player {{name: {_literal(item['target'])}}}) "
            f"CREATE (a)-[:PASSED_TO {_props(props)}]->(b);"
        )

    lines.append("")
    for row in conn.execute(
        "MATCH (p:Player)-[r:OPERATED_IN]->(z:Zone) RETURN p.name AS player, z.name AS zone, "
        "r.made AS made, r.received AS received ORDER BY p.name, z.name"
    ):
        item = dict(row)
        lines.append(
            f"MATCH (p:Player {{name: {_literal(item['player'])}}}), (z:Zone {{name: {_literal(item['zone'])}}}) "
            f"CREATE (p)-[:OPERATED_IN {{made: {_literal(item['made'])}, received: {_literal(item['received'])}}}]->(z);"
        )

    conn.close()
    text = "\n".join(lines) + "\n"
    targets = [out_path]
    # the hosted demo can only read files inside docs/, so it carries a copy
    docs_copy = str(Path(out_path).parent / ".." / "docs" / "seed.cypher")
    if os.path.isdir(os.path.join(os.path.dirname(out_path), "..", "docs")):
        targets.append(os.path.normpath(docs_copy))
    for target in targets:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"wrote {target}: {len(lines)} lines")


if __name__ == "__main__":
    export(*(sys.argv[1:] or []))

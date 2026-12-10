"""Build the Relate store from the compact StatsBomb file.

Graph model
-----------
    (:Competition {name, season})-[:HAS_MATCH]->(:Match)
    (:Team {name})-[:PLAYED]->(:Match)
    (:Player)-[:APPEARED_IN {minutes, started}]->(:Match)
    (:Player)-[:PASSED_TO {passes, progressive, shot_assists, matches}]->(:Player)
    (:Player)-[:OPERATED_IN {made, received}]->(:Zone)
    (:Match {id, date, stage, venue, opponent, home, score_for, score_against})

`Player.style` is an 18-value vector: how much of a player's passing is made from
and received into each of the nine pitch zones, normalised. It is the input to
the vector index that finds a player's structural stand-in.

One `.rl` file holds the whole graph, so the store travels with the repository
and the browser demo can be seeded from the same data.
"""

from __future__ import annotations

import json
import os
from collections import Counter

import relate

THIRDS = [("own", 0.0, 40.0), ("middle", 40.0, 80.0), ("final", 80.0, 120.0)]
# StatsBomb open data puts a team's own left touchline at y = 0: in these four
# matches the left back's passes sit at mean y 7.6 and the right back's at 72.1.
LANES = [("left", 0.0, 80 / 3), ("centre", 80 / 3, 160 / 3), ("right", 160 / 3, 80.0)]


def zone_of(x: float, y: float) -> str:
    third = next(name for name, lo, hi in THIRDS if lo <= x < hi or (name == "final" and x >= hi))
    lane = next(name for name, lo, hi in LANES if lo <= y < hi or (name == "right" and y >= hi))
    return f"{third}-{lane}"


def zone_names() -> list[str]:
    return [f"{third}-{lane}" for third, _, _ in THIRDS for lane, _, _ in LANES]


def role_of(position: str) -> str:
    value = position.lower()
    if "goalkeeper" in value:
        return "GK"
    if "back" in value:
        return "DEF"
    if "forward" in value or "wing" in value or "striker" in value:
        return "FWD"
    return "MID"


def style_vector(made: Counter, received: Counter) -> list[float]:
    names = zone_names()
    made_total = sum(made.values()) or 1
    received_total = sum(received.values()) or 1
    return [round(made[n] / made_total, 4) for n in names] + [
        round(received[n] / received_total, 4) for n in names
    ]


def build(compact_path: str = "data/team.json", store_path: str = "data/twelfth.rl") -> None:
    with open(compact_path, encoding="utf-8") as handle:
        data = json.load(handle)
    if os.path.exists(store_path):
        os.remove(store_path)

    conn = relate.connect(store_path)
    conn.execute("CREATE CONSTRAINT player_name IF NOT EXISTS FOR (p:Player) REQUIRE p.name IS UNIQUE")
    conn.execute("CREATE CONSTRAINT match_id IF NOT EXISTS FOR (m:Match) REQUIRE m.id IS UNIQUE")
    conn.execute("CREATE CONSTRAINT zone_name IF NOT EXISTS FOR (z:Zone) REQUIRE z.name IS UNIQUE")
    conn.execute(
        "CREATE VECTOR INDEX player_style IF NOT EXISTS FOR (p:Player) ON (p.style) "
        "OPTIONS {indexConfig: {`vector.dimensions`: 18, `vector.similarity_function`: 'cosine'}}"
    )

    conn.execute(
        "CREATE (:Competition {name: $name, season: $season})",
        {"name": data["competition"], "season": data["season"]},
    )
    conn.execute("CREATE (:Team {name: $name})", {"name": data["team"]})

    for third, lo, hi in THIRDS:
        for lane, ylo, yhi in LANES:
            conn.execute(
                "CREATE (:Zone {name: $name, third: $third, lane: $lane, x0: $x0, y0: $y0, x1: $x1, y1: $y1})",
                {
                    "name": f"{third}-{lane}",
                    "third": third,
                    "lane": lane,
                    "x0": lo,
                    "x1": hi,
                    "y0": ylo,
                    "y1": yhi,
                },
            )

    players: dict[str, dict] = {}
    passes: Counter = Counter()
    progressive: Counter = Counter()
    shot_assists: Counter = Counter()
    edge_matches: dict[tuple[str, str], set] = {}
    made: dict[str, Counter] = {}
    received: dict[str, Counter] = {}
    for match in data["matches"]:
        conn.execute(
            "MATCH (c:Competition), (t:Team) "
            "CREATE (m:Match {id: $id, date: $date, stage: $stage, venue: $venue, "
            "opponent: $opponent, home: $home, score_for: $score_for, score_against: $score_against}) "
            "CREATE (c)-[:HAS_MATCH]->(m) CREATE (t)-[:PLAYED]->(m)",
            {
                "id": match["id"],
                "date": match["date"],
                "stage": match["stage"],
                "venue": match["venue"],
                "opponent": match["opponent"],
                "home": match["home"],
                "score_for": match["score_for"],
                "score_against": match["score_against"],
            },
        )
        for name, info in match["players"].items():
            player = players.setdefault(
                name,
                {
                    "name": name,
                    "id": info["id"],
                    "position": info["position_seen"],
                    "role": role_of(info["position_seen"]),
                    "minutes": 0,
                    "appearances": 0,
                    "starts": 0,
                    "passes": 0,
                    "receives": 0,
                    "progressive": 0,
                    "shot_assists": 0,
                    "avg_x": 0.0,
                    "avg_y": 0.0,
                    "_sx": 0.0,
                    "_sy": 0.0,
                },
            )
            player["minutes"] += info["minutes"]
            player["appearances"] += 1
            player["starts"] += 1 if info["started"] else 0
            conn.execute(
                "MATCH (p:Player {name: $name}) MATCH (m:Match {id: $match}) "
                "CREATE (p)-[:APPEARED_IN {minutes: $minutes, started: $started}]->(m)",
                {"name": name, "match": match["id"], "minutes": info["minutes"], "started": info["started"]},
            )
        for item in match["passes"]:
            key = (item["from"], item["to"])
            passes[key] += 1
            progressive[key] += 1 if item["progressive"] else 0
            shot_assists[key] += 1 if item["shot_assist"] else 0
            edge_matches.setdefault(key, set()).add(match["id"])
            made.setdefault(item["from"], Counter())[zone_of(item["x"], item["y"])] += 1
            received.setdefault(item["to"], Counter())[zone_of(item["ex"], item["ey"])] += 1
            player = players[item["from"]]
            player["passes"] += 1
            player["progressive"] += 1 if item["progressive"] else 0
            player["shot_assists"] += 1 if item["shot_assist"] else 0
            player["_sx"] += item["x"]
            player["_sy"] += item["y"]
            if item["to"] in players:
                players[item["to"]]["receives"] += 1

    for name, player in players.items():
        player["avg_x"] = round(player["_sx"] / player["passes"], 2) if player["passes"] else 0.0
        player["avg_y"] = round(player["_sy"] / player["passes"], 2) if player["passes"] else 0.0
        vector = style_vector(made.get(name, Counter()), received.get(name, Counter()))
        conn.execute(
            "CREATE (p:Player {id: $id, name: $name, position: $position, role: $role, minutes: $minutes, "
            "appearances: $appearances, starts: $starts, passes: $passes, receives: $receives, "
            "progressive: $progressive, shot_assists: $shot_assists, avg_x: $avg_x, avg_y: $avg_y, style: $style})",
            {
                "id": player["id"],
                "name": name,
                "position": player["position"],
                "role": player["role"],
                "minutes": player["minutes"],
                "appearances": player["appearances"],
                "starts": player["starts"],
                "passes": player["passes"],
                "receives": player["receives"],
                "progressive": player["progressive"],
                "shot_assists": player["shot_assists"],
                "avg_x": player["avg_x"],
                "avg_y": player["avg_y"],
                "style": vector,
            },
        )
        for zone_name, count in made.get(name, Counter()).items():
            conn.execute(
                "MATCH (p:Player {name: $player}) MATCH (z:Zone {name: $zone}) "
                "CREATE (p)-[:OPERATED_IN {made: $made, received: $received}]->(z)",
                {
                    "player": name,
                    "zone": zone_name,
                    "made": count,
                    "received": received.get(name, Counter()).get(zone_name, 0),
                },
            )

    for (source, target), count in passes.items():
        conn.execute(
            "MATCH (a:Player {name: $from}) MATCH (b:Player {name: $to}) "
            "CREATE (a)-[:PASSED_TO {passes: $passes, progressive: $progressive, shot_assists: $shot_assists, "
            "matches: $matches}]->(b)",
            {
                "from": source,
                "to": target,
                "passes": count,
                "progressive": progressive[(source, target)],
                "shot_assists": shot_assists[(source, target)],
                "matches": len(edge_matches[(source, target)]),
            },
        )

    conn.close()
    print(f"built {store_path}: {len(players)} players, {len(passes)} pass relationships")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data/team.json")
    parser.add_argument("--store", default="data/twelfth.rl")
    args = parser.parse_args()
    build(args.data, args.store)

"""The store, its queries, and the seed the browser replays."""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import relate  # noqa: E402

from twelfth import export_cypher, model  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "team.json")
STORE = os.path.join(ROOT, "data", "twelfth.rl")


@pytest.fixture(scope="module")
def conn():
    connection = relate.connect(STORE, read_only=True)
    yield connection
    connection.close()


@pytest.fixture(scope="module")
def raw():
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def count(conn, statement, params=None):
    return conn.execute(statement, params or {}).single()["n"]


def test_graph_counts_match_the_event_data(conn, raw):
    passes = sum(len(match["passes"]) for match in raw["matches"])
    players = {name for match in raw["matches"] for name in match["players"]}
    assert count(conn, "MATCH (p:Player) RETURN count(p) AS n") == len(players)
    assert count(conn, "MATCH (m:Match) RETURN count(m) AS n") == len(raw["matches"])
    assert count(conn, "MATCH (z:Zone) RETURN count(z) AS n") == 9
    assert count(conn, "MATCH ()-[r:PASSED_TO]->() RETURN count(r) AS n") <= passes
    # every pass in the compact file has a sender and a recipient who are in the squad
    for match in raw["matches"]:
        for item in match["passes"]:
            assert item["from"] in players and item["to"] in players


def test_pass_volumes_survive_the_aggregation(conn, raw):
    expected = {}
    for match in raw["matches"]:
        for item in match["passes"]:
            key = (item["from"], item["to"])
            expected[key] = expected.get(key, 0) + 1
    stored = {
        (row["source"], row["target"]): row["passes"]
        for row in conn.execute(
            "MATCH (a:Player)-[r:PASSED_TO]->(b:Player) RETURN a.name AS source, b.name AS target, r.passes AS passes"
        )
    }
    assert stored == expected


def test_totals_line_up(conn, raw):
    made = count(conn, "MATCH (p:Player) RETURN sum(p.passes) AS n")
    every_pass = sum(len(match["passes"]) for match in raw["matches"])
    assert made == every_pass


def test_style_vector_is_a_normalised_profile(conn):
    rows = conn.execute("MATCH (p:Player) RETURN p.name AS name, p.style AS style, p.role AS role, p.passes AS passes").fetchall()
    roles = set()
    for row in rows:
        style = row["style"]
        assert len(style) == 18
        if row["passes"] == 0:  # appeared, never passed: nothing to normalise
            assert sum(style) == 0
            continue
        assert abs(sum(style[:9]) - 1) < 0.02, row["name"]
        assert abs(sum(style[9:]) - 1) < 0.02, row["name"]
        roles.add(row["role"])
    assert roles == {"GK", "DEF", "MID", "FWD"}


def test_vector_index_finds_a_role_twin(conn):
    rows = conn.execute(
        "MATCH (p:Player {name: $name}) "
        "CALL db.index.vector.queryNodes('player_style', 6, p.style) YIELD node, score "
        "WHERE node.role = p.role AND node.name <> p.name "
        "RETURN node.name AS name ORDER BY score DESC",
        {"name": "In-Beom Hwang"},
    ).fetchall()
    assert rows, "the vector index returned no same-role candidate"
    assert "Woo-Young Jung" in [row["name"] for row in rows]


def test_link_share_query_returns_a_share(conn):
    rows = conn.execute(
        "MATCH (p:Player {name: $name})-[r:PASSED_TO]->(target:Player) "
        "OPTIONAL MATCH (other:Player)-[o:PASSED_TO]->(target) WHERE other.name <> p.name "
        "WITH target, r.passes AS his, coalesce(sum(o.passes), 0) AS others "
        "RETURN target.name AS target, his, others, round(toFloat(his) / (his + others), 2) AS share "
        "ORDER BY his DESC",
        {"name": "Heung-Min Son"},
    ).fetchall()
    assert rows
    for row in rows:
        assert 0 <= row["share"] <= 1


def test_read_only_store_refuses_writes():
    connection = relate.connect(STORE, read_only=True)
    with pytest.raises(Exception):
        connection.execute("CREATE (:Player {name: 'nobody'})")
    connection.close()


def test_seed_replays_into_the_same_graph(tmp_path):
    seed = os.path.join(tmp_path, "seed.cypher")
    export_cypher.export(STORE, seed)
    statements = [line for line in open(seed, encoding="utf-8").read().split(";\n") if line.strip() and not line.strip().startswith("//")]

    replay = relate.connect(":memory:")
    for statement in statements:
        replay.execute(statement)
    assert count(replay, "MATCH (p:Player) RETURN count(p) AS n") == count(
        relate.connect(STORE, read_only=True), "MATCH (p:Player) RETURN count(p) AS n"
    )
    original = relate.connect(STORE, read_only=True)
    for name in ("In-Beom Hwang", "Heung-Min Son", "Min Jae Kim"):
        a = original.execute(
            "MATCH (p:Player {name: $name}) RETURN p.passes AS passes, p.style AS style", {"name": name}
        ).single()
        b = replay.execute(
            "MATCH (p:Player {name: $name}) RETURN p.passes AS passes, p.style AS style", {"name": name}
        ).single()
        assert a["passes"] == b["passes"]
        assert a["style"] == b["style"]
    original.close()
    replay.close()


def test_rebuild_is_deterministic(tmp_path):
    store = os.path.join(tmp_path, "rebuilt.rl")
    model.build(DATA, store)
    rebuilt = relate.connect(store, read_only=True)
    assert count(rebuilt, "MATCH (p:Player) RETURN count(p) AS n") == 21
    assert count(rebuilt, "MATCH ()-[r:PASSED_TO]->() RETURN count(r) AS n") == 261
    rebuilt.close()

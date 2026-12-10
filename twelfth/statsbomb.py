"""Fetch StatsBomb open data and compact one team's tournament into a small JSON file.

StatsBomb open data: https://github.com/statsbomb/open-data (free for public
research and non-commercial use, attribution required).

The compact file keeps only what the graph needs: the lineup of each match with
minutes played, and every pass of the team we model, with start and end
coordinates. That keeps the repository small (a few hundred KB) while every
number in the app can be rebuilt from it, offline, with `python -m twelfth build`.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections import Counter

RAW = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"


def _load(url: str, path: str) -> dict | list:
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as response:
            payload = response.read()
        with open(path, "wb") as handle:
            handle.write(payload)
        print(f"  fetched {url} ({len(payload) // 1024} KB)")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _minutes(events: list, team: str) -> dict[str, dict]:
    """Starting lineups, substitutions and minutes played for one team."""
    lineup: dict[str, dict] = {}
    for event in events:
        if event["type"]["name"] == "Starting XI" and event["team"]["name"] == team:
            for entry in event["tactics"]["lineup"]:
                lineup[entry["player"]["name"]] = {
                    "id": entry["player"]["id"],
                    "position": entry["position"]["name"],
                    "started": True,
                    "on": 0,
                    "off": 90,
                }
    for event in events:
        if event["type"]["name"] != "Substitution" or event["team"]["name"] != team:
            continue
        minute = event["minute"]
        player = event["player"]["name"]
        if player in lineup:
            lineup[player]["off"] = minute
        replacement = event.get("substitution", {}).get("replacement")
        if replacement:
            lineup[replacement["name"]] = {
                "id": replacement["id"],
                "position": event["position"]["name"],
                "started": False,
                "on": minute,
                "off": 90,
            }
    for entry in lineup.values():
        entry["minutes"] = max(0, entry["off"] - entry["on"])
    return lineup


def _dominant_positions(events: list, team: str) -> dict[str, Counter]:
    seen: dict[str, Counter] = {}
    for event in events:
        if event["team"]["name"] != team or "position" not in event or "player" not in event:
            continue
        seen.setdefault(event["player"]["name"], Counter())[event["position"]["name"]] += 1
    return seen


def compact_match(meta: dict, events: list, team: str) -> dict:
    home = meta["home_team"]["home_team_name"] == team
    opponent = meta["away_team"]["away_team_name"] if home else meta["home_team"]["home_team_name"]
    lineup = _minutes(events, team)
    positions = _dominant_positions(events, team)

    passes = []
    for event in events:
        if event["type"]["name"] != "Pass" or event["team"]["name"] != team:
            continue
        player = event.get("player")
        recipient = event["pass"].get("recipient")
        if not player or not recipient:
            continue  # passes out of play have no recipient and no graph edge
        start = event["location"]
        end = event["pass"]["end_location"]
        passes.append(
            {
                "from": player["name"],
                "to": recipient["name"],
                "minute": event["minute"],
                "x": round(start[0], 1),
                "y": round(start[1], 1),
                "ex": round(end[0], 1),
                "ey": round(end[1], 1),
                "progressive": (end[0] - start[0]) >= 15,
                "shot_assist": bool(event["pass"].get("shot_assist")),
                "complete": "outcome" not in event["pass"],
            }
        )

    players = {}
    for name, entry in lineup.items():
        counter = positions.get(name)
        players[name] = {
            "id": entry["id"],
            "name": name,
            "position": entry["position"],
            "position_seen": counter.most_common(1)[0][0] if counter else entry["position"],
            "minutes": entry["minutes"],
            "started": entry["started"],
        }

    return {
        "id": meta["match_id"],
        "date": meta["match_date"],
        "stage": meta["competition_stage"]["name"],
        "venue": meta["stadium"]["name"].strip(),
        "opponent": opponent,
        "home": home,
        "score_for": meta["home_score"] if home else meta["away_score"],
        "score_against": meta["away_score"] if home else meta["home_score"],
        "players": players,
        "passes": passes,
    }


def fetch(competition_id: int, season_id: int, team: str, raw_dir: str = "data/raw") -> dict:
    matches = _load(
        f"{RAW}/matches/{competition_id}/{season_id}.json",
        os.path.join(raw_dir, f"matches_{competition_id}_{season_id}.json"),
    )
    ours = [
        meta
        for meta in matches
        if team in (meta["home_team"]["home_team_name"], meta["away_team"]["away_team_name"])
    ]
    if not ours:
        raise SystemExit(f"No matches for {team} in competition {competition_id} season {season_id}")

    competition = ours[0]["competition"]["competition_name"]
    season = ours[0]["season"]["season_name"]

    compact = {
        "team": team,
        "competition": competition,
        "season": season,
        "source": "StatsBomb Open Data (https://github.com/statsbomb/open-data)",
        "matches": [],
    }
    for meta in sorted(ours, key=lambda m: m["match_date"]):
        print(f"  match {meta['match_id']} {meta['match_date']}")
        events = _load(f"{RAW}/events/{meta['match_id']}.json", os.path.join(raw_dir, f"events_{meta['match_id']}.json"))
        compact["matches"].append(compact_match(meta, events, team))
    return compact


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Fetch and compact StatsBomb open data for one team")
    parser.add_argument("--competition", type=int, default=43, help="StatsBomb competition id (43 = FIFA World Cup)")
    parser.add_argument("--season", type=int, default=106, help="StatsBomb season id (106 = 2022)")
    parser.add_argument("--team", default="South Korea")
    parser.add_argument("--out", default="data/team.json")
    parser.add_argument("--raw-dir", default="data/raw")
    args = parser.parse_args(argv)

    compact = fetch(args.competition, args.season, args.team, args.raw_dir)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(compact, handle, ensure_ascii=False, indent=1)
    total = sum(len(m["passes"]) for m in compact["matches"])
    print(f"wrote {args.out}: {len(compact['matches'])} matches, {total} passes")


if __name__ == "__main__":
    main()

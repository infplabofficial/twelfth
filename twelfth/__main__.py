"""One entry point for the pipeline.

    python -m twelfth fetch      # (re)download StatsBomb open data and compact it
    python -m twelfth build      # build data/twelfth.rl from data/team.json
    python -m twelfth seed       # write data/seed.cypher (the graph the browser demo replays)
    python -m twelfth serve      # run the app locally on http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="twelfth", description="A coach's passing-graph app on Relate")
    parser.add_argument("--data", default="data/team.json")
    parser.add_argument("--store", default="data/twelfth.rl")
    parser.add_argument("--seed", default="data/seed.cypher")
    sub = parser.add_subparsers(dest="command")

    fetch = sub.add_parser("fetch", help="download StatsBomb open data and compact it")
    fetch.add_argument("--competition", type=int, default=43)
    fetch.add_argument("--season", type=int, default=106)
    fetch.add_argument("--team", default="South Korea")

    sub.add_parser("build", help="build the Relate store")
    sub.add_parser("seed", help="export the store as seed.cypher")
    sub.add_parser("summary", help="print what the store holds")

    serve = sub.add_parser("serve", help="run the app locally")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--host", default="127.0.0.1")

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2

    from . import export_cypher, model, server, statsbomb

    if args.command == "fetch":
        compact = statsbomb.fetch(args.competition, args.season, args.team)
        with open(args.data, "w", encoding="utf-8") as handle:
            json.dump(compact, handle, ensure_ascii=False, indent=1)
        total = sum(len(m["passes"]) for m in compact["matches"])
        print(f"wrote {args.data}: {len(compact['matches'])} matches, {total} passes")
    elif args.command == "build":
        model.build(args.data, args.store)
    elif args.command == "seed":
        export_cypher.export(args.store, args.seed)
    elif args.command == "summary":
        import relate

        conn = relate.connect(args.store, read_only=True)
        for label in ("Player", "Match", "Zone", "Competition", "Team"):
            count = conn.execute(f"MATCH (n:{label}) RETURN count(n) AS n").single()["n"]
            print(f"{label:12s} {count}")
        links = conn.execute("MATCH ()-[r:PASSED_TO]->() RETURN count(r) AS n").single()["n"]
        print(f"{'PASSED_TO':12s} {links}")
        conn.close()
    elif args.command == "serve":
        server.serve(args.store, args.port, args.host)
    return 0


if __name__ == "__main__":
    sys.exit(main())

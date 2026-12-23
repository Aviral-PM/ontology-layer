import argparse
import json
import sqlite3

from nasa import graph
from nasa.explore import find
from nasa.index import build
from nasa.linked import Linked
from nasa.search import Engine
from nasa.server import serve


def main():
    parser = argparse.ArgumentParser(
        description="Search NASA technical reports locally"
    )
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("index", help="Download verified assets and rebuild the index")
    query = subs.add_parser("ask", help="Return a page excerpt or abstain")
    query.add_argument("question")
    query.add_argument("--json", action="store_true")
    query.add_argument(
        "--ontology", action="store_true", help="Try experimental two-clause retrieval"
    )
    subs.add_parser("ontology", help="Build the page-grounded SQLite graph")
    lookup = subs.add_parser(
        "facts", help="Find cited relations or mentions in the graph"
    )
    lookup.add_argument("term", nargs="?", default="")
    lookup.add_argument("--predicate", default="")
    lookup.add_argument("--kind", default="")
    lookup.add_argument("--report", default="")
    lookup.add_argument("--limit", type=int, default=15)
    lookup.add_argument("--mentions", action="store_true")
    server = subs.add_parser("serve", help="Open the local HTTP service")
    server.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        if args.command == "index":
            return build()
        if args.command == "ontology":
            print(json.dumps(graph.build(), indent=2))
            return
        if args.command == "facts":
            rows = find(
                args.term,
                predicate=args.predicate,
                kind=args.kind,
                report=args.report,
                limit=args.limit,
                occurrences=args.mentions,
            )
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return
        engine = Engine()
        if args.command == "serve":
            return serve(engine, args.port)
        result = (
            Linked(engine).ask(args.question)
            if args.ontology
            else engine.ask(args.question)
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
            return
        parts = (
            result["parts"]
            if "parts" in result
            else ([result] if result["answer"] else [])
        )
        if not parts:
            print(
                result.get(
                    "reason",
                    "I couldn't find enough evidence in these reports to answer.",
                )
            )
        for part in parts:
            cite = part["citation"]
            print(part["answer"])
            print(engine.docs[cite["report"]]["title"], "· PDF page", cite["page"])
            print(cite["url"])
    except sqlite3.Error as exc:
        parser.error(f"Graph unavailable ({exc}). Run make ontology.")
    except FileNotFoundError as exc:
        parser.error(f"Missing {exc.filename}. Run python -m nasa index.")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

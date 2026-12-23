"""Compare the frozen baseline, two clause controls and the graph on identical inputs."""

import argparse
import json
import platform
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import numpy as np

from evals import harness
from evals.harness import Row
from evals.relations import scoring
from nasa.corpus import digest, verified_pages
from nasa.graph import DB, connect, graph_hash, inputs
from nasa.index import INDEX
from nasa.linked import Linked, split_ask
from nasa.search import Engine


def latency(rows: list[Row]) -> Row:
    ms = [r["ms"] for r in rows]
    return {
        "median_ms": round(float(np.median(ms)), 2),
        "p95_ms": round(float(np.percentile(ms, 95)), 2),
    }


def single(result: Row) -> Row:
    """A multi-answer output violates the original one-citation contract."""
    if "parts" not in result:
        return result
    if not result["parts"]:
        return {**result, "answer": None, "citation": None}
    return {
        **result,
        "answer": "\n".join(p["answer"] for p in result["parts"]),
        "citation": {**result["parts"][0]["citation"], "url": ""},
    }


def original_adapter(ask: Callable[[str], Row]) -> Callable[[str], Row]:
    return lambda q: single(ask(q))


def run(split: str) -> Row:
    # Prevent accidental baseline drift even if the repository HEAD has moved.
    pinned = json.loads(Path("results/dev.json").read_text())
    if any(digest(Path(f)) != h for f, h in pinned["files"].items()):
        raise ValueError("The original retrieval or evaluation code changed")
    pages = verified_pages()
    engine = Engine()
    urls = {k: v["url"] for k, v in engine.docs.items()}
    start = time.perf_counter()
    linked = Linked(engine)
    load_ms = round((time.perf_counter() - start) * 1000, 2)
    with closing(connect()) as db:
        graph = graph_hash(db)
    original = {}
    for name, ask in (("baseline", engine.ask), ("ontology", linked.ask)):
        result = harness.evaluate(split, original_adapter(ask), pages, urls)
        original[name] = {
            "summary": result["summary"],
            "rows": result["rows"],
            **latency(result["rows"]),
        }
    variants: dict[str, Callable[[str], Row]] = {
        "baseline": lambda q: engine.ask(q, audit=True),
        "split": lambda q: split_ask(engine, q),
        "matched": linked.control,
        "ontology": linked.ask,
    }
    decisions: dict[str, list[Row]] = {name: [] for name in variants}
    cases = scoring.load(split)
    dense_hits = 0
    for i, case in enumerate(cases):
        # Rotate the first engine to reduce timing bias.
        names = list(variants)
        for name in names[i % len(names) :] + names[: i % len(names)]:
            start = time.perf_counter()
            prediction = variants[name](case["question"])
            elapsed = round(1000 * (time.perf_counter() - start), 2)
            if name == "baseline":
                dense = prediction.pop("stages")["dense"]
                dense_hits += int(
                    scoring.score(case, {"ranking": dense, "parts": []}, pages, urls)[
                        "pages_found"
                    ]
                    == 2
                )
                prediction["dense_ranking"] = dense
            row = scoring.score(case, prediction, pages, urls)
            decisions[name].append({**row, "ms": elapsed})
    relations = {
        name: {"summary": scoring.summarize(rows), "rows": rows, **latency(rows)}
        for name, rows in decisions.items()
    }
    gates = scoring.promote(
        original["ontology"]["summary"],
        original["baseline"]["summary"],
        relations["ontology"]["summary"],
        relations["baseline"]["summary"],
        relations["split"]["summary"],
    )
    return {
        "split": split,
        "baseline_commit": "922f22e1ad9b09da7883bf60332a90eb0400fb94",
        "inputs": inputs(),
        "graph_hash": graph,
        "graph_bytes": DB.stat().st_size,
        "index_bytes": INDEX.stat().st_size,
        "code": {
            f: digest(Path(f))
            for f in (
                "nasa/linked.py",
                "evals/relations/scoring.py",
                "evals/relations/run.py",
            )
        },
        "dataset": {
            "original": digest(harness.BASE / f"{split}.jsonl"),
            "relations": digest(scoring.BASE / f"{split}.jsonl"),
        },
        "platform": platform.machine(),
        "graph_load_ms": load_ms,
        "dense_pair_hits": dense_hits,
        "gates": gates,
        "eligible": all(gates.values()) if split == "test" else None,
        "original": original,
        "relations": relations,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new path to preserve previous results")
    result = run("test" if args.held_out else "dev")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(result["gates"])
    for group in ("original", "relations"):
        for name, report in result[group].items():
            print(group, name, report["summary"], report["median_ms"])

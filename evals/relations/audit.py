"""Recompute saved metrics from predictions and local PDF text without inference."""

import json
from contextlib import closing
from pathlib import Path

from evals import harness
from evals.harness import Row
from evals.relations import scoring
from nasa.corpus import catalog, digest, verified_pages
from nasa.graph import connect, graph_hash, verify

ARCHIVE = Path("results/relations")


def require(ok: bool, reason: str):
    if not ok:
        raise ValueError(reason)


def audit() -> Row:
    pages = verified_pages()
    urls = {r["id"]: r["url"] for r in catalog()}
    extraction = json.loads((ARCHIVE / "extraction.json").read_text())
    with closing(connect()) as db:
        verify(db, pages)
        fingerprint = graph_hash(db)
        require(extraction["logical_sha256"] == fingerprint, "Graph changed")
        stats = {
            "logical_sha256": fingerprint,
            "unique_spans": db.execute(
                "SELECT count(*) FROM (SELECT DISTINCT report,page,char_start,surface,entity_id FROM occurrences)"
            ).fetchone()[0],
            "unique_triples": db.execute(
                "SELECT count(*) FROM (SELECT DISTINCT source_id,predicate,target_id FROM triples)"
            ).fetchone()[0],
            "edge_reports": db.execute(
                "SELECT count(DISTINCT report) FROM triples"
            ).fetchone()[0],
            "edge_pages": db.execute(
                "SELECT count(*) FROM (SELECT DISTINCT report,page FROM triples)"
            ).fetchone()[0],
            "entities_without_mentions": db.execute(
                "SELECT count(*) FROM entity e WHERE NOT EXISTS (SELECT 1 FROM mention m WHERE m.entity=e.id)"
            ).fetchone()[0],
            "type_count": len(extraction["kinds"]),
            "predicate_count": len(extraction["predicates"]),
        }
        links = set(
            db.execute("SELECT passage_id,kind,label,report,page FROM occurrences")
        )
    counts: Row = {}
    for split in ("dev", "test"):
        saved = json.loads((ARCHIVE / (split + ".json")).read_text())
        require(saved["graph_hash"] == fingerprint, "Graph mismatch")
        for f, expected in saved["code"].items():
            require(digest(Path(f)) == expected, f"Code changed: {f}")
        original = saved["original"]
        for run in original.values():
            rows = []
            for case, row in zip(harness.cases(split), run["rows"], strict=True):
                pred = {k: row[k] for k in ("answer", "citation", "ranking")}
                checked = harness.score(case, pred, pages, urls)
                require(all(row[k] == v for k, v in checked.items()), case["id"])
                rows.append(checked)
            require(
                harness.summarize(rows) == run["summary"], "Original score mismatch"
            )
        rel = saved["relations"]
        dense = 0
        for name, run in rel.items():
            rows = []
            for case, row in zip(scoring.load(split), run["rows"], strict=True):
                result = row["result"]
                checked = scoring.score(case, result, pages, urls)
                require(all(row[k] == v for k, v in checked.items()), case["id"])
                rows.append(checked)
                if name == "baseline":
                    dense += int(
                        scoring.score(
                            case,
                            {"parts": [], "ranking": result["dense_ranking"]},
                            pages,
                            urls,
                        )["pages_found"]
                        == 2
                    )
                bridge = result.get("bridge")
                if bridge and bridge["kind"] != "Report":
                    for pid, part in zip(
                        bridge["passages"], result["parts"], strict=True
                    ):
                        require(
                            (
                                pid,
                                bridge["kind"],
                                bridge["label"],
                                *scoring.key(part["citation"]),
                            )
                            in links,
                            "Broken bridge",
                        )
            require(scoring.summarize(rows) == run["summary"], "Pair score mismatch")
        require(dense == saved["dense_pair_hits"], "Dense score mismatch")
        gates = scoring.promote(
            original["ontology"]["summary"],
            original["baseline"]["summary"],
            rel["ontology"]["summary"],
            rel["baseline"]["summary"],
            rel["split"]["summary"],
        )
        require(
            gates == saved["gates"]
            and (split == "dev" or saved["eligible"] == all(gates.values())),
            "Decision mismatch",
        )
        counts[split] = {
            "original_identical": sum(
                all(a[k] == b[k] for k in ("answer", "citation", "ranking", "score"))
                for a, b in zip(
                    original["baseline"]["rows"],
                    original["ontology"]["rows"],
                    strict=True,
                )
            ),
            "predictions_checked": sum(
                len(run["rows"]) for run in [*original.values(), *rel.values()]
            ),
        }
    return {**stats, **counts}


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

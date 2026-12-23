"""No retrieval imports. Evaluate page citations and complete evidence chains."""

import hashlib
import json
from pathlib import Path

from evals.harness import BAR, Row

BASE = Path(__file__).parent
Page = tuple[str, int]


def load(split: str) -> list[Row]:
    frozen = json.loads((BASE / "freeze.json").read_text())
    raw = (BASE / f"{split}.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != frozen[split]:
        raise ValueError("Relation cases changed since freeze")
    rows = [json.loads(s) for s in raw.splitlines()]
    if sum(not r["evidence"] for r in rows) != 10:
        raise ValueError("Expected ten unsupported questions")
    return rows


def key(ref: Row) -> Page:
    return ref["report"], ref["page"]


def answer_parts(result: Row) -> list[Row]:
    if "parts" in result:
        return result["parts"]
    if result["answer"] is None and result["citation"] is None:
        return []
    return [{k: result[k] for k in ("answer", "citation")}]


def score(case: Row, result: Row, pages: dict[Page, str], urls: dict[str, str]) -> Row:
    refs = {key(e): e["anchor"] for e in case["evidence"]}
    if len(refs) not in (0, 2) or any(
        not a or a not in pages[k] for k, a in refs.items()
    ):
        raise ValueError(f"Bad gold: {case['id']}")
    ranking = [key(p) for p in result["ranking"][:5]]
    if len(set(ranking)) != len(ranking) or any(k not in pages for k in ranking):
        raise ValueError("Bad ranking")
    found = len(refs.keys() & set(ranking))
    matched = set()
    parts = answer_parts(result)
    for part in parts:
        cite = part["citation"]
        quote = part["answer"]
        if not cite or not quote:
            raise ValueError("Unpaired answer and citation")
        k = key(cite)
        if (
            k in refs
            and k in ranking
            and quote in pages[k]
            and refs[k] in quote
            and cite["url"] == f"{urls[k[0]]}#page={k[1]}"
        ):
            matched.add(k)
    return {
        "id": case["id"],
        "positive": bool(refs),
        "pages_found": found,
        "citations": len(parts),
        "valid": len(matched),
        "complete": len(matched) == len(parts) == 2,
        "result": result,
    }


def summarize(rows: list[Row]) -> Row:
    n = sum(r["positive"] for r in rows)
    issued = sum(r["citations"] for r in rows)
    valid = sum(r["valid"] for r in rows)
    complete = sum(r["complete"] for r in rows)
    hits = sum(r["pages_found"] == 2 for r in rows)
    scores = {
        "recall_at_5": hits / n,
        "citation_validity": valid / issued if issued else 0,
        "correct_abstentions": sum(
            not r["positive"] and not r["citations"] for r in rows
        ),
    }
    return {
        **scores,
        "answerable": n,
        "unanswerable": len(rows) - n,
        "hits": hits,
        "citations": issued,
        "valid": valid,
        "page_recall": sum(r["pages_found"] for r in rows) / (2 * n),
        "complete": complete,
        "complete_rate": complete / n,
        "passed": {k: scores[k] >= v for k, v in BAR.items()},
    }


def promote(
    original: Row, baseline: Row, relations: Row, flat: Row, split: Row
) -> dict[str, bool]:
    return {
        "original_bars": all(original["passed"].values()),
        "relations_bars": all(relations["passed"].values()),
        "preserve_original": all(original[k] >= baseline[k] for k in (*BAR, "valid")),
        "complete_target": relations["complete_rate"] >= 0.60,
        "gain": relations["complete_rate"] - flat["complete_rate"] >= 0.20,
        "beats_split": relations["complete"] > split["complete"],
    }

"""Clause ablation and graph-guided evidence search."""

import re
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from itertools import zip_longest

from nasa.concepts import mentions
from nasa.corpus import Record
from nasa.graph import connect
from nasa.search import Engine, fuse, top

WH = r"(?:what|when|where|who|which|how|why)\b"
JOIN = re.compile(rf"(?:\?\s+|,?\s+(?:and|then|but|while)\s+)(?={WH})", re.I)
COMPARE = re.compile(r" compared (?:with|to) ", re.I)


def separate(question: str) -> list[str]:
    q = " ".join(question.split())
    if not q or len(q) > 500:
        raise ValueError("Enter a question between 1 and 500 characters.")
    pieces = JOIN.split(q)
    # "Where and when ..." and compound noun phrases share a predicate.
    if len(pieces) > 1 and len(pieces[0].split()) < 4 and "?" not in q[:-1]:
        return [q]
    if len(pieces) == 1 and COMPARE.search(q):
        a, b = COMPARE.split(q, maxsplit=1)
        pieces = [a, "What was " + b]
    return [p.rstrip("?, ") + "?" for p in pieces] if len(pieces) > 1 else [q]


def merge(*lists: list[Record]) -> list[Record]:
    pages: list[Record] = []
    for group in zip_longest(*lists):
        for item in group:
            if item and item not in pages:
                pages.append(item)
    return pages[:5]


def split_ask(engine: Engine, question: str) -> Record:
    clauses = separate(question)
    if len(clauses) == 1:
        return engine.ask(question)
    if len(clauses) > 2:
        return {"parts": [], "ranking": []}
    a, b = [engine.ask(q) for q in clauses]
    return {
        "parts": [{"answer": r["answer"], "citation": r["citation"]} for r in (a, b)]
        if a["answer"] and b["answer"]
        else [],
        "ranking": merge(a["ranking"], b["ranking"]),
        "scores": [a["score"], b["score"]],
    }


# Predicate intent boosts only those edges with a query endpoint.
INTENT = {
    "developed_by": r"design|develop|manufactur|built|invent",
    "planned_deployment_from": r"deploy",
    "located_at": r"where|place|location|facility",
    "occurred_on": r"when|date",
    "connected_to": r"connect|attach|install|mount",
    "has_value": r"how|what|value|measur",
    "has_part": r"component|consist|include|contain",
    "made_of": r"material|made of",
    "measures": r"measur|logging",
    "uses": r"\buse|using|utiliz",
    "implements": r"software|code|tool",
    "models": r"solver|software|code",
}
LINK_TYPES = {
    "Mission",
    "Spacecraft",
    "Aircraft",
    "Experiment",
    "Software",
    "Component",
    "System",
    "Instrument",
    "Event",
    "Method",
    "Facility",
    "Material",
    "Phenomenon",
    "Model",
}
MIN_LINKED = 3.0


@dataclass(frozen=True)
class Candidate:
    row: int
    score: float
    weight: float


class Linked:
    """Read-only graph projection. Passage IDs align with the pinned vector rows."""

    def __init__(self, engine: Engine):
        self.base = engine
        self.labels: dict[int, tuple[str, str]] = {}
        self.nodes: dict[int, set[int]] = defaultdict(set)
        self.at: dict[int, set[int]] = defaultdict(set)
        self.edges: dict[int, list[tuple[int, str, int]]] = defaultdict(list)
        self.page_nodes: dict[tuple[str, int], dict[int, int]] = defaultdict(dict)
        with closing(connect()) as db:
            self.labels = {
                i: (kind, label)
                for i, kind, label in db.execute("SELECT id,kind,label FROM entity")
            }
            self.ids = {v: k for k, v in self.labels.items()}
            for i, entity in db.execute(
                "SELECT passage,entity FROM mention ORDER BY passage,entity"
            ):
                self.nodes[i].add(entity)
                self.at[entity].add(i)
                rid, n, _ = engine.rows[i]
                self.page_nodes[rid, n].setdefault(entity, i)
            for i, s, p, o in db.execute(
                "SELECT passage_id,source_id,predicate,target_id FROM triples ORDER BY 1,2,3,4"
            ):
                self.edges[i].append((s, p, o))

    def candidates(self, q: str, *, graph: bool = True) -> list[Candidate]:
        e = self.base
        sparse = e.lex.score(q)
        dense = e.vectors @ e.embed.run([q])[0]
        keywords = [i for i in top(sparse) if sparse[i] > 0]
        hybrid = fuse(keywords, top(dense))
        focus = {
            self.ids[m.kind, m.label]
            for m in mentions(q)
            if (m.kind, m.label) in self.ids
        }
        predicates = {p for p, rx in INTENT.items() if re.search(rx, q, re.I)}
        # Traverse concept -> mention -> statement, including aliases missed
        # by both raw retrieval lists. Keep the original 24 candidates.
        boosts: dict[int, float] = {}
        for node in sorted(focus) if graph else []:
            for i in sorted(self.at[node]):
                direct = any(
                    p in predicates
                    and node in (s, t)
                    and not any(
                        other not in (s, t)
                        and self.labels[other][0]
                        == self.labels[t if s == node else s][0]
                        for other in focus
                    )
                    for s, p, t in self.edges.get(i, [])
                )
                boosts[i] = max(
                    boosts.get(i, 0),
                    0.4 * len(self.nodes[i] & focus) + (4.0 if direct else 0),
                )
        related = sorted(
            boosts, key=lambda i: boosts[i] + float(dense[i]), reverse=True
        )
        pool = list(dict.fromkeys(hybrid[:24] + related[:8]))
        scores = e.rank.run([e.rows[i][2] for i in pool], q)
        options = [
            Candidate(i, float(s), float(s) + boosts.get(i, 0))
            for i, s in zip(pool, scores, strict=True)
        ]
        return sorted(options, key=lambda r: -r.weight)

    def page(self, i: int) -> tuple[str, int]:
        rid, n, _ = self.base.rows[i]
        return rid, n

    def bridge(self, a: int, b: int) -> tuple[float, int | None]:
        """Prefer an explicit shared concept, then a nearby mention on the same pages."""
        left, right = self.page(a), self.page(b)
        shared = self.page_nodes[left].keys() & self.page_nodes[right].keys()
        best = 0.0
        link = None
        for entity in sorted(shared):
            if self.labels[entity][0] not in LINK_TYPES:
                continue
            proximity = int(entity in self.nodes[a]) + int(entity in self.nodes[b])
            if left[0] != right[0] and self.labels[entity][0] in {
                "Component",
                "Material",
                "Phenomenon",
                "Method",
            }:
                continue
            strength = 0.3 + 0.6 * proximity + 1 / (1 + len(self.at[entity]))
            if strength > best:
                best, link = strength, entity
        # The report itself supplies context for an implicit subject but
        # may never license a bridge between different reports.
        return best + (1.75 if left[0] == right[0] else 0.0), link

    def describe(self, i: int) -> Record:
        rid, n = self.page(i)
        return {
            "answer": self.base.rows[i][2],
            "citation": {
                "report": rid,
                "page": n,
                "url": f"{self.base.docs[rid]['url']}#page={n}",
            },
            "passage": i,
            "relations": [
                [self.labels[s][1], p, self.labels[t][1]]
                for s, p, t in self.edges.get(i, [])
            ],
        }

    def control(self, question: str) -> Record:
        """Same two-logit policy, without graph candidates or connection bonuses."""
        clauses = separate(question)
        if len(clauses) != 2:
            return split_ask(self.base, question)
        lists = [self.candidates(q, graph=False) for q in clauses]
        pair = [group[0] for group in lists]
        scores = [c.score for c in pair]
        accepted = min(scores) >= MIN_LINKED and max(scores) >= 6
        return {
            "parts": [
                {
                    k: v
                    for k, v in self.describe(c.row).items()
                    if k in {"answer", "citation"}
                }
                for c in pair
            ]
            if accepted
            else [],
            "ranking": merge(
                *[self.base.pages([c.row for c in group]) for group in lists]
            ),
            "scores": [round(s, 4) for s in scores],
        }

    def ask(self, question: str) -> Record:
        clauses = separate(question)
        if len(clauses) == 1:
            return self.base.ask(question)
        if len(clauses) != 2:
            return {
                "parts": [],
                "ranking": [],
                "reason": "Ask two linked questions at a time.",
            }
        left, right = [self.candidates(q) for q in clauses]
        # Choose a pair, never two copies of one passage.
        options = []
        for a in left[:10]:
            for b in right[:10]:
                if a.row == b.row:
                    continue
                boost, entity = self.bridge(a.row, b.row)
                options.append((a.weight + b.weight + boost, a, b, boost, entity))
        _, a, b, boost, node = max(options, key=lambda opt: opt[0])
        ranks = [self.base.pages([r.row for r in group]) for group in [left, right]]
        ranking = merge(self.base.pages([a.row, b.row]), merge(*ranks))
        scores = [a.score, b.score]
        # Recover the implicit subject of weak follow-up questions by
        # re-scoring with the concept both passages actually mention.
        inferred = None
        if (
            node
            and node in self.nodes[a.row]
            and node in self.nodes[b.row]
            and a.score >= 6
            and 0 < b.score < MIN_LINKED
            and re.search(r"\b(it|its|that|this|their|those)\b", clauses[1], re.I)
        ):
            inferred = self.labels[node][1]
            context = inferred + ". " + clauses[1]
            scores[1] = float(
                self.base.rank.run([self.base.rows[b.row][2]], context)[0]
            )
        accepted = boost > 0 and min(scores) >= MIN_LINKED and max(scores) >= 6.0
        result: Record = {
            "parts": [],
            "ranking": ranking,
            "scores": [round(s, 4) for s in scores],
        }
        if inferred:
            result["expanded_with"] = inferred
        if accepted:
            result["parts"] = [self.describe(r.row) for r in (a, b)]
            if node:
                result["bridge"] = {
                    "kind": self.labels[node][0],
                    "label": self.labels[node][1],
                    "passages": [
                        r.row
                        if node in self.nodes[r.row]
                        else self.page_nodes[self.page(r.row)][node]
                        for r in (a, b)
                    ],
                }
            else:
                result["bridge"] = {"kind": "Report", "label": self.page(a.row)[0]}
        return result

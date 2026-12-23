import unittest

from evals.harness import Row, cases
from evals.relations.scoring import load, score, summarize


class Evidence(unittest.TestCase):
    def test_partition(self):
        used: list[str] = []
        for split in ("dev", "test"):
            rows = load(split)
            reports = {r["report"] for r in cases(split) if "report" in r}
            subset = {e["report"] for r in rows for e in r["evidence"]}
            self.assertTrue(subset <= reports)
            used.extend(r["question"] for r in rows)
        self.assertEqual(len(used), len(set(used)))

    def test_joint(self):
        pages = {("a", 1): "motor", ("a", 2): "engine"}
        ranking: list[Row] = [{"report": "a", "page": n} for n in [1, 2]]
        case: Row = {
            "id": "pair",
            "evidence": [{**p, "anchor": pages["a", p["page"]]} for p in ranking],
        }
        parts = [
            {"answer": e["anchor"], "citation": {**e, "url": f"url#page={e['page']}"}}
            for e in case["evidence"]
        ]

        def check(items):
            return score(
                case, {"parts": items, "ranking": ranking}, pages, {"a": "url"}
            )

        self.assertTrue(check(parts)["complete"])
        self.assertFalse(check(parts[:1])["complete"])
        self.assertEqual(check(parts[:1] * 2)["valid"], 1)
        self.assertEqual(summarize([check([])])["citation_validity"], 0)
        parts[0]["citation"]["url"] = "url#page=2"
        self.assertEqual(check(parts)["valid"], 1)

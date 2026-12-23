import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from nasa.concepts import facts, mentions
from nasa.corpus import verified_pages
from nasa.explore import find
from nasa.graph import build, connect, graph_hash, verify
from nasa.linked import Linked, separate
from nasa.search import Engine


class Extraction(unittest.TestCase):
    def test_alias_and_units(self):
        values = mentions("MEDA has a sampling frequency of up to 2 Hz.")
        self.assertEqual(values[0].label, "Mars Environmental Dynamics Analyzer")
        self.assertEqual((values[-1].value, values[-1].unit), (2, "Hz"))
        self.assertEqual(mentions("X–57")[0].label, "X-57")

    def test_direction_dimension_and_negation(self):
        for s in (
            "The rotor blade was designed by NASA.",
            "NASA designed the rotor blade.",
        ):
            edges = list(facts(s, mentions(s)))
            self.assertEqual(
                [(a.label, p, b.label) for a, p, b in edges],
                [("rotor blade", "developed_by", "NASA")],
            )
        for s in (
            "The rotor blade was not designed by NASA.",
            "Efficiency at 11 kW.",
            "NASA used the commercially developed USM3D code.",
        ):
            self.assertFalse(list(facts(s, mentions(s))))

    def test_rebuild_and_integrity(self):
        record = json.loads(Path("results/relations/extraction.json").read_text())
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "graph.db"
            stats = build(path)
            self.assertEqual(record["logical_sha256"], stats["logical_sha256"])
            with closing(connect(path)) as db:
                self.assertEqual(graph_hash(db), record["logical_sha256"])
                verify(db, verified_pages())
                self.assertTrue(
                    db.execute("""SELECT 1 FROM triples a JOIN triples b
                  ON a.target_id=b.source_id WHERE a.source='Mars Environmental Dynamics Analyzer'
                  AND a.predicate='reports' AND b.predicate='has_value' AND b.target='2 Hz'
                  AND a.passage_id=b.passage_id""").fetchone()
                )

    def test_bound_query(self):
        self.assertEqual(find("' OR 1=1 --"), [])
        with self.assertRaises(ValueError):
            find(limit=101)
        rows = find("JPL", predicate="developed_by")
        self.assertTrue(
            any(
                r["source"] == "Ingenuity" and r["url"].endswith("#page=6")
                for r in rows
            )
        )
        self.assertTrue(find("MEDA", occurrences=True))

    def test_clauses(self):
        self.assertEqual(len(separate("Where and when was the test?")), 1)
        self.assertEqual(
            len(separate("Who built this aircraft, and how fast was it?")), 2
        )

    def test_grounded_pair(self):
        engine = Linked(Engine())
        result = engine.ask(
            "Where did Flights 68 and 69 take place and which leg showed the best coherence across the frequency range?"
        )
        self.assertEqual([p["citation"]["page"] for p in result["parts"]], [15, 18])
        for pid in result["bridge"]["passages"]:
            self.assertIn(
                result["bridge"]["label"],
                [engine.labels[n][1] for n in engine.nodes[pid]],
            )
        self.assertFalse(
            engine.ask(
                "Where did Flight 69 occur, and what was the pilot's favorite song?"
            )["parts"]
        )


class Replay(unittest.TestCase):
    def test_all_archived_scores(self):
        from evals.relations.audit import audit

        self.assertEqual(
            audit(), json.loads(Path("results/relations/audit.json").read_text())
        )

"""Build a local SQLite property graph from the hash-checked PDF snapshot."""

import hashlib
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

import numpy as np

from nasa import concepts
from nasa.concepts import VOCAB, facts, mentions
from nasa.corpus import DATA, MANIFEST, Record, catalog, digest, verified_pages
from nasa.index import INDEX, signature

DB = DATA / "ontology.sqlite"
SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE report(id TEXT PRIMARY KEY,title TEXT,url TEXT,sha256 TEXT);
CREATE TABLE passage(id INTEGER PRIMARY KEY,report TEXT NOT NULL REFERENCES report,
 page INTEGER NOT NULL CHECK(page>=1), offset INTEGER NOT NULL, text TEXT NOT NULL);
CREATE TABLE entity(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,label TEXT NOT NULL,
 value REAL,unit TEXT,UNIQUE(kind,label));
CREATE TABLE mention(id INTEGER PRIMARY KEY,entity INTEGER NOT NULL REFERENCES entity,
 passage INTEGER NOT NULL REFERENCES passage, start INTEGER NOT NULL,stop INTEGER NOT NULL,
 CHECK(stop>start AND start>=0), UNIQUE(entity,passage,start,stop));
CREATE TABLE edge(subject INTEGER NOT NULL REFERENCES mention,predicate TEXT NOT NULL,
 object INTEGER NOT NULL REFERENCES mention,PRIMARY KEY(subject,predicate,object));
CREATE INDEX mentions_of ON mention(entity,passage);
CREATE INDEX mentions_in ON mention(passage,entity);
CREATE INDEX edges_to ON edge(object,predicate);
CREATE INDEX pages ON passage(report,page);
CREATE VIEW occurrences AS
 SELECT m.id AS mention_id,e.id AS entity_id,e.kind,e.label,e.value,e.unit,
 p.report,p.page,p.id AS passage_id,p.offset+m.start AS char_start,
 substr(p.text,m.start+1,m.stop-m.start) AS surface,p.text AS quote,
 r.url||'#page='||p.page AS url
 FROM mention m JOIN entity e ON e.id=m.entity JOIN passage p ON p.id=m.passage
 JOIN report r ON r.id=p.report;
CREATE VIEW triples AS
 SELECT l.entity AS source_id,a.kind AS source_kind,a.label AS source,
 e.predicate,r.entity AS target_id,b.kind AS target_kind,b.label AS target,
 p.id AS passage_id,p.report,p.page,p.offset,p.text AS quote,d.url||'#page='||p.page AS url
 FROM edge e JOIN mention l ON l.id=e.subject JOIN mention r ON r.id=e.object
 JOIN entity a ON a.id=l.entity JOIN entity b ON b.id=r.entity
 JOIN passage p ON p.id=l.passage JOIN report d ON d.id=p.report;
"""


def inputs() -> dict[str, str]:
    return {
        p.name: digest(p)
        for p in (MANIFEST, INDEX, VOCAB, Path(concepts.__file__), Path(__file__))
    }


def graph_hash(db: sqlite3.Connection) -> str:
    h = hashlib.sha256()
    for table in ("entity", "report", "passage", "mention", "edge"):
        for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            h.update(json.dumps(tuple(row), ensure_ascii=False).encode() + b"\n")
    return h.hexdigest()


def connect(path: Path = DB) -> sqlite3.Connection:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    if dict(db.execute("SELECT * FROM metadata")) != inputs():
        db.close()
        raise ValueError("Stale ontology. Run make ontology.")
    return db


def verify(db: sqlite3.Connection, pages: dict[tuple[str, int], str]):
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Missing endpoint")
    for rid, n, start, quote in db.execute(
        "SELECT report,page,offset,text FROM passage"
    ):
        if not pages[rid, n].startswith(quote, start):
            raise ValueError("Untraceable passage")
    for rid, n, start, surface in db.execute(
        "SELECT report,page,char_start,surface FROM occurrences"
    ):
        if not surface or not pages[rid, n].startswith(surface, start):
            raise ValueError("Untraceable mention")
    if db.execute("SELECT id FROM entity EXCEPT SELECT entity FROM mention").fetchone():
        raise ValueError("Untraceable entity")
    if db.execute("""SELECT 1 FROM edge e JOIN mention a ON a.id=e.subject
      JOIN mention b ON b.id=e.object WHERE a.passage<>b.passage""").fetchone():
        raise ValueError("Untraceable edge")


def build(path: Path = DB) -> Record:
    started = time.perf_counter()
    pages = verified_pages()
    with np.load(INDEX, allow_pickle=False) as ix:
        if str(ix["signature"]) != signature():
            raise ValueError("Rebuild the baseline index first")
        rows = json.loads(str(ix["rows"]))
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "build.db"
        with closing(sqlite3.connect(staged)) as db, db:
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO metadata VALUES (?,?)", inputs().items())
            db.executemany(
                "INSERT INTO report VALUES (:id,:title,:url,:sha256)", catalog()
            )
            ids: dict[tuple[str, str], int] = {}
            for i, (rid, n, text) in enumerate(rows):
                offset = pages[rid, n].index(text)
                db.execute(
                    "INSERT INTO passage VALUES (?,?,?,?,?)", (i, rid, n, offset, text)
                )
                items = mentions(text)
                anchors = {}
                for m in items:
                    k = m.kind, m.label
                    if k not in ids:
                        ids[k] = len(ids) + 1
                        db.execute(
                            "INSERT INTO entity VALUES (?,?,?,?,?)",
                            (ids[k], *k, m.value, m.unit),
                        )
                    anchors[m] = db.execute(
                        "INSERT INTO mention(entity,passage,start,stop) VALUES (?,?,?,?)",
                        (ids[k], i, m.start, m.end),
                    ).lastrowid
                for a, p, b in facts(text, items):
                    db.execute(
                        "INSERT INTO edge VALUES (?,?,?)", (anchors[a], p, anchors[b])
                    )
            verify(db, pages)
            stats = {
                table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("report", "passage", "mention", "entity", "edge")
            }
            stats.update(
                kinds=dict(
                    db.execute("SELECT kind,count(*) FROM entity GROUP BY kind")
                ),
                predicates=dict(
                    db.execute("SELECT predicate,count(*) FROM edge GROUP BY predicate")
                ),
                pages=db.execute(
                    "SELECT COUNT(*) FROM (SELECT DISTINCT report,page FROM occurrences)"
                ).fetchone()[0],
                logical_sha256=graph_hash(db),
                inputs=inputs(),
            )
        staged.replace(path)
    return {
        **stats,
        "bytes": path.stat().st_size,
        "build_seconds": round(time.perf_counter() - started, 3),
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))

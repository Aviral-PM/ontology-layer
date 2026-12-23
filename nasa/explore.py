"""Bounded parameterized queries over the local evidence views."""

import sqlite3
from contextlib import closing

from nasa.concepts import TERMS, norm
from nasa.corpus import Record
from nasa.graph import connect


def find(
    term: str = "",
    *,
    predicate: str = "",
    kind: str = "",
    report: str = "",
    occurrences: bool = False,
    limit: int = 15,
) -> list[Record]:
    if not 1 <= limit <= 100 or len(term) > 200:
        raise ValueError("Choose 1 to 100 rows and a term up to 200 characters")
    if occurrences and predicate:
        raise ValueError("Predicate applies to facts only")
    needle = norm(term.strip())
    if needle in TERMS:
        needle = norm(TERMS[needle][1])
    if occurrences:
        sql = """SELECT * FROM occurrences WHERE (instr(lower(label),:term)>0 OR lower(surface)=:term)
          AND (:kind='' OR lower(kind)=lower(:kind))"""
    else:
        sql = """SELECT * FROM triples WHERE (instr(lower(source),:term)>0 OR instr(lower(target),:term)>0)
          AND (:kind='' OR lower(source_kind)=lower(:kind) OR lower(target_kind)=lower(:kind))
          AND (:predicate='' OR predicate=:predicate)"""
    sql += " AND (:report='' OR report=:report) ORDER BY report,page,passage_id LIMIT :limit"
    with closing(connect()) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in db.execute(
                sql,
                {
                    "term": needle,
                    "kind": kind,
                    "predicate": predicate,
                    "report": report,
                    "limit": limit,
                },
            )
        ]

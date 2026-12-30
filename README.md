# Ontology layer for NASA report search

[![Tests and evaluations](https://github.com/Aviral-PM/ontology-layer/actions/workflows/evals.yml/badge.svg?branch=main)](https://github.com/Aviral-PM/ontology-layer/actions/workflows/evals.yml)

Does linking evidence across reports beat splitting the same question into two searches? I kept the simpler search as the default after testing both approaches on 16 answerable and 10 unsupported questions.

The archived experiment records the original baseline as `922f22e`. Its [public equivalent](https://github.com/Aviral-PM/ontology-layer/commit/78430aed45a4460ca8faa07c8e7aec4da81d7d82) has the same file tree after the author email rewrite. The original evaluation files and hashes are preserved.

**The original engine stays the default.** On the [held-out relation set](results/relations/test.json), the ontology answered 11 of 16 questions with both source pages. It missed the citation requirement with 25/28 valid citations (89.3% against 95%). Splitting the same questions without the graph at matched score cutoffs completed 12/16.

[![Flight 69 example with PDF pages 15 and 18](docs/linked.png)](results/relations/dev.json)

## Two-page questions

[Held-out comparison](results/relations/test.json) on 16 answerable and 10 unsupported questions. Recall requires both designated pages among the first five. Each answer must include both supporting excerpts to count as complete. Citation validity scores each issued citation separately.

| Engine | Recall@5 | Valid citations | Correct abstentions | Complete answers | Median |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original hybrid + reranker | 15/16 | 3/5 | 9/10 | 0/16 | 95.44 ms |
| Split question, original cutoff | 13/16 | 14/14 | 10/10 | 7/16 | 142.33 ms |
| Split question, matched cutoffs | 13/16 | 25/28 | 10/10 | 12/16 | 141.88 ms |
| Experimental ontology | 14/16 | 25/28 | 10/10 | 11/16 | 148.37 ms |
| [Required](evals/relations/PROTOCOL.md) | ≥ 85% | ≥ 95% | ≥ 8/10 | ≥ 60% and ≥ 20 points above original | |

The [dense-only ranking](results/relations/test.json) retrieved both pages 10/16 times. The original engine could return only one passage, so its 0/16 complete answers is a structural limit. Against the matched control the graph retrieved both pages once more but completed one fewer answer and added 6.49 ms to the median.

On [development](results/relations/dev.json), the graph completed 12/13 with 24/24 valid citations. On the [held-out questions](evals/relations/test.jsonl), three selected passages missed the requested evidence. Case 8 returned an earlier hatch design, case 10 omitted the developer of the vibration test technique and case 16 missed the CAD software. Cases 5 and 12 were declined. See the [saved passages and rankings](results/relations/test.json).

## Original questions

[View the default search with an Orion citation](docs/orion.png)

Both engines produced [34 identical held-out decisions](results/relations/audit.json). Each found 24/24 reference pages, issued 23/23 valid citations and declined 10/10 unsupported questions. Both missed one answerable question. [Case 10](evals/test.jsonl#L10) retrieved [Orion PDF page 2](https://ntrs.nasa.gov/api/citations/20140005805/downloads/20140005805.pdf#page=2), but its [score of 5.0768](results/test.json) was below the 6.0 cutoff.

| Original benchmark | Recall@5 | Valid citations | Correct abstentions |
| --- | ---: | ---: | ---: |
| [Initial development](results/baseline.json) | 23/24 | 22/27 | 6/10 |
| [Final development](results/dev.json) | 24/24 | 21/22 | 10/10 |
| [Held out](results/test.json) | 24/24 | 23/23 | 10/10 |

On [development](results/dev.json), BM25 and MiniLM each found 23/24 reference pages in the first five. Rank fusion put 20 first and reranking put 23 first. All four stages reached [24/24 held-out recall](results/test.json). Read the [original protocol](evals/PROTOCOL.md) and [relation protocol](evals/relations/PROTOCOL.md) for sampling and scoring limits.

## Corpus and ontology

The [original run](results/test.json) indexed 8,048 passages from 634 of 728 physical pages across [20 reports](nasa/manifest.json). [Extraction](results/relations/extraction.json) found 782 entities across 603 pages, including 447 measurement values, 79 dates and 19 organizations. The SQLite file occupied 2,883,584 bytes and took 2.143 seconds to build from the cached assets.

The [audit](results/relations/audit.json) counted 20 entity types, 12,171 distinct mention spans and 142 distinct subject–predicate–object triples across 18 predicates. The [317 relation occurrences](results/relations/extraction.json) cover 132 pages in 18 reports. Zero entities lacked source mentions. The audit checks evidence locations and replays 332 decisions. It does not measure semantic accuracy of all extracted relations.

## Run locally

Use Python 3.12 and Make. For a different interpreter path, set `PYTHON` when running setup.

```sh
make setup
make index
make ontology
make serve
```

Open report search at `http://127.0.0.1:8765/`. Choose **Explore relations** for evidence lookup or **Experimental ontology** for linked questions.

```sh
.venv/bin/python -m nasa facts Ingenuity --predicate developed_by
.venv/bin/python -m nasa ask --ontology "Where did Flights 68 and 69 take place and which leg showed the best coherence across the frequency range?"
make check
make audit
```

See the [operator guide](OPERATIONS.md) for the API, SQL examples and reproduction.

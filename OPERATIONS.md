# Operator guide

Run from the repository root. The reference machine uses Python 3.12 on Apple silicon. Use a Python version with matching wheels for the [locked environment](requirements.lock). Make and Node are needed for the full check suite. No API key is needed.

## Build the local collection

1. Run `make setup` to install packages into `.venv`. Use `make setup PYTHON=/path/to/python3.12` if needed.
2. Run `make index` to fetch the pinned public PDFs and models, validate SHA-256 digests, extract pages, and replace the local index. Files in `data/` stay outside Git. A mismatched cache file stops the build. Move that specific file aside and retry only after checking the origin. Never update a digest simply to bypass a mismatch.
3. Run `make ontology` to build the graph for the optional controls and check suite. Start `make serve`. Open [the local app](http://127.0.0.1:8765/). Use Ctrl+C to stop. This is a single-user loopback service. Keep it off public networks. Search and previews use the local index, models and PDFs. Following a NASA link opens the external source.

For new discovery, run `make discover`. [The importer](nasa/corpus.py) requests the [NTRS search API](https://ntrs.nasa.gov/api/citations/search?q=Orion&size=50) once for each of four terms. It keeps the first non-draft STI PDF per public report in the configured publication types. There is no pagination in this snapshot. Discovery reuses cached search JSON. Move the four search JSON files from `data/raw/` aside for a fresh sample. Inspect `data/candidate.json` separately from the evaluated [manifest](nasa/manifest.json). New releases need a new index and an independent evaluation.

Quality estimates text readability. The score is 70% the share of pages containing at least 25 alphabetic words of three or more letters, plus 30% the share of alphanumeric or whitespace characters. It does not judge scientific merit. No OCR runs. Scans, equations, diagrams, tables, ligatures and broken word spacing are weaknesses. Source PDFs remain viewable even if a page has no searchable text.

## Retrieval and evidence

[PDFium extraction](nasa/corpus.py) normalizes whitespace, removes control characters and joins lower-case line-break hyphenation. [Windowing](nasa/index.py) splits on sentence boundaries within each physical page, protects common abbreviations and overlaps long sections. Page one includes the cover. Printed page numbers can differ.

[The engine](nasa/search.py) retrieves passages with BM25 and an exact NumPy dot product over unit-normalized MiniLM vectors. Each path contributes up to 64 ranks to reciprocal rank fusion with offset 20. The MS MARCO cross-encoder scores the first 24 fused candidates. The best passage per distinct page determines the ranking. Below a top logit of 6.0 the system declines to answer. Above the cutoff it returns the extracted passage unchanged. Relevance alone can mistake a related statement for an answer. Cross-page reasoning and free-form synthesis are outside the scope of this release.

Both [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) and [ms-marco-MiniLM-L-6-v2](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L-6-v2) run with the CPU backend in ONNX Runtime. [Artifact pins](nasa/models.py) include both tokenizers. Use the reference architecture when comparing logits. Small differences near the cutoff can change decisions. The interface uses the Brahman OS kit and [Geist fonts](nasa/web/GEIST-OFL.txt).

## API

```sh
curl -sS http://127.0.0.1:8765/api/reports
curl -sS http://127.0.0.1:8765/api/search \
  -H 'Content-Type: application/json' \
  -d '{"question":"How close to the landing target was Orion required to land?"}'
```

Supply a nonempty question up to 500 characters. The response includes an answer, citation with NTRS ID, physical page and PDF link, ranked page candidates, and a raw score. On abstention both answer and citation are null. Candidate pages are diagnostics. Do not treat them as citations. The same object is available with `.venv/bin/python -m nasa ask --json "question"`.

## Verification

- `make check` runs Ruff, JavaScript syntax checks, mypy, unit and local integration tests and the wheel build. Index first. The archive test re-scores saved predictions against PDF text without asking the questions again.
- With the server running, `make browser` uses Chrome and a resolvable Playwright module. Set `NODE_PATH` to an existing module directory when needed. The optional test writes screenshots to `data/screens/`.
- `make dev` evaluates only the development file. `make held-out` explicitly reproduces the frozen test run. Both write timestamped JSON outside the release evidence. Preserve the [original decisions](results/test.json) and use a fresh split for future tuning.

## Ontology

Build with `make ontology` after indexing. Restart the server after rebuilding. The graph is a local derivative of the pinned collection, stored in `data/ontology.sqlite` outside Git. The default CLI and API search paths still call the [original engine](nasa/search.py). Opt in with `--ontology` on the CLI or a JSON boolean `"ontology": true` in the search body. A single clause follows the original answer contract. A recognized pair returns `parts`, a list of quoted answers with separate citations. An empty list means abstention.

```sh
.venv/bin/python -m nasa facts MEDA --mentions --limit 3
.venv/bin/python -m nasa facts --kind Mission --predicate occurred_on
curl -sS 'http://127.0.0.1:8765/api/facts?term=Ingenuity&predicate=developed_by'
curl -sS 'http://127.0.0.1:8765/api/facts?term=MEDA&mentions=1'
```

The facts endpoint accepts entity term, kind, report ID and predicate filters and returns up to 40 rows. Set `mentions=1` to look up occurrences instead of edges and omit the predicate. The [SQLite views](nasa/graph.py) support queries over the whole graph. For example, follow an instrument to a property and then to a measurement in the same passage.

```sql
SELECT a.source, a.target AS property, b.target AS measurement, a.quote, a.url
FROM triples a JOIN triples b
  ON a.target_id = b.source_id AND a.passage_id = b.passage_id
WHERE a.predicate = 'reports' AND b.predicate = 'has_value'
  AND a.source_kind = 'Instrument';
```

### Evidence model

[Extraction rules](nasa/concepts.py) match a [reviewable term and alias list](nasa/vocabulary.json), dated expressions, mission and flight identifiers, instrument models and numeric values with units. Only terms present in the indexed text become nodes. The identity key is type plus canonical label. Component names describe concepts shared across reports, not physically identical hardware. Measurements are value and unit literals. Use their surrounding text to distinguish limits, predictions, flight values and configurations.

Each mention links a node to a report, physical page, character range and exact normalized passage. Overlapping windows can repeat a span. Typed language patterns check direction, intervening text, negation and unit compatibility before connecting two mention IDs. A triple keeps the original passage as evidence. Both endpoints must occur within that passage. A mention alone does not assert a domain relationship. Report hashes and PDF links are in the report table. The builder checks all locations before replacing the database atomically. It fingerprints the index, manifest, vocabulary and extraction code. The logical graph digest uses ordered data rows rather than SQLite file bytes.

A page link proves provenance only. The vocabulary can miss synonyms or collapse different meanings, date recognition can include publication dates, and the parser can infer too much from a noun phrase or a bibliography. For example, “may affect” can yield a broader association with the radiator as well as the qualified heat-rejection relation. Inspect the quote before relying on an edge.

### Search and evaluation

[Linked search](nasa/linked.py) recognizes two explicit interrogative clauses or a comparison. It searches each clause, adds up to eight passages by walking from query entities to mentions and matching predicates, and reranks with the existing cross-encoder. The pair scorer favors shared concepts and reports. Context on the same page may supply a connecting entity. The returned bridge identifies the relevant passage IDs or the shared report. A bridge is retrieval context, not an extra factual claim. A weak follow-up with a pronoun can be rescored with a shared concept. The two relevance logits must reach 3 and 6 in either order and the passages need a connection. This is experimental and does not handle arbitrary multi-step reasoning.

The [comparison](evals/relations/run.py) times each engine on identical inputs. The split control requires the original cutoff on each clause. The matched control uses the same 3/6 policy without graph expansion, connection scoring or a connection requirement. Its stronger complete-answer count on the test set is evidence against promoting the graph. The original baseline stays selected. Single-clause parity comes from delegation to the original engine.

Run `make relation-dev` to evaluate development queries, `make audit` to replay the saved evidence and `make relation-test` only to reproduce the frozen comparison. The latter is no longer a fresh test for future work. Use fresh questions and independent labels for any tuning beyond this release. The benchmark includes paired requests as well as indirect references. One author selected the pages, wrote the questions and implemented the rules. No independent extraction accuracy benchmark has been run.

# Relation evaluation plan

Baseline is the unmodified Engine.ask at 922f22e. Use the same frozen NTRS snapshot, PDF text, ONNX files and question strings for all systems. Retain the original development and test benchmarks exactly. Add two report-disjoint sets of linked questions (13 development and 16 test positives, 10 unsupported per split). The split follows the original source partition. These are hand-authored from the reports by the implementer, with some overlap in facts with the first benchmark. They are a targeted stress test, not an independently blinded sample.

## Hypothesis and decision

A shared entity should help retrieve the second piece of evidence when a question names the subject only once. A graph should also prevent answering an unsupported second part with a related fact. A correct chain needs two answers backed by two different PDF pages. The current single-excerpt baseline cannot deliver two citations, so also run an ablation that separates clauses and retrieves them independently with the original engine. Record query time, build time, size, abstention and errors. No test-outcome tuning.

Before switching defaults require all of the following on held-out data.

1. On each benchmark meet recall@5 ≥ 0.85, citation validity ≥ 0.95 and ≥ 8/10 correct abstentions. On the original set retain at least the baseline's supported answers and no lower score on any bar.
2. On the relation set deliver complete answers on at least 60% of positives and gain at least 20 percentage points over the unmodified baseline.
3. Beat the clause ablation on complete answers. Report costs even if all gates pass. A tie keeps the baseline.

## Scoring

For original questions use the frozen scorer. A multi-citation response cannot pass the original single-answer contract. Do not expose the split, question ID or evidence labels to any engine. The new primary recall@5 is the fraction of positives with **both** designated report/page pairs among the first five unique pages, even when abstaining. Also report the fraction of individual pages found. Record dense-only recall using the original audit output.

Count citations individually. Each must reproduce a nonempty passage of the normalized PDF text, contain the reference substring, point to the specified NTRS PDF and physical page and appear in the top five. Duplicate pages cannot earn extra credit. Every answer on a negative counts against precision. No citations means zero validity. A complete answer requires all and only the two valid citations. Partial answers earn no chain credit. Count abstention only when no answer or citation was returned. Use the same definitions for baseline and ablation. Single reference anchors can reject alternative evidence. Scores measure text support, not general entailment.

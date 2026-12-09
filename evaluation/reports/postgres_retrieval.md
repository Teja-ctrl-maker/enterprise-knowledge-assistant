# PostgreSQL retrieval evaluation

**Approved acceptance bar: PASS.**
The lexical path ran in read-only transactions through app_user on the pinned public GitLab snapshot.
Question fixture SHA-256 `a46291d04122ea496afacf80bc691ceb4d6335c3af2d4acf9e227146a9b3675e`.

| Top-five check | Whole question | Assisted keywords | Implemented retrieval |
| --- | ---: | ---: | ---: |
| Complete answerable documents | 0/12 | 7/12 | 12/12 |
| Complete supported excerpts | Unmeasured | Unmeasured | 12/12 |

- Cross-source cited excerpts, 4/4. Earlier assisted hits that regressed, none.
- Missing and ambiguous controls, 5/5. Simulated source exclusions, 3/3.
- Returned excerpts verified against pinned source bodies, 360. Source-level citations without a unique raw span, 0.
- Document Recall@5 1.000, Precision@5 0.267, MRR 0.892, nDCG@5 0.918.
- Retrieval median 444 ms, max 1235 ms with 3 concurrent evaluator workers.

| Case | Gold document ranks | Evidence or control |
| --- | --- | --- |
| P01 | 1 | PASS |
| P02 | 1 | PASS |
| P03 | 1 | PASS |
| P04 | 1 | PASS |
| P05 | 1 | PASS |
| P06 | 5 | PASS |
| P07 | 1 | PASS |
| P08 | 1 | PASS |
| P09 | 2, 1 | PASS |
| P10 | 2, 1 | PASS |
| P11 | 2, 1 | PASS |
| P12 | 5, 2 | PASS |
| P13 | 1 | PASS |
| P14 | n/a | PASS |
| P15 | n/a | PASS |
| P16 | 4 | PASS |
| P17 | 1 | PASS |
| P18 | miss | PASS |
| P19 | miss | PASS |
| P20 | miss | PASS |

The 20 cases informed implementation and measure regressions on this fixture. The controls score retrieval evidence and coverage metadata. Generated answers are outside this test.

Run `& '.venv/Scripts/python.exe' -B -m evaluation.evaluate_postgres` from the project root.

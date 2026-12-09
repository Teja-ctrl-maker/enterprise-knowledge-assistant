# BM25 and review-section retrieval comparison

The review-section rule recovered both previously missed passages. Complete top-five evidence rose from 11/12 to 12/12 on answerable questions and from 4/5 to 5/5 on questions with missing or ambiguous information.

## Method

The baseline and the updated rule used the same 20 questions, verified citations, and SQLite database. Each run opened the database in read-only mode. The verified questions and database had the same SHA-256 hashes as the original baseline.

The rule applies when a question references exactly one known incident by issue number. A cause question looks for the matching review's root-cause section. A count question looks for its `Key Information` section. The highest-ranked eligible BM25 candidate can take one of the five slots. If it is already present or no eligible section appears among BM25's matches, the existing ranking is used. When a slot is needed, the rule displaces the lowest-ranked unrelated passage first and uses the fifth result as a fallback. The rule works on the list returned by the same SQL source filter as the baseline.

## Results

| Top-five check | BM25 | BM25 with review section |
| --- | ---: | ---: |
| Complete evidence on single-source questions | 6/6 | 6/6 |
| Complete evidence on cross-source questions | 5/6 | 6/6 |
| Complete evidence on all answerable questions | 11/12 (91.7%) | 12/12 (100%) |
| Required evidence groups found on answerable questions | 17/18 | 18/18 |
| Complete context on missing-information questions | 2/3 | 3/3 |
| Complete context on ambiguity questions | 2/2 | 2/2 |
| Original simulated source exclusions | 3/3 | 3/3 |
| Additional review-withheld checks on Q07 and Q15 | 2/2 | 2/2 |

### Q07 and Q15

| Question | Evidence | Before | After |
| --- | --- | ---: | ---: |
| Q07 · July 2023 outage | Background-job impact in [incident #15997](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997), original lines 5–8 | 1 | 1 |
| Q07 · July 2023 outage | Terraform root cause in [review #15999](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/15999), original lines 36–42 | 19 | 5 |
| Q15 · GitLab Duo outage | User-access impact in [incident #21192](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21192), original lines 3–14 | 5 | 4 |
| Q15 · GitLab Duo outage | Workflow count in [review #21208](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208), original lines 25–33 | 15 | 5 |

Q15's two passages now surface both the reported user-access impact and the count of 1,266 workflows. The indexed records leave the distinct-person count unanswered.

### Regressions and source filters

The other 18 questions returned the same five passages in the same order. Every verified evidence group that appeared in the original top five still appears there. In the source-filter runs, the withheld source was absent from all returned passages for Q18, Q19, Q20, and from the two targeted runs withholding reviews #15999 and #21208. The tests use simulated exclusions of public records. Generated answers, enterprise authentication, and performance on unseen questions are outside this comparison.

## Reproduce

Run these commands from the project root:

```powershell
python evaluation/evaluate_bm25.py verify-gold
python evaluation/evaluate_bm25.py compare
```

The comparison prints both rankings for every question and lists any lost top-five evidence or source-filter failures. The [original report](bm25_baseline.md) contains all 20 questions, expected answers, and source citations.

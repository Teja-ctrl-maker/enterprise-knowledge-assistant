# GitLab BM25 retrieval baseline

SQLite FTS5 returned all required evidence in the first five passages for **11/12 (91.7%)** answerable questions. The 11/12 overall and 5/6 cross-source scores meet the proposed retrieval thresholds of 10/12 overall and 5/6 cross-source. The scores describe retrieval on this snapshot.

## Verification and method

- Reviewed 20 questions against the original GitLab Markdown before ranking. The verification command matched all 31 cited alternatives against their original source lines and checked the hashes of all 13 original files. The JSON defines acceptable alternatives where the same evidence appears more than once.
- Used the existing FTS5 index with SQLite's default BM25 weights. Each question was lowercased, split into word and number terms, stripped of a fixed list of common words, and queried with OR. Ties use passage row ID. No expected answer text or source filter enters the unrestricted query.
- A question has complete evidence at five when each required fact has at least one matching source passage in ranks 1–5. A match requires the verified source ID, original line range, and evidence text. Ranks beyond five help diagnose misses. Every expected evidence group exists in the index.
- For missing or ambiguous questions, the score reflects retrieval of the context needed to explain the gap or discrepancy. For visibility tests, the same question runs twice. The second run uses a SQL source exclusion before ranking results. The sources are public, and this simulates filtering. Answer quality, abstention, and enterprise authentication require their own evaluations.
- The database was opened with `mode=ro` using SQLite 3.53.2. Its SHA-256 was identical before and after the run.

| Measure | Result |
| --- | --- |
| Single-source questions with all evidence in the top five | 6/6 |
| Cross-source questions with all evidence in the top five | 5/6 |
| Required evidence groups found across answerable questions | 17/18 |
| Missing-information questions with all relevant context in the top five | 2/3 |
| Ambiguity questions with all relevant context in the top five | 2/2 |
| Simulated source exclusions with evidence in the unrestricted top five and no returned passages from the withheld source | 3/3 |

## Questions, verified answers, and ranks

Ranks follow the order of the cited evidence groups. Issue citation line numbers refer to the original Markdown in `data/raw`. The visibility rows show unrestricted ranks and the result of the filtered run.

| ID | Question | Expected answer and original evidence | Evidence ranks | Top-five outcome |
| --- | --- | --- | --- | --- |
| Q01 | In incident #15997, until what time were Sidekiq background jobs degraded? | Until 19:00 UTC on July 7, 2023. [#15997, line 7](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997) | 1 | Complete |
| Q02 | For incident #17054, when was mitigation declared after the user-facing disruption ended? | GitLab declared mitigation at 17:57 UTC on October 30, 2023. The service disruption had ended at 16:15 UTC. [#17054, line 24](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/17054) | 1 | Complete |
| Q03 | What HTTP status would customers have seen when GitLab.com went down on September 3, 2024? | HTTP 503. [#18491, line 32](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/18491) | 1 | Complete |
| Q04 | What memory size did GitLab temporarily scale Redis trace chunks to during the September 10, 2024 incident? | The review reports a temporary increase to 120G of memory. [#18539, line 51](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/18539) | 2 | Complete |
| Q05 | What should the Engineer On Call do with high-severity incidents before ending the daily shift? | Make sure severity 1 and 2 incidents have been handed over. If the recipient is unclear, ask the next on-call engineer to take the incident lead role. [Checklist, line 40](https://gitlab.com/gitlab-com/runbooks/-/blob/master/on-call/checklists/eoc.md#L40) | 1 | Complete |
| Q06 | How quickly does GitLab's checklist say the Engineer On Call should be prepared to respond to alerts? | Within 15 minutes during on-call time. [Checklist, line 12](https://gitlab.com/gitlab-com/runbooks/-/blob/master/on-call/checklists/eoc.md#L12) | 1 | Complete |
| Q07 | In incident #15997, when did degradation of background jobs end, and what triggered the outage? | Background jobs were degraded until 19:00 UTC. Applying an out-of-sync Terraform infrastructure plan caused unintended removal of production services. [#15997, line 7](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997) · [#15999, lines 38–41](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/15999) | 1, 19 | Partial |
| Q08 | For incident #17054, when was mitigation declared and why did replication lag increase load on the primary database connection pool? | Mitigation was declared at 17:57 UTC. Replication lag exceeded the staleness tolerance, so most read-only queries were no longer offloaded to replicas and added demand to the primary pool. [#17054, line 24](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/17054) · [#17057, line 29](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/17057) | 4, 1 | Complete |
| Q09 | In incident #18490, which Patroni clusters did the incident say were restarted, and which cluster was meant to be stopped according to the review? | The incident issue says v14-main and v14-ci were restarted. The review identifies the intended target as the new patroni-main-v16 cluster. [#18490, line 9](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/18490) · [#18491, line 47](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/18491) | 1, 2 | Complete |
| Q10 | For Sidekiq incident #18538, when did the issue report workers processing the queue again, and how long after the pod restart did the review say the queue was empty? | The issue reported workers processing jobs again at 16:03. The review says the queue was empty about 15 minutes after the pod restart. [#18538, line 23](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/18538) · [#18539, line 55](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/18539) | 1, 2 | Complete |
| Q11 | For the December 18, 2024 web and websocket degradation, which temporary Redis setting did the incident restore to normal and which stale feature flag did the review identify? | The incident restored the max-client setting on redis-cluster-shared-state to normal. The review identifies use_primary_store_as_default_for_db_load_balancing as the stale flag. [#19025, line 17](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/19025) · [#19028, line 29](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/19028) | 4, 1 | Complete |
| Q12 | In incident #21192, what operational changes remained paused while the CI backlog recovered, and how many GitLab Duo workflows did the review say were affected? | Deployments and feature flag changes remained paused. The review reports 1,266 unique Duo workflows. [#21192, line 9](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21192) · [#21208, line 27](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208) | 3, 5 | Complete |
| Q13 | How many individual GitLab.com users were affected during outage #15997? | The indexed review says all customers were affected and points to an ongoing investigation. The paired descriptions give no numeric count of individual users. [#15999, lines 27–29](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/15999) | 2 | Complete |
| Q14 | How many distinct customer accounts saw server errors during the December 18, 2024 web and websocket degradation? | The indexed review says any GitLab.com user could have experienced intermittent 5xx errors. The paired descriptions give no count of distinct affected accounts. [#19028, line 17](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/19028) | 2 | Complete |
| Q15 | How many distinct people lost access to GitLab Duo during incident #21192? | The indexed incident reports that all users lost access to Duo features. The review counts 1,266 unique Duo workflows, and the paired descriptions give no count of distinct people. [#21192, line 5](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21192) · [#21208, line 27](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208) | 5, 15 | Partial |
| Q16 | Was the incident summary's impact duration the same as the Web and API outage duration on July 7, 2023? | The issue gives a Web/API 503 window of 16:25–18:42 UTC, or 137 minutes. Its executive summary labels the broader impact as approximately 16:15–19:36 UTC and prints 231 minutes. Those broader endpoints give 201 minutes, so the stated figure and timestamps disagree as well as describing a different scope. [#15997, line 6](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997) · [#15997, line 24](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997) | 3, 1 | Complete |
| Q17 | What was the total impact duration in the February 3, 2026 GitLab Duo incident review? | The review states 4 hours 53 minutes, while its 12:30–17:44 UTC start and end times span 5 hours 14 minutes. Report the discrepancy. [#21208, lines 30–32](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208) | 1 | Complete |
| Q18 | Which feature flag was disabled in the October 30, 2023 bulk import incident review? | bulk_imports_batched_import_export. [#17057, line 43](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/17057) | 2 | Excluded by filter |
| Q19 | How many failed requests did the September 10, 2024 Sidekiq review report during the initial database I/O stall? | 2,000,000 failed requests during the initial five-minute stall, corresponding to 12% of total traffic. [#18539, line 21](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/18539) | 1 | Excluded by filter |
| Q20 | What does GitLab's on-call checklist recommend reading at the beginning of the daily shift to learn about ongoing incidents? | Read the on-call handover issue assigned by the previous Engineer On Call. [Checklist, line 33](https://gitlab.com/gitlab-com/runbooks/-/blob/master/on-call/checklists/eoc.md#L33) | 1 | Excluded by filter |

## Misses

- **Q07.** The background-job impact was rank 1. The root-cause passage was rank 19. A generic checklist from the same review ranked 3rd with words from the question but without the cause. [Incident issue](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997) · [Incident review](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/15999)
- **Q15.** General Duo impact was rank 5. The metrics table distinguishing 1,266 workflows from individual people was rank 15. The top five contained too little evidence to make that distinction. [Incident issue](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21192) · [Incident review](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208)

## Reproduce

From the project root, run:

```powershell
python evaluation/evaluate_bm25.py verify-gold
python evaluation/evaluate_bm25.py run
```

The second command prints the query, ranks, and retrieved passage locations for each case.

- Question set SHA-256 `2aafedd4068b1e2dc5cdbbe5e0805949bdea72a14b88f9169f8e5be8b0ffad90`
- SQLite database SHA-256 `d6759bf9aeaa5f02dec789cba6d0743021f7909f96a8117a575a5bcb94e7c70c`

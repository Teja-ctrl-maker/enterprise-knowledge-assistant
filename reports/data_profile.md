# Phase 3 — GitLab data profile

Phase 3 normalized **5,744 records** from the pinned Phase 2 snapshot.
The original records and their source metadata remain in the raw snapshot. The processed records keep source IDs, commit or update versions, and original file or batch-line locators.

## Source counts and quality

| Source | Input records | Normalized | Input storage bytes | Null / empty body | p50 / p95 characters | Duplicate IDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Handbook | 4,194 | 4,194 | 44,293,706 | 0 / 79 | 5,995 / 33,166 | 0 |
| Product docs | 300 | 300 | 5,436,250 | 0 / 0 | 6,995 / 37,574 | 0 |
| Native incidents | 225 | 225 | 1,807,875 | 0 / 0 | 3,905 / 5,186 | 0 |
| Incident reviews | 25 | 25 | 595,675 | 0 / 0 | 15,852 / 25,193 | 0 |
| Product issues | 500 | 500 | 3,113,292 | 0 / 0 | 1,960 / 14,458 | 0 |
| Merge requests | 500 | 500 | 3,657,396 | 0 / 0 | 2,136 / 5,789 | 0 |
| Notes | 0 | 0 | 0 | 0 / 0 | — | 0 |

The JSON companion contains the full per-source date ranges, extensions, null and empty rates, character percentiles, full label and state counts, merge statuses, and language estimates.

## Evidence and coverage

- Handbook language labels: en 3,985, undetermined 209.
- Product docs language labels: en 294, undetermined 6.
- Native incidents language labels: en 225. Dated records span 2024-12-16T13:12:32.755000Z to 2025-06-03T07:53:12.228000Z (225 supplied time-zoned timestamps). States: closed 225. Most frequent labels: Incident::Resolved (214), incident (213), Source::IMA::IncidentDeclare (177), severity::3 (105). Public contributor IDs observed: 63.
- Incident reviews language labels: en 25. Dated records span 2025-10-30T18:30:30.188000Z to 2026-10-28T09:26:06.055000Z (25 supplied time-zoned timestamps). States: closed 25. Most frequent labels: incident-review (25), automation:ml (23), backend (17), type::bug (17). Public contributor IDs observed: 39.
- Product issues language labels: en 498, undetermined 2. Dated records span 2024-07-24T02:32:36.050000Z to 2026-12-09T17:06:49.248000Z (500 supplied time-zoned timestamps). States: closed 28, opened 472. Most frequent labels: automation:quick-win-judged (261), type::feature (223), backend (168), type::maintenance (157). Public contributor IDs observed: 227.
- Merge requests language labels: en 499, undetermined 1. Dated records span 2024-12-17T06:06:36.390000Z to 2026-12-09T17:04:19.129000Z (500 supplied time-zoned timestamps). States: closed 18, locked 1, merged 158, opened 323. Most frequent labels: gitlab-bot::category::project-rules (332), backend (326), security-review::completed (322), roulette-experiment::reviewer-column-hidden (320). Public contributor IDs observed: 335.

Across the API sources, **493** public GitLab contributor IDs support **4,066** item-role records. Roles reflect fields in the source payloads.
The normalized snapshot has **358** explicit relationships, including **22** whose targets are absent from the snapshot.
Absolute links are matched against unique normalized source URLs. Production-to-product references are separately checked against the original issue description. Unresolved links remain references with a null target.
GitLab's parent records contain declared note counts. The notes API gaps leave the collected note count at zero.
There are **105** extra non-empty records with an identical cleaned body. Distinct source identities were preserved.

## Redaction and limitations

The normalization removes common credential patterns, personal email addresses, and URL query values from processed text. The review ledger contains source locators and event counts.
Redaction is pattern-based. Its counts indicate pattern matches and can include placeholders. Language is estimated from declared tags or an English text heuristic, with uncertain records marked undetermined. Date-only or timezone-free values retain their source text where available and have a null UTC timestamp.

## Chunk and storage estimate

Four Unicode characters per token estimates **12,584,540 tokens** across normalized bodies.
A starting experiment of **512 tokens** per chunk and **64 tokens** of overlap estimates **30,291 chunks**. Actual heading boundaries and the eventual tokenizer can change this count.
Float32 vectors alone would require **121,164 × D bytes**, where D is the future model dimension.
Normalized body text is **50,372,972 UTF-8 bytes**. The item JSONL adds **21,335,505 bytes** of metadata and serialization. Contributor and relationship JSONL files add **1,599,108 bytes**.
PostgreSQL storage and index overhead remain unmeasured. The vector dimension and chunking policy are still proposals.

Phase 4 requires separate approval of the data scope and database setup.

# Phase 2 — Bounded public GitLab collection

## Outcome

The approved anonymous collection completed. The main corpus contains 4,194 pinned handbook documents, 225 typed production incidents, 25 production review issues, 500 product issues, 500 product merge requests, and 300 product documentation records. Authenticated resources remain coverage gaps.

## Collection method and provenance

- Production project **7444821** and product project **278964** were the only API projects queried. The paged samples used the inclusive UTC window **2024-01-01 00:00:00 to 2026-12-09 17:08:21**, sorted by creation time. The 250 production slots were split between explicitly typed incidents and issues marked `incident-review`.
- Direct product issue and merge request links in the production descriptions were tried first, up to 25 target IIDs of each type. Those linked records could predate the fallback window. The remaining slots were filled from the dated product lists. The links are citation evidence, and their text does not establish causation or resolution.
- The handbook reuses the clean Phase 1 checkout at `9ace3bdcc0443d33122a7fe10049c1d4306aceb7`. Every eligible Markdown file under `content/handbook/` fit the 128 MiB selection budget. The selected files occupy **44,293,706 bytes (42.24 MiB)**.
- Product documentation was sampled at Git commit `dce57dee855e9575ce4ab653513eebe846fe719b`. There are 100 Markdown files each under `doc/development`, `doc/administration`, and `doc/user/project`. The collector checked each decoded file against its GitLab SHA-256 before storing the original API record.
- The collector follows GitLab pagination metadata on the original API endpoint and query. It applies byte, record, and request caps, deduplicates records by source identity, and checkpoints each atomic batch. Each JSONL file begins with request metadata followed by the original fields of the accepted API records. The manifest records URLs and parameters, project identifiers, UTC, source licenses, record counts, and file checksums. [GitLab REST API pagination](https://docs.gitlab.com/api/rest/#pagination) · [GitLab repository files API](https://docs.gitlab.com/api/repository_files/)
- Public handbook and product-documentation licensing references identify CC BY-SA 4.0. The collector retains public issue and merge request content locally while reuse terms for those records and embedded material remain source-specific. [Handbook license](https://handbook.gitlab.com/handbook/about/handbook-usage/#external-use-of-the-handbook) · [GitLab documentation license](https://docs.gitlab.com/legal/developer_certificate_of_origin/#license)

## Actual counts and storage

| Source | Approved cap | Saved records | JSONL files | File bytes |
| --- | ---: | ---: | ---: | ---: |
| Typed production incidents | 225 | 225 | 5 | 1,807,875 |
| Production review issues | 25 | 25 | 1 | 595,675 |
| Product issues | 500 | 500 | 29 | 3,113,292 |
| Product merge requests | 500 | 500 | 35 | 3,657,396 |
| Product Markdown responses | 300 | 300 | 300 | 5,436,250 |
| Notes | 5,000 | 0 | 0 | 0 |
| Documentation tree catalog | Bounded by documentation selection | 300 selected tree entries | 8 | 57,918 |
| Closing-issue responses | 10 sampled merge requests | 0 listed issues | 10 | 5,830 |

The new batches total **14,674,236 bytes (13.99 MiB)** across **388 JSONL files**, including catalog and relationship response files. The size excludes the reused handbook and the checkpoint manifest. The `C:` drive had **10.79 GiB free** after collection.

The collection recorded **394 API requests** against a 450-URL budget. **388** returned HTTP 200 and **6** returned HTTP 404. Network retries were **0**. All paginated collection requests succeeded. Separate from that total, a Phase 2 preflight request for public product issue comments returned HTTP 401.

The selected production descriptions contain **67 direct link occurrences** to **63 unique product targets**. The snapshot contains **44** of those targets, supporting **45** occurrences. Of the 19 unresolved targets, six returned 404 and thirteen fell outside the preference cap and were absent from the fallback lists. All ten closing-issue samples returned HTTP 200 and empty lists for the cases sampled.

## Access gaps and recovery

| Coverage gap | Request | HTTP | Observed in |
| --- | --- | ---: | --- |
| production label catalog | `GET /projects/7444821/labels?search=severity` | 401 | Phase 1 |
| production review notes | `GET /projects/7444821/issues/20942/notes` | 401 | Phase 1 |
| production structured issue links | `GET /projects/7444821/issues/20942/links` | 401 | Phase 1 |
| product issue notes | `GET /projects/278964/issues/646034/notes?activity_filter=only_comments&per_page=5` | 401 | Phase 2 preflight |
| product merge request notes | `GET /projects/278964/merge_requests/279644/notes` | 401 | Phase 1 |
| product merge request discussions | `GET /projects/278964/merge_requests/279644/discussions` | 401 | Phase 1 |
| production item #20939 | `GET /projects/7444821/issues/20939` | 404 | Phase 1 |

Six direct product issue requests returned **HTTP 404 Not Found**: [607116](https://gitlab.com/api/v4/projects/278964/issues/607116), [596320](https://gitlab.com/api/v4/projects/278964/issues/596320), [602746](https://gitlab.com/api/v4/projects/278964/issues/602746), [604640](https://gitlab.com/api/v4/projects/278964/issues/604640), [604991](https://gitlab.com/api/v4/projects/278964/issues/604991), [600089](https://gitlab.com/api/v4/projects/278964/issues/600089). Their exact visibility or lifecycle status remains unresolved. The fallback list filled the issue cap. The manifest records those failures separately from successful empty results.

Optional status RSS collection remains deferred. Phase 1 already checked the published feed URL. The anonymous notes cap yielded zero records because the relevant comment and discussion probes required authentication.

The first run saved the production, product, and sampled closing-issue data, then stopped before the first documentation request.

```text
Production and product batches saved [verified]
  → Documentation tree URL construction [TypeError: api_url() got multiple values for argument 'path']
  → Documentation requests and checksum verification [completed after resume]
```

The endpoint helper's first argument was also named `path`, which collided with GitLab's `path` query parameter. Renaming the argument and testing the exact tree URL resolved the error. The resumed run reused the checkpoint with 86 recorded requests. SHA-256 comparison confirmed that all **80** saved pre-resume batches were preserved byte for byte.

## Commands, files, and verification

```powershell
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' collect
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'pipelines/prepare_gitlab_data.py' verify
```

The `collect` command was run initially, after the URL fix, and again to verify the completed snapshot. The preflight GET, independent inventory and checksum checks, and PowerShell hash and disk checks were run separately.

| File or folder | Purpose |
| --- | --- |
| `config/sources.yaml` | Source IDs, date window, document revision, and collection caps. |
| `src/ingestion/collect_gitlab.py` | Anonymous API collector, checkpoint resume, and stored-file verification. |
| `tests/ingestion/test_collect_gitlab.py` | Software tests for pagination scope, response deduplication and limits, resume, error handling, and documentation query encoding. |
| `data/raw/incidents/`, `issues/`, `merge_requests/`, `product_docs/`, `relationships/` | Raw JSONL batches. The comments endpoint yielded no raw note records. |
| `data/manifests/phase_2_gitlab.json` and `phase_2_catalog/` | Request ledger, checksums, observed references, and documentation tree entries. The empty lock file protects the collection from simultaneous writers. |
| `docs/PROJECT_STRUCTURE.md` and `reports/phase_2_collection.md` | Project navigation and this Phase 2 checkpoint. |

All five software tests passed. The stored-file verifier passed, and separate checks verified the document hashes, source counts, date boundaries, and absence of duplicate corpus identities. Running the collector again left the completed checkpoint hash unchanged. The original SQLite database hash matched the prior checkpoint, and its read-only verification passed.

## Phase 3 approval gate

The verified raw snapshot is ready for separately approved profiling and normalization. The next phase would inspect field coverage and duplicates, normalize text and provenance, and redact sensitive values from processed output. The approved work stopped at the Phase 2 collection checkpoint.

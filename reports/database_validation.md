# Phase 6 database acceptance

Completed 9 December 2026. The PostgreSQL 16.16 database on loopback passed source verification, restart persistence, and logical restore to a separate local database. The [inventory](final_data_inventory.json) includes manifest hashes, source evidence, row fingerprints, and recovery timings.

## Original GitLab sources

All six anonymous verification requests returned HTTP 200. For the handbook and product documentation, the bytes from the pinned GitLab revisions matched the original Markdown. For the four API records, all nine checked fields matched their raw JSONL records, including identity, title, description, state, and update time. All six database records matched the normalized body hash, URL, revision, and raw locator.

| Sample | Raw evidence | Original |
| --- | --- | --- |
| Handbook usage | `handbook/content/handbook/about/handbook-usage.md`, pinned at `9ace3bd` | [Handbook usage](https://handbook.gitlab.com/handbook/about/handbook-usage/) |
| Product development guide | `product_docs/product_docs-c2da8cccc42d3b9bd986.jsonl`, line 2, pinned at `dce57de` | [Development guide](https://docs.gitlab.com/development/) |
| Production incident #19373 | `incidents/incidents-fe6ed2791e90533fbf20.jsonl`, line 5 | [GitLab incident](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/19373) |
| Production review #23353 | `incidents/incident_reviews-cf576912d0aa2b364aa6.jsonl`, line 2 | [GitLab review](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/23353) |
| Product issue #607703 | `issues/issues_linked-099e22efa85081624c9f.jsonl`, line 2 | [GitLab issue](https://gitlab.com/gitlab-org/gitlab/-/work_items/607703) |
| Product merge request !247205 | `merge_requests/merge_requests_linked-8ddcd25719cece9f22c0.jsonl`, line 2 | [GitLab merge request](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/247205) |

The six previously denied endpoint probes again returned HTTP 401. They cover the production label catalog, production review notes, structured issue links, product issue notes, product MR notes, and MR discussions. Production item #20939 again returned HTTP 404. The six earlier direct product-target 404s and deferred optional status feed remain recorded in the collection report. No uncollected note bodies were available for source sampling. [Phase 2 collection and coverage](phase_2_collection.md)

## Collection and load reconciliation

| Source | Phase 2 saved | Phase 3 accepted | Phase 6 database | Phase 2 rows beyond cap |
| --- | ---: | ---: | ---: | ---: |
| Handbook | 4,194 | 4,194 | 4,194 | 0 |
| Product documentation | 300 | 300 | 300 | 78 eligible tree entries |
| Production incidents | 225 | 225 | 225 | 25 |
| Production reviews | 25 | 25 | 25 | 25 |
| Product issues | 500 | 500 | 500 | 19 |
| Product merge requests | 500 | 500 | 500 | 25 |
| Note bodies | 0 | 0 | 0 | 0 |
| **Total item rows** | **5,744** | **5,744** | **5,744** | |

The Phase 2 request ledger contains 394 requests, including 388 HTTP 200 and six HTTP 404. The bounded fallback list filled the issue cap. The documentation catalog also filtered 422 ineligible tree entries. The corpus had zero duplicate source IDs, zero Phase 3 rejected rows, and zero Phase 5 rejected rows. Phase 3 recorded 43 redaction events and 105 repeated nonempty bodies across distinct source records. Those repeated bodies retain separate citations.

## SQL results

| Check | Actual result |
| --- | --- |
| Duplicate source keys and foreign keys | 0 duplicate keys and 0 orphan rows across 25 actual foreign-key checks |
| Issue state | 225 closed production incidents, 25 closed production reviews, 472 open and 28 closed product issues |
| Incident severity from GitLab | 9 critical, 22 high, 130 medium, 59 low, 5 unknown |
| Merge request state | 158 merged, 323 opened, 18 closed, 1 locked |
| Notes per parent | All 1,250 loaded issues, incidents, reviews, and merge requests had 0 collected note bodies. Their API-reported note counters sum to 9,670. |
| Incident evidence | All 225 classified incident IDs matched raw GitLab rows of native type `incident`. |
| Explicit relationship evidence | All 358 SQL rows matched the Phase 3 evidence. All 67 product references were present on their cited raw description lines. All 291 document links matched normalized source and target URLs. 336 rows resolve to loaded targets, with 22 retaining null target IDs. |
| Keyword and vector checks | The phrase `Sidekiq increased error ratio` returned only incident #19373. pgvector 1.0.0 returned distance 1 for the test vectors. |
| Application access | `app_user` connected and could read. A real SQL permission check rejected an update with SQLSTATE `42501` on both databases. |
| Same-snapshot retry | The migration checksum matched, the loader reported no rows changed, and the full primary comparison remained identical. |

## Restart and restore

1. Captured the primary database's 17 table fingerprints and wrote the custom-format archive using the server's PostgreSQL 16.16 tools.
2. Restarted only the Compose `db` service. It became healthy in **6.43 seconds** on the same named volume, `enterprise-knowledge-assistant_pgdata`. PostgreSQL's start time changed from **23:15:31 to 23:17:04 IST** for the successful recovery run. All 17 table fingerprints and the integrity checks matched the baseline.
3. Restored the archive in **11.60 seconds** into `enterprise_knowledge_restore_20261209_174700_403573`, a separate database on the same local PostgreSQL instance. All 17 fingerprints matched, including the 5,744 item rows. The restored schema, pgvector test, search, foreign keys, and application access passed. A final verification showed the source database was unchanged by the restore.

The verified archive is `data/backups/enterprise_knowledge_20261209_174700_403573.dump`, **18,979,496 bytes**. Its SHA-256 is `4a3190ffdbf53cb1ba7b11be3eeec398f5098322ca2db9e5e8b688c4490c131d`. Archive creation took **2.87 seconds**. Windows ACL inspection showed access for the current account, SYSTEM, and Administrators. Git ignores the archive and the local credential file. [PostgreSQL dump documentation](https://www.postgresql.org/docs/16/app-pgdump.html) · [PostgreSQL restore documentation](https://www.postgresql.org/docs/16/app-pgrestore.html)

### Recovered client error

```text
Primary PostgreSQL 16 database and restart [verified]
  → Windows pg_restore 17 into the first scratch database [failed]
      Expected: archive loads in one transaction
      Observed: unrecognized configuration parameter "transaction_timeout"
      Cause: the v17 client sent SET transaction_timeout = 0 to PostgreSQL 16
  → Container pg_dump 16 and pg_restore 16 into a new scratch database [passed]
```

Client version checks confirmed Windows 17.12 and container 16.16. The first scratch database contained no `enterprise` schema after the failure. The earlier archive `enterprise_knowledge_20261209_174526_951049.dump` and empty scratch `enterprise_knowledge_restore_20261209_174526_951049` remain as diagnostic artifacts. Use the verified archive above for recovery.

## Commands run and artifacts

```powershell
docker --context desktop-linux compose ps
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v
& '.venv/Scripts/python.exe' -B -m pip check
& '.venv/Scripts/python.exe' -B 'src/database/validate_handover.py' verify
& '.venv/Scripts/python.exe' -B 'src/database/validate_handover.py' recovery-test
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' migrate
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' load
```

The 5 ingestion and 6 normalization tests passed. The verifiers checked 4,584 pinned inputs, 7 normalization outputs, and the existing database migration. Separate bounded Python checks made the documented anonymous GET requests, matched raw locators and links, and compared the six samples with PostgreSQL. Recovery used `pg_dump --format=custom`, `docker compose restart --timeout 15 db`, and `pg_restore --single-transaction --exit-on-error`. Git ignore checks, archive SHA-256, and Windows ACL checks were run separately.

The [validation SQL](../database/verify_phase_6.sql) and [recovery runner](../src/database/validate_handover.py) make the database checks repeatable. The [inventory](final_data_inventory.json), [data dictionary](../docs/data_dictionary.md), [setup instructions](../README.md), and [handover](handover.md) describe what was delivered and what still requires approval.

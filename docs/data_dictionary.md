# GitLab data dictionary

## Scope and files

Phase 3 uses the Phase 2 public GitLab snapshot. The normalized JSONL files contain one JSON object per line, with UTF-8 text. Raw objects and Markdown stay in their original locations. The manifest records input and output hashes so every record can be traced and checked.

| File | Grain and key |
| --- | --- |
| data/processed/phase_3_gitlab/items.jsonl | One normalized item per source identity. Primary key is source_key. |
| data/processed/phase_3_gitlab/contributors.jsonl | One row per public GitLab user ID observed in an API role field. Primary key is contributor_key. |
| data/processed/phase_3_gitlab/item_contributors.jsonl | One observed role for a given item and contributor. Key is item_key, contributor_key, role. |
| data/processed/phase_3_gitlab/relationships.jsonl | One observed URL link from an item to a target. The source, target identity, type, and evidence URL distinguish links. |
| data/quarantine/phase_3_gitlab/review_ledger.jsonl | One redaction or exclusion event per affected source record. Evidence points to the raw item. |
| reports/data_profile.json | Source-level counts, field quality, coverage, and storage estimates. |
| data/manifests/phase_3_gitlab.json | Phase 2 snapshot ID, normalized output counts, and SHA-256 hashes of the inputs, outputs, and processor files. |

## items.jsonl

| Field | Type | Meaning |
| --- | --- | --- |
| source_key | string | Stable identity. Documents use the kind and repository-relative path. Issues and merge requests use the numeric project ID, entity type, and IID. Native incidents and reviews use the issue identity because GitLab returned them from the same issue namespace. |
| kind | string | handbook, product_docs, incident, incident_review, issue, or merge_request. A native incident requires the GitLab incident type. An incident review requires the issue type and incident-review label. |
| source_id | string or integer | Repository-relative path for Markdown, or GitLab object ID for an API record. |
| project_id | integer or null | Numeric GitLab project ID for product docs and API records. The handbook carries its repository URL and commit for provenance. |
| iid | integer or null | Project-local API item number. It is null on document rows. |
| title | string or null | GitLab title or a Markdown title from front matter or a heading. |
| body | string or null | Cleaned Markdown or issue description. An empty string means the source supplied content with no remaining text. Null represents an absent description. |
| canonical_url | string | Public item URL, or a documentation route built from explicit front matter or the repository path. Individual generated routes still need live link validation. |
| source_url | string | Pinned GitLab blob URL for documents, or original public GitLab item URL for API records. Query values and fragments are removed from normalized URLs. |
| source_version | string or null | Git commit SHA for documents and source updated_at timestamp in UTC for API items. |
| fetched_at_utc | string or null | UTC timestamp from the acquisition manifest or the request batch. It refers to acquisition, not publication. |
| raw_ref | object | file points to a project-relative raw file or raw JSONL batch. line is one-based. batch_sha256 applies to API batches. Document records have a whole-file locator, and the file SHA-256 is in the Phase 3 input manifest. |
| headings | array of objects | Each entry contains level, title, parent-inclusive path, and one-based body_line in the cleaned body. Hash-style Markdown headings are parsed outside fenced code. |
| links | array of strings | Distinct absolute HTTP(S) URLs and relative Markdown link targets observed in the cleaned body. Relative links are retained as text evidence. |
| language | string or null | Explicit source language code where available, estimated en, or null for undetermined or insufficient text. |
| language_method | string | declared, estimated_from_script_and_common_words, undetermined, or insufficient_text. |
| content_sha256 | string or null | SHA-256 of the cleaned UTF-8 body. Identical body hashes can occur on distinct source identities. |
| redactions | object | Map of cleaning event category to match count. Pattern matches can include examples or placeholders. |
| metadata | object | Type-specific fields described below. |

### Document metadata

| Field | Type | Meaning |
| --- | --- | --- |
| file_path | string | Repository-relative Markdown path at source_version. |
| handbook_area | string or null | First directory beneath content/handbook for a folder-based page. This is a navigation grouping. |
| front_matter_status | string | parsed, absent, or invalid for the opening YAML block. |
| front_matter | object | Retained keys can include title, description, date, lastmod, publishDate, lang, language, slug, and url. Missing optional keys are omitted. |
| published_at_utc | string or null | Time-zoned source publishDate or date normalized to UTC. A date-only value remains in front_matter. |
| updated_at_utc | string or null | Time-zoned source lastmod normalized to UTC. |

### API item metadata

| Field | Type | Meaning |
| --- | --- | --- |
| issue_type, state, severity | string or null | Values returned by GitLab. Absent severity remains null and is not derived from labels. |
| labels | array of strings or null | Public source labels, with sensitive strings redacted. An empty array means the source supplied no labels. |
| created_at_utc, updated_at_utc, closed_at_utc, merged_at_utc | string or null | UTC source timestamps. Absent, unparseable, or timezone-free timestamps are null. |
| merge_status, detailed_merge_status | string or null | Raw GitLab merge state fields when supplied. |
| draft | boolean or null | Raw GitLab draft flag when supplied. |
| notes_reported_by_gitlab | integer or null | Parent item's user_notes_count. It describes GitLab's reported quantity. |
| notes_collected | integer | Count of note bodies present in this snapshot. It is zero because the public notes probes were denied. |

## Public contributor evidence

contributors.jsonl contains contributor_key, integer gitlab_user_id, public_username, and public_profile_url. The profile URL is formed from the public GitLab username. No personal contact fields are exported.

item_contributors.jsonl contains item_key, contributor_key, role, source_field, and evidence, which uses the same locator shape as raw_ref. A role is author, assignee, reviewer, closer, or merger when GitLab supplies the corresponding field. Singular and plural representations of the same role are deduplicated. Public role evidence describes a record at collection time. It does not establish current employment, availability, or expertise.

## Relationship evidence and quarantine ledger

| Field | Type | Meaning |
| --- | --- | --- |
| from_key | string | Source item containing the link. |
| to_key | string or null | Target key if the target is uniquely identified and present. |
| target_source_key | string | Project-scoped target identity retained even when its item is absent. |
| type | string | explicit_product_reference or explicit_document_link. |
| verification | string | explicit_link means the original production description contains that URL. exact_url_match means a literal link in a document matched one normalized source URL. |
| target_present | boolean | Whether the normalized snapshot contains the target. |
| evidence_url | string | The referenced URL with sensitive query values removed. |
| evidence | object | Raw locator of the source item. |
| description_line | integer or null | One-based raw description line for a production-to-product link. Null on document URL matches. |

The review ledger contains source_group, source_id, evidence, and disposition. A redacted credential-pattern event has an item_key and pattern_counts. An excluded event records a validation reason and evidence. The ledger stores counts and pointers, so a reviewer can inspect the original through the restricted raw directory without propagating matched values. The per-item redactions also count email addresses, explicit telephone links, and ordinary URL query and fragment removal.

## Reproduce and check

Run these commands from the project root:

    & '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' run
    & '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
    & '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v

Use the [human-readable profile](../reports/data_profile.md) or [JSON profile](../reports/data_profile.json) for measured counts. The chunk and vector sizes in the profile are planning estimates. Model and embedding dimensions require a later decision.

GitLab label spellings are case-sensitive in the profile. In PowerShell, use ConvertFrom-Json with -AsHashtable to keep labels such as Service::API and Service::Api distinct.

## Phase 5 PostgreSQL mapping

All application tables are in the `enterprise` schema of `enterprise_knowledge`. Each `knowledge_items.id` is a database join key. `source_key` is the stable identity from the normalized data.

| Normalized input | Database destination | Meaning |
| --- | --- | --- |
| `items.jsonl` | `knowledge_items` | Common fields for all item types. `raw_metadata` holds `raw_ref`, GitLab IDs, per-kind metadata, headings, links, and redaction counts. This JSON comes from the normalized export. `search_document` indexes title and body for keyword search. |
| Document and API item fields | `documents`, `issues`, `incidents`, `merge_requests` | Typed rows use the same item ID. API issues and merge requests have project-scoped IIDs. Incident reviews are issue rows with `kind = 'incident_review'` on the linked item. The `incidents` table uses the GitLab `issue_type` field as classification evidence. |
| Contributor exports | `contributors`, `item_contributors` | Public GitLab IDs and explicit role evidence. Typed issue and merge request `author_id` fields use the corresponding `author` role. |
| API labels | `labels`, `item_labels` | Case-sensitive label names scoped to their project. The association table links the label to each item. |
| `relationships.jsonl` | `entity_relationships` | Stable target identity, original evidence URL and locator, and nullable `to_item_id` when the target is outside the loaded snapshot. |
| Phase 3 manifest | `sources`, `ingestion_runs` | Snapshot identifier and manifest checksum, per-source row counts, and the notes coverage status. |

The load preserves null values for unavailable metadata and leaves `notes`, `teams`, and `document_chunks` empty. The quarantine event details stay in the local Phase 3 ledger. See the [Phase 5 results](../reports/phase_5_database_load.md).

## Phase 6 validation fields

The [final inventory](../reports/final_data_inventory.json) records each table's row count and order-independent SHA-256 fingerprint of complete SQL rows. It also records verified sample links, raw locators, original Markdown hashes where applicable, and the normalized body hash for each sample. The operating procedures and exact recovery evidence are in the [Phase 6 acceptance report](../reports/database_validation.md).

Note counters in `knowledge_items.raw_metadata` are the original GitLab API counts for the parent record. Joining `notes.parent_item_id` to `knowledge_items.id` counts collected note bodies per item. The Phase 6 checks recorded 9,670 in the API counters and zero collected bodies. For severity, group by `incidents.severity` and preserve GitLab's `UNKNOWN` values. An unavailable relationship target uses a null `to_item_id` and keeps its evidence and stable target key.

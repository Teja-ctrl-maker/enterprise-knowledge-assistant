"""Summarize normalized sources and report measured counts and planning estimates."""

import math
from collections import Counter, defaultdict
from pathlib import PurePosixPath

DOCS = {"handbook", "product_docs"}
GROUPS = ("handbook", "product_docs", "incidents", "incident_reviews", "issues", "merge_requests", "notes")
GROUP_FOR = {"incident": "incidents", "incident_review": "incident_reviews", "issue": "issues", "merge_request": "merge_requests"}


def spread(values):
    values = sorted(values)
    if not values:
        return dict.fromkeys(("min", "p50", "p90", "p95", "p99", "max"))
    return {"min": values[0], **{f"p{p}": values[math.ceil(len(values) * p / 100) - 1]
                               for p in (50, 90, 95, 99)}, "max": values[-1]}


def range_for(values):
    available = [value for value in values if value]
    return {"first": min(available) if available else None,
            "last": max(available) if available else None, "with_value": len(available)}


def field_rates(records, field, metadata=False):
    values = [item["metadata"].get(field) if metadata else item.get(field) for item in records]
    missing = sum(value is None for value in values)
    empty = sum(value in ("", []) for value in values)
    return {"null": missing, "empty": empty,
            "null_rate": round(missing / len(values), 6) if values else None,
            "empty_rate": round(empty / len(values), 6) if values else None}


def plan_chunks(tokens):
    return 0 if not tokens else 1 + math.ceil(max(0, tokens - 512) / (512 - 64))


def build_profile(phase2, items, stats, roles, relationships, quarantine, output_bytes):
    by_group, role_group, relation_group = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in items.values():
        by_group[GROUP_FOR.get(item["kind"], item["kind"])].append(item)
    for role in roles:
        role_group[GROUP_FOR.get(items[role["item_key"]]["kind"], items[role["item_key"]]["kind"])].append(role)
    for edge in relationships:
        item = items[edge["from_key"]]
        relation_group[GROUP_FOR.get(item["kind"], item["kind"])].append(edge)

    sources, all_redactions, all_body_hashes = {}, Counter(), Counter()
    for group in GROUPS:
        rows = by_group[group]
        metadata = [row["metadata"] for row in rows]
        lengths = [len(row["body"] or "") for row in rows]
        tokens = [math.ceil(length / 4) for length in lengths]
        fingerprints = Counter(row["content_sha256"] for row in rows if row["body"])
        all_body_hashes.update(fingerprints)
        redactions = Counter()
        for row in rows:
            redactions.update(row["redactions"])
        all_redactions.update(redactions)
        selected_fields = ("published_at_utc", "updated_at_utc") if group in DOCS else (
            "created_at_utc", "updated_at_utc", "closed_at_utc", "merged_at_utc",
        )
        notes_reported = [row["notes_reported_by_gitlab"] for row in metadata
                          if isinstance(row.get("notes_reported_by_gitlab"), int)]
        sources[group] = {
            **{field: stats[group][field] for field in (
                "input_records", "input_storage_bytes", "input_text_bytes", "rejected", "duplicate_ids",
            )},
            "normalized_records": len(rows),
            "source_extensions": dict(Counter(PurePosixPath(row["metadata"]["file_path"]).suffix.lower() for row in rows))
            if group in DOCS else ({".jsonl": len(rows)} if rows else {}),
            "duplicate_nonempty_content_bodies": sum(count - 1 for count in fingerprints.values()),
            "normalized_text_bytes": sum(len((row["body"] or "").encode("utf-8")) for row in rows),
            "text_characters": spread(lengths),
            "estimated_text_tokens": sum(tokens),
            "estimated_chunks": sum(plan_chunks(n) for n in tokens),
            "date_ranges_utc": {field: range_for(row.get(field) for row in metadata) for field in selected_fields},
            "null_or_empty": {
                **{field: field_rates(rows, field) for field in ("title", "body", "canonical_url", "language")},
                **{field: field_rates(rows, field, metadata=True) for field in selected_fields},
            },
            "languages": dict(Counter(row["language"] or "undetermined" for row in rows)),
            "language_methods": dict(Counter(row["language_method"] for row in rows)),
            "front_matter_status": dict(Counter(row["front_matter_status"] for row in metadata
                                               if "front_matter_status" in row)),
            "labels": dict(Counter(label for row in metadata for label in (row.get("labels") or []))),
            "states": dict(Counter(row["state"] for row in metadata if row.get("state") is not None)),
            "merge_status": dict(Counter(row["merge_status"] for row in metadata if row.get("merge_status") is not None)),
            "detailed_merge_status": dict(Counter(row["detailed_merge_status"] for row in metadata
                                                  if row.get("detailed_merge_status") is not None)),
            "unique_contributors": len({role["contributor_key"] for role in role_group[group]}),
            "contributor_roles": dict(Counter(role["role"] for role in role_group[group])),
            "note_coverage": {"items_reporting_note_count": len(notes_reported),
                              "items_with_nonzero_reported_count": sum(n > 0 for n in notes_reported),
                              "reported_count_total": sum(notes_reported), "notes_collected": 0},
            "explicit_relationships": dict(Counter(edge["type"] for edge in relation_group[group])),
            "explicit_relationship_targets_missing": sum(not edge["target_present"] for edge in relation_group[group]),
            "redactions": dict(redactions),
        }
    text_bytes = sum(row["normalized_text_bytes"] for row in sources.values())
    return {
        "parent_snapshot": phase2["snapshot_id"], "sources": sources,
        "total_normalized_records": len(items),
        "duplicate_nonempty_content_bodies_across_corpus": sum(count - 1 for count in all_body_hashes.values()),
        "explicit_relationships": dict(Counter(edge["type"] for edge in relationships)),
        "relationship_verification": dict(Counter(edge["verification"] for edge in relationships)),
        "missing_relationship_targets": sum(not edge["target_present"] for edge in relationships),
        "unique_contributors": len({role["contributor_key"] for role in roles}),
        "role_records": len(roles),
        "redactions": dict(all_redactions),
        "quarantine_dispositions": dict(Counter(entry["disposition"] for entry in quarantine)),
        "coverage_gaps": phase2["coverage_gaps"],
        "token_estimate": {
            "method": "ceil(normalized Unicode characters / 4) per item",
            "estimated_tokens": sum(row["estimated_text_tokens"] for row in sources.values()),
            "proposed_target_tokens": 512, "proposed_overlap_tokens": 64,
            "estimated_chunks": sum(row["estimated_chunks"] for row in sources.values()),
            "normalized_text_utf8_bytes": text_bytes,
            "item_jsonl_bytes": output_bytes["items.jsonl"],
            "item_jsonl_metadata_and_serialization_bytes": output_bytes["items.jsonl"] - text_bytes,
            "other_normalized_jsonl_bytes": sum(output_bytes[k] for k in
                                              ("contributors.jsonl", "item_contributors.jsonl", "relationships.jsonl")),
            "vector_bytes_formula": "estimated_chunks * future_dimensions * 4",
            "database_index_bytes": None,
        },
    }


def report_markdown(profile):
    names = {"handbook": "Handbook", "product_docs": "Product docs", "incidents": "Native incidents",
             "incident_reviews": "Incident reviews", "issues": "Product issues",
             "merge_requests": "Merge requests", "notes": "Notes"}
    rows = profile["sources"]
    tokens = profile["token_estimate"]
    lines = [
        "# Phase 3 — GitLab data profile", "",
        f"Phase 3 normalized **{profile['total_normalized_records']:,} records** from the pinned Phase 2 snapshot.",
        "The original records and their source metadata remain in the raw snapshot. The processed records keep source IDs, commit or update versions, and original file or batch-line locators.",
        "", "## Source counts and quality", "",
        "| Source | Input records | Normalized | Input storage bytes | Null / empty body | p50 / p95 characters | Duplicate IDs |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        source = rows[group]
        body = source["null_or_empty"]["body"]
        sizes = source["text_characters"]
        percentiles = f"{sizes['p50']:,} / {sizes['p95']:,}" if sizes["p50"] is not None else "—"
        lines.append(f"| {names[group]} | {source['input_records']:,} | {source['normalized_records']:,} | "
                     f"{source['input_storage_bytes']:,} | {body['null']:,} / {body['empty']:,} | "
                     f"{percentiles} | {source['duplicate_ids']:,} |")
    lines.extend(["", "The JSON companion contains the full per-source date ranges, extensions, null and empty rates, character percentiles, full label and state counts, merge statuses, and language estimates.",
                  "", "## Evidence and coverage", ""])
    for group in GROUPS:
        source = rows[group]
        if not source["normalized_records"]:
            continue
        dates = source["date_ranges_utc"].get("created_at_utc", source["date_ranges_utc"].get("published_at_utc"))
        langs = ", ".join(f"{key} {value:,}" for key, value in sorted(source["languages"].items()))
        state = ", ".join(f"{key} {value:,}" for key, value in sorted(source["states"].items()))
        top_labels = ", ".join(f"{label} ({count:,})" for label, count in Counter(source["labels"]).most_common(4))
        facts = [f"{names[group]} language labels: {langs}."]
        if dates["first"]:
            facts.append(f"Dated records span {dates['first']} to {dates['last']} ({dates['with_value']:,} supplied time-zoned timestamps).")
        if state:
            facts.append(f"States: {state}.")
        if top_labels:
            facts.append(f"Most frequent labels: {top_labels}.")
        if source["unique_contributors"]:
            facts.append(f"Public contributor IDs observed: {source['unique_contributors']:,}.")
        lines.append("- " + " ".join(facts))
    lines.extend([
        "", f"Across the API sources, **{profile['unique_contributors']:,}** public GitLab contributor IDs support "
        f"**{profile['role_records']:,}** item-role records. Roles reflect fields in the source payloads.",
        f"The normalized snapshot has **{sum(profile['explicit_relationships'].values()):,}** explicit relationships, "
        f"including **{profile['missing_relationship_targets']:,}** whose targets are absent from the snapshot.",
        "Absolute links are matched against unique normalized source URLs. Production-to-product references are separately checked against the original issue description. Unresolved links remain references with a null target.",
        "GitLab's parent records contain declared note counts. The notes API gaps leave the collected note count at zero.",
        f"There are **{profile['duplicate_nonempty_content_bodies_across_corpus']:,}** extra non-empty records with an identical cleaned body. Distinct source identities were preserved.",
        "", "## Redaction and limitations", "",
        "The normalization removes common credential patterns, personal email addresses, and URL query values from processed text. The review ledger contains source locators and event counts.",
        "Redaction is pattern-based. Its counts indicate pattern matches and can include placeholders. Language is estimated from declared tags or an English text heuristic, with uncertain records marked undetermined. Date-only or timezone-free values retain their source text where available and have a null UTC timestamp.",
        "", "## Chunk and storage estimate", "",
        f"Four Unicode characters per token estimates **{tokens['estimated_tokens']:,} tokens** across normalized bodies.",
        f"A starting experiment of **512 tokens** per chunk and **64 tokens** of overlap estimates **{tokens['estimated_chunks']:,} chunks**. Actual heading boundaries and the eventual tokenizer can change this count.",
        f"Float32 vectors alone would require **{tokens['estimated_chunks'] * 4:,} × D bytes**, where D is the future model dimension.",
        f"Normalized body text is **{tokens['normalized_text_utf8_bytes']:,} UTF-8 bytes**. "
        f"The item JSONL adds **{tokens['item_jsonl_metadata_and_serialization_bytes']:,} bytes** of metadata and serialization. "
        f"Contributor and relationship JSONL files add **{tokens['other_normalized_jsonl_bytes']:,} bytes**.",
        "PostgreSQL storage and index overhead remain unmeasured. The vector dimension and chunking policy are still proposals.",
        "", "Phase 4 requires separate approval of the data scope and database setup.", "",
    ])
    return "\n".join(lines)

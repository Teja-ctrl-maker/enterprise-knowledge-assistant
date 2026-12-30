"""Create the read-only Phase 3 normalized snapshot from the Phase 2 manifests."""

import argparse
import base64
import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit

from profile_gitlab import build_profile, report_markdown
from text_cleaning import clean_body, headings_and_links, language, markdown, scrub

ROOT = Path(__file__).resolve().parents[2]
RAW_ROOT = ROOT / "data" / "raw"
PHASE2 = ROOT / "data/manifests/phase_2_gitlab.json"
PHASE1 = ROOT / "data/manifests/phase_1_handbook.json"
MANIFEST = ROOT / "data/manifests/phase_3_gitlab.json"
PROCESSED = ROOT / "data/processed/phase_3_gitlab"
QUARANTINE = ROOT / "data/quarantine/phase_3_gitlab"
PROFILE = ROOT / "reports/data_profile.json"
REPORT = ROOT / "reports/data_profile.md"
API_KINDS = {
    "incidents": "incident", "incident_reviews": "incident_review",
    "issues": "issue", "merge_requests": "merge_request",
}
SENSITIVE_EVENTS = {
    "private_key", "credential_token", "authorization_value", "credential_assignment",
    "signed_or_sensitive_url_query", "url_userinfo", "webhook",
}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def utc(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace(" UTC", "+00:00"))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if stamp.tzinfo else None


def key_for(project_id, kind, iid):
    entity = "merge_request" if kind == "merge_request" else "issue"
    return f"gitlab:{project_id}:{entity}:{iid}"


def page_url(kind, path, front):
    handbook = kind == "handbook"
    host = "handbook.gitlab.com" if handbook else "docs.gitlab.com"
    source_path = PurePosixPath(path.removeprefix("content/") if handbook else path.removeprefix("doc/"))
    stated = front.get("url")
    if stated:
        url = urlsplit(stated)
        if url.hostname == host and url.scheme == "https":
            return stated
        if stated.startswith("/") and not stated.startswith("//"):
            return f"https://{host}{stated.rstrip('/')}/"
    if source_path.stem in {"index", "_index"}:
        parts = list(source_path.parent.parts)
    else:
        slug = front.get("slug")
        stem = slug if slug and re.fullmatch(r"[\w-]+", slug) else source_path.stem
        parts = [*source_path.parent.parts, stem]
    return f"https://{host}/" + quote("/".join(parts), safe="/") + "/"


def base_item(kind, record_key, title, body, raw_ref, **provenance):
    heading_list, links = headings_and_links(body)
    return {
        "source_key": record_key, "kind": kind, "title": title, "body": body,
        "headings": heading_list, "links": links, "raw_ref": raw_ref,
        "content_sha256": sha256(body.encode("utf-8")) if body is not None else None,
        **provenance,
    }


def normalize_document(kind, path, original, context, tally):
    front, front_status, body = markdown(original, tally)
    canonical = page_url(kind, path, front)
    source = f"{context['repository_url']}/-/blob/{context['commit']}/{quote(path, safe='/')}"
    scope = PurePosixPath(path).parts[2] if len(PurePosixPath(path).parts) > 3 else None
    record = base_item(
        kind, f"gitlab:{kind}:{path}", front.get("title"), body, context["raw_ref"],
        source_id=path, canonical_url=canonical, source_url=source, source_version=context["commit"],
        fetched_at_utc=utc(context["collected_at"]), project_id=context.get("project_id"), iid=None,
    )
    if record["title"] is None and record["headings"]:
        record["title"] = record["headings"][0]["title"]
    declared = front.get("language") or front.get("lang")
    record["language"], record["language_method"] = language(body, declared)
    date = front.get("publishDate") or front.get("date")
    record["metadata"] = {
        "file_path": path, "handbook_area": scope if kind == "handbook" else None, "front_matter_status": front_status,
        "front_matter": front, "published_at_utc": utc(date), "updated_at_utc": utc(front.get("lastmod")),
    }
    return record


def normalize_api(group, raw, origin, tally):
    if raw.get("confidential") or (group != "merge_requests" and raw.get("confidential") is not False):
        raise ValueError("Record is not confirmed public")
    kind = API_KINDS[group]
    if kind == "incident" and raw.get("issue_type") != "incident":
        raise ValueError("Production record lacks the native incident type")
    if kind == "incident_review" and (raw.get("issue_type") != "issue" or "incident-review" not in raw.get("labels", [])):
        raise ValueError("Review type or incident-review label missing")
    source_url = scrub(raw.get("web_url"), tally)
    expected = "https://gitlab.com/gitlab-com/gl-infra/production/-/" if kind.startswith("incident") else "https://gitlab.com/gitlab-org/gitlab/-/"
    if not source_url or not source_url.startswith(expected):
        raise ValueError("Unexpected GitLab item URL")
    record = base_item(
        kind, key_for(raw["project_id"], kind, raw["iid"]), scrub(raw.get("title"), tally),
        clean_body(raw.get("description"), tally), origin["raw_ref"],
        source_id=raw["id"], canonical_url=source_url, source_url=source_url,
        source_version=utc(raw.get("updated_at")), fetched_at_utc=utc(origin["utc"]),
        project_id=raw["project_id"], iid=raw["iid"],
    )
    record["language"], record["language_method"] = language(record["body"])
    record["metadata"] = {
        "issue_type": scrub(raw.get("issue_type"), tally), "state": scrub(raw.get("state"), tally),
        "severity": scrub(raw.get("severity"), tally),
        "labels": [scrub(label, tally) for label in raw["labels"]] if isinstance(raw.get("labels"), list) else None,
        "created_at_utc": utc(raw.get("created_at")), "updated_at_utc": utc(raw.get("updated_at")),
        "closed_at_utc": utc(raw.get("closed_at")), "merged_at_utc": utc(raw.get("merged_at")),
        "merge_status": scrub(raw.get("merge_status"), tally),
        "detailed_merge_status": scrub(raw.get("detailed_merge_status"), tally),
        "draft": raw.get("draft"), "notes_reported_by_gitlab": raw.get("user_notes_count"),
        "notes_collected": 0,
    }
    return record


def linked_contributors(record, raw):
    roles = {
        "author": ("author",), "assignee": ("assignees", "assignee"), "reviewer": ("reviewers",),
        "closer": ("closed_by",), "merger": ("merge_user", "merged_by"),
    }
    seen = set()
    for role, fields in roles.items():
        for field in fields:
            values = raw.get(field)
            for user in values if isinstance(values, list) else [values]:
                if not isinstance(user, dict):
                    continue
                user_id, username = user.get("id"), user.get("username")
                if not isinstance(user_id, int) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", username or ""):
                    continue
                if scrub(username, Counter()) != username or (role, user_id) in seen:
                    continue
                seen.add((role, user_id))
                key = f"gitlab-user:{user_id}"
                yield (
                    {"contributor_key": key, "gitlab_user_id": user_id, "public_username": username,
                     "public_profile_url": "https://gitlab.com/" + quote(username)},
                    {"item_key": record["source_key"], "contributor_key": key, "role": role,
                     "source_field": field, "evidence": record["raw_ref"]},
                )


def checked_inputs(phase2):
    files = {}
    for entry in phase2["requests"].values():
        if entry.get("state") != "saved":
            continue
        path = (ROOT / entry["file"]).resolve()
        if not (path.is_relative_to(RAW_ROOT) or path.is_relative_to(ROOT / "data/manifests/phase_2_catalog")):
            raise ValueError("Invalid Phase 2 input location")
        if sha256(path.read_bytes()) != entry["file_sha256"]:
            raise ValueError(f"Input checksum mismatch for {entry['file']}")
        files[entry["file"]] = entry["file_sha256"]
    handbook = RAW_ROOT / "handbook"
    git = ["git", "--no-optional-locks", "-C", str(handbook)]
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=no"], text=True)
    if head != phase2["handbook"]["commit"] or dirty:
        raise ValueError("The handbook checkout differs from its pinned version")
    names = subprocess.check_output([*git, "ls-files", "-z", "--", "content/handbook"]).decode("utf-8").split("\0")
    selected = sorted(path for path in names if path.lower().endswith((".md", ".markdown")))
    selected = selected[:phase2["handbook"]["selected_markdown"]]
    size = 0
    for name in selected:
        path = handbook / name
        contents = path.read_bytes()
        size += len(contents)
        files[relative(path)] = sha256(contents)
    if size != phase2["handbook"]["selected_bytes"]:
        raise ValueError("Handbook byte count differs from Phase 2")
    return files, selected


def input_rows(phase2, handbook_paths):
    phase1 = json.loads(PHASE1.read_bytes())
    for path in handbook_paths:
        file_path = RAW_ROOT / "handbook" / path
        raw = file_path.read_bytes()
        yield "handbook", path, raw, {
            "commit": phase2["handbook"]["commit"], "repository_url": phase2["handbook"]["source_url"],
            "collected_at": phase1["snapshot_recorded_at_utc"], "raw_ref": {"file": relative(file_path), "line": 1},
        }, len(raw)
    for entry in phase2["requests"].values():
        group = entry["source"].removesuffix("_linked")
        if not entry.get("file") or group not in {*API_KINDS, "product_docs"}:
            continue
        with (ROOT / entry["file"]).open(encoding="utf-8") as handle:
            header = next(handle)
            for line_number, line in enumerate(handle, 2):
                raw = json.loads(line)
                reference = {"file": entry["file"], "line": line_number, "batch_sha256": entry["file_sha256"]}
                yield group, raw.get("file_path") or raw["id"], raw, {"utc": entry["utc"], "raw_ref": reference}, (
                    len(line.encode("utf-8")) + (len(header.encode("utf-8")) if line_number == 2 else 0)
                )


def normalize(phase2, handbook_paths):
    items, contributors, roles, quarantine, original_incidents = {}, {}, [], [], {}
    input_stats = {kind: Counter() for kind in ("handbook", "product_docs", *API_KINDS, "notes")}
    for group, source_id, raw, context, storage_bytes in input_rows(phase2, handbook_paths):
        stats = input_stats[group]
        stats["input_records"] += 1
        stats["input_storage_bytes"] += storage_bytes
        redactions = Counter()
        try:
            if group == "product_docs":
                decoded = base64.b64decode(raw["content"], validate=True)
                if sha256(decoded) != raw["content_sha256"]:
                    raise ValueError("Product Markdown failed its source checksum")
                doc_context = {"commit": raw["commit_id"], "repository_url": "https://gitlab.com/gitlab-org/gitlab",
                               "project_id": 278964, "collected_at": context["utc"], "raw_ref": context["raw_ref"]}
                item = normalize_document("product_docs", source_id, decoded.decode("utf-8-sig"), doc_context, redactions)
                input_text = decoded.decode("utf-8-sig")
            elif group == "handbook":
                input_text = raw.decode("utf-8-sig")
                item = normalize_document(group, source_id, input_text, context, redactions)
            else:
                item = normalize_api(group, raw, context, redactions)
                input_text = raw.get("description")
            if input_text is not None:
                stats["input_text_bytes"] += len(input_text.encode("utf-8"))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            stats["rejected"] += 1
            quarantine.append({"source_group": group, "source_id": source_id, "evidence": context["raw_ref"],
                               "disposition": "excluded", "reason": type(error).__name__})
            continue
        key = item["source_key"]
        if key in items:
            stats["duplicate_ids"] += 1
            continue
        item["redactions"] = dict(redactions)
        items[key] = item
        sensitive = {name: count for name, count in redactions.items() if name in SENSITIVE_EVENTS}
        if sensitive:
            quarantine.append({"source_group": group, "source_id": source_id, "evidence": context["raw_ref"],
                               "item_key": key, "disposition": "redacted", "pattern_counts": sensitive})
        if group in API_KINDS:
            if group.startswith("incident"):
                original_incidents[item["iid"]] = input_text or ""
            for contributor, evidence in linked_contributors(item, raw):
                contributors.setdefault(contributor["contributor_key"], contributor)
                roles.append(evidence)
    return items, contributors, roles, quarantine, original_incidents, input_stats


def explicit_relationships(items, original_incidents, references):
    rows = []
    known_urls = {}
    for key, item in items.items():
        for url in {item["source_url"], item["canonical_url"]}:
            if url:
                known_urls.setdefault(url.rstrip("/"), set()).add(key)
    for record in references:
        origin = key_for(7444821, "issue", record["production_iid"])
        kind = "merge_request" if record["product_type"] == "merge_requests" else "issue"
        target = key_for(278964, kind, record["product_iid"])
        url = record["public_url"]
        if origin not in items:
            continue
        line = next((i for i, text in enumerate(original_incidents[record["production_iid"]].splitlines(), 1)
                     if url in text), None)
        if line is None:
            raise ValueError("A Phase 2 relationship is missing its original source evidence")
        rows.append({"from_key": origin, "to_key": target if target in items else None, "target_source_key": target,
                     "type": "explicit_product_reference", "verification": "explicit_link",
                     "target_present": target in items, "evidence_url": url, "evidence": items[origin]["raw_ref"],
                     "description_line": line})
    for key, item in items.items():
        if item["kind"] not in {"handbook", "product_docs"}:
            continue
        for url in item["links"]:
            matches = known_urls.get(url.rstrip("/"), set())
            if len(matches) != 1 or key in matches:
                continue
            target = next(iter(matches))
            rows.append({"from_key": key, "to_key": target, "target_source_key": target,
                         "type": "explicit_document_link", "verification": "exact_url_match",
                         "target_present": True, "evidence_url": url, "evidence": item["raw_ref"],
                         "description_line": None})
    return rows


def jsonl(rows):
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")


def json_document(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def verify():
    manifest = json.loads(MANIFEST.read_bytes())
    for path, expected in {**manifest["inputs"], **manifest["outputs"]}.items():
        if sha256((ROOT / path).read_bytes()) != expected:
            raise ValueError(f"Checksum mismatch for {path}")
    print(json.dumps({"counts": manifest["counts"], "raw_files_verified": len(manifest["inputs"]),
                      "outputs_verified": len(manifest["outputs"])}))


def run():
    processor_hash = sha256(b"".join(
        Path(__file__).with_name(name).read_bytes()
        for name in ("normalize_gitlab.py", "profile_gitlab.py", "text_cleaning.py")
    ))
    previous = {}
    if MANIFEST.exists():
        previous = json.loads(MANIFEST.read_bytes())
        if previous.get("processor_sha256") == processor_hash:
            verify()
            return
    phase2 = json.loads(PHASE2.read_bytes())
    if not phase2.get("collection_finished_at_utc"):
        raise ValueError("Phase 2 must have a finished collection")
    inputs, handbook_paths = checked_inputs(phase2)
    inputs[relative(PHASE2)] = sha256(PHASE2.read_bytes())
    inputs[relative(PHASE1)] = sha256(PHASE1.read_bytes())
    items, contributors, roles, quarantine, incidents, stats = normalize(phase2, handbook_paths)
    relationships = explicit_relationships(items, incidents, phase2["explicit_references"])
    expected = {**phase2["counts"], "handbook": phase2["handbook"]["selected_markdown"]}
    if any(stats[kind]["input_records"] != count for kind, count in expected.items()):
        raise ValueError("Phase 3 input counts do not match the Phase 2 selection")
    accounted_for = len(items) + sum(record["rejected"] + record["duplicate_ids"] for record in stats.values())
    if accounted_for != sum(expected.values()):
        raise ValueError("A source record is missing from the normalization accounting")
    if any(role["item_key"] not in items or role["contributor_key"] not in contributors for role in roles):
        raise ValueError("A contributor role lacks its item or contributor")
    counts = {"items": len(items), "contributors": len(contributors), "item_contributors": len(roles),
              "relationships": len(relationships), "quarantine_events": len(quarantine)}
    output = {
        PROCESSED / "items.jsonl": jsonl(items.values()),
        PROCESSED / "contributors.jsonl": jsonl(contributors.values()),
        PROCESSED / "item_contributors.jsonl": jsonl(roles),
        PROCESSED / "relationships.jsonl": jsonl(relationships),
        QUARANTINE / "review_ledger.jsonl": jsonl(quarantine),
    }
    profile = build_profile(phase2, items, stats, roles, relationships, quarantine,
                            {path.name: len(contents) for path, contents in output.items()})
    output[PROFILE] = json_document(profile)
    output[REPORT] = report_markdown(profile).encode("utf-8")
    if previous and previous["inputs"] != inputs:
        raise ValueError("Existing Phase 3 outputs belong to a different raw snapshot")
    manifest = {"phase": 3, "parent_snapshot": phase2["snapshot_id"], "inputs": inputs, "counts": counts,
                "processor_sha256": processor_hash,
                "outputs": {relative(path): sha256(contents) for path, contents in output.items()}}
    for path, expected_hash in inputs.items():
        if sha256((ROOT / path).read_bytes()) != expected_hash:
            raise ValueError(f"Input changed during normalization: {path}")
    processed_dir = ROOT / "data/processed"
    processed_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=processed_dir, prefix=".phase3-") as scratch:
        staging = Path(scratch)
        verified_previous = dict(previous.get("outputs", {}))
        if previous:
            verified_previous[relative(MANIFEST)] = sha256(MANIFEST.read_bytes())
        new_files = {**output, MANIFEST: json_document(manifest)}
        replacements = []
        for index, (path, contents) in enumerate(new_files.items()):
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                old_hash = sha256(path.read_bytes())
                if old_hash == sha256(contents):
                    continue
                if old_hash != verified_previous.get(relative(path)):
                    raise ValueError(f"Existing output differs from this snapshot: {relative(path)}")
            temp = staging / str(index)
            temp.write_bytes(contents)
            replacements.append((temp, path))
        for temp, path in replacements:
            temp.replace(path)
    verify()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    args = parser.parse_args()
    {"run": run, "verify": verify}[args.command]()

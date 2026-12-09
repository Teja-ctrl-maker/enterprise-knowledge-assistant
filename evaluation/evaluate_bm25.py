"""Verify reference evidence and compare retrieval on the GitLab snapshot."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

EVALUATION = Path(__file__).resolve().parent
QUESTIONS = EVALUATION / "gitlab_questions.json"
RAW = EVALUATION.parent / "data" / "raw"
DATABASE = EVALUATION.parent / "data" / "processed" / "gitlab_incidents.sqlite3"
TOP_K = 5
CASE_COUNTS = {"single": 6, "cross": 6, "missing": 3, "ambiguous": 2, "visibility": 3}
REVIEW_FILTER_PROBES = {"Q07": "15999", "Q15": "21208"}
STOP_WORDS = set("""
    a an and are as at be been by could did do does during for from had has have how
    in into is it of on or should that the their this to until was were what when
    where which who why will with would
""".split())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def has_anchors(text, anchors):
    normalized = " ".join(text.casefold().split())
    return all(" ".join(anchor.casefold().split()) in normalized for anchor in anchors)


def verify_gold():
    cases = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    if [case["id"] for case in cases] != [f"Q{number:02d}" for number in range(1, 21)]:
        raise ValueError("Expected question IDs Q01 through Q20 in order")
    if Counter(case["type"] for case in cases) != CASE_COUNTS:
        raise ValueError("Unexpected distribution of question types")

    manifest = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
    sources = {item["id"]: item for item in manifest["sources"]}
    originals = {}
    for source_id, item in sources.items():
        path = RAW / f"{source_id}.md"
        if digest(path) != item["sha256"]:
            raise ValueError(f"Original snapshot hash does not match for {source_id}")
        originals[source_id] = path.read_text(encoding="utf-8").splitlines()

    citation_count = 0
    for case in cases:
        if not case["question"].strip() or not case["expected_answer"].strip() or not case["evidence"]:
            raise ValueError(f"Incomplete reference case {case['id']}")
        for alternatives in case["evidence"]:
            if not alternatives:
                raise ValueError(f"Empty evidence group in {case['id']}")
            for citation in alternatives:
                original = originals[citation["source"]]
                first, last = citation["lines"]
                if not 1 <= first <= last <= len(original) or not citation["anchors"]:
                    raise ValueError(f"Invalid citation in {case['id']}: {citation}")
                if not has_anchors("\n".join(original[first - 1:last]), citation["anchors"]):
                    raise ValueError(f"Evidence text mismatch in {case['id']}: {citation}")
                if case["type"] == "visibility" and citation["source"] != case["withhold"]:
                    raise ValueError(f"Visibility evidence must belong to the withheld source in {case['id']}")
                citation_count += 1
    return cases, sources, citation_count


def query_for(question):
    words = re.findall(r"[^\W_]+", question.casefold())
    terms = dict.fromkeys(word for word in words if word not in STOP_WORDS)
    if not terms:
        raise ValueError("The question has no searchable terms")
    return " OR ".join(f'"{term}"' for term in terms)


def ranked_passages(reader, match, withheld=None):
    return reader.execute("""
        SELECT p.source_id, p.start_line, p.end_line, p.section, p.body, bm25(passages) AS score
        FROM passages AS p
        WHERE passages MATCH ? AND (? IS NULL OR p.source_id <> ?)
        ORDER BY score, p.rowid
    """, (match, withheld, withheld)).fetchall()


def prioritize_review_section(question, ranked, source_info):
    incident_ids = {
        source_info[source_id]["incident"]
        for source_id in re.findall(r"#(\d+)\b", question)
        if source_id in source_info and source_info[source_id]["incident"] is not None
    }
    if len(incident_ids) != 1:
        return ranked

    if re.search(r"\b(?:what (?:caused|triggered)|root causes?)\b", question, re.I):
        target_heading = r"\broot causes?\b"
    elif re.search(r"\b(?:how many|number of|count of)\b", question, re.I):
        target_heading = r"^key information$"
    else:
        return ranked

    incident_id = next(iter(incident_ids))
    for index, passage in enumerate(ranked):
        source = source_info[passage["source_id"]]
        if (source["incident"] == incident_id and source["kind"] == "review"
                and re.search(target_heading, passage["section"], re.I)):
            if index < TOP_K:
                return ranked

            # Keep passages from the named incident ahead of unrelated results.
            replacement = next(
                (slot for slot in reversed(range(TOP_K))
                 if source_info[ranked[slot]["source_id"]]["incident"] != incident_id),
                TOP_K - 1,
            )
            reordered = ranked.copy()
            promoted = reordered.pop(index)
            displaced = reordered.pop(replacement)
            reordered.insert(TOP_K - 1, promoted)
            reordered.insert(TOP_K, displaced)
            return reordered
    return ranked


def retrieve(reader, question, match, source_info, review_section, withheld=None):
    ranked = ranked_passages(reader, match, withheld)
    if review_section:
        return prioritize_review_section(question, ranked, source_info)
    return ranked


def best_rank(alternatives, ranked):
    for rank, passage in enumerate(ranked, 1):
        for citation in alternatives:
            first, last = citation["lines"]
            if (passage["source_id"] == citation["source"]
                    and passage["start_line"] <= first <= last <= passage["end_line"]
                    and has_anchors(passage["body"], citation["anchors"])):
                return rank
    return None


def top_passages(results):
    return [
        {key: row[key] for key in ("source_id", "start_line", "end_line", "section", "score")}
        for row in results[:TOP_K]
    ]


def evaluate(cases, sources, review_section=False):
    database_hash = digest(DATABASE)
    results = []
    with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.row_factory = sqlite3.Row
        source_info = {
            row["id"]: row for row in reader.execute("SELECT id, kind, incident, sha256 FROM sources")
        }
        if (
            {key: (item["kind"], item["incident"], item["sha256"]) for key, item in source_info.items()}
            != {key: (item["kind"], item["incident"], item["sha256"]) for key, item in sources.items()}
        ):
            raise ValueError("Database and original GitLab snapshot do not match")
        indexed = reader.execute("SELECT source_id, start_line, end_line, body FROM passages").fetchall()
        for case in cases:
            question = case["question"]
            match = query_for(question)
            ranked = retrieve(reader, question, match, source_info, review_section)
            ranks = [best_rank(group, ranked) for group in case["evidence"]]
            result = {
                "id": case["id"],
                "type": case["type"],
                "match_query": match,
                "evidence_ranks": ranks,
                "evidence_indexed": [best_rank(group, indexed) is not None for group in case["evidence"]],
                "all_evidence_at_5": all(rank is not None and rank <= TOP_K for rank in ranks),
                "evidence_groups_at_5": sum(rank is not None and rank <= TOP_K for rank in ranks),
                "top_5": top_passages(ranked),
            }
            withheld = case.get("withhold", REVIEW_FILTER_PROBES.get(case["id"]))
            if withheld is not None:
                restricted = retrieve(reader, question, match, source_info, review_section, withheld)
                result["withheld_source"] = withheld
                result["withheld_source_absent"] = all(row["source_id"] != withheld for row in restricted)
                result["restricted_top_5"] = top_passages(restricted)
            results.append(result)
    if digest(DATABASE) != database_hash:
        raise RuntimeError("Database bytes changed during the read-only evaluation")
    return {
        "sqlite_version": sqlite3.sqlite_version,
        "top_k": TOP_K,
        "questions_sha256": digest(QUESTIONS),
        "database_sha256": database_hash,
        "cases": results,
    }


def compare(cases, sources):
    baseline = evaluate(cases, sources)
    review_section = evaluate(cases, sources, review_section=True)
    for digest_key in ("questions_sha256", "database_sha256"):
        if baseline[digest_key] != review_section[digest_key]:
            raise RuntimeError(f"The evaluation inputs changed between runs: {digest_key}")
    regressions = [
        before["id"]
        for before, after in zip(baseline["cases"], review_section["cases"], strict=True)
        if any(old is not None and old <= TOP_K and (new is None or new > TOP_K)
               for old, new in zip(before["evidence_ranks"], after["evidence_ranks"], strict=True))
    ]
    filter_failures = {
        label: [case["id"] for case in run["cases"] if not case.get("withheld_source_absent", True)]
        for label, run in (("baseline", baseline), ("review_section", review_section))
    }
    return {
        "coverage_regressions": regressions,
        "source_filter_failures": filter_failures,
        "baseline": baseline,
        "review_section": review_section,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify-gold", "run", "compare"))
    args = parser.parse_args()
    cases, sources, count = verify_gold()
    if args.command == "verify-gold":
        print(f"Verified {len(cases)} questions and {count} citation alternatives against {len(sources)} original files.")
        print(f"Question set SHA-256: {digest(QUESTIONS)}")
    elif args.command == "run":
        print(json.dumps(evaluate(cases, sources), indent=2, ensure_ascii=True))
    else:
        print(json.dumps(compare(cases, sources), indent=2, ensure_ascii=True))

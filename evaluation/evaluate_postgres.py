"""Verify original GitLab citations and evaluate the frozen PostgreSQL questions."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from math import log2
from statistics import median
from time import monotonic

from evaluation.evaluate_bm25 import has_anchors
from src.database.load_gitlab import MANIFEST, ROOT
from src.retrieval.search_gitlab import original_text, query_database, search


QUESTIONS = ROOT / "evaluation/postgres_questions.json"
REPORT = ROOT / "evaluation/reports/postgres_retrieval.md"


def verify_gold(cases):
    assert [case["id"] for case in cases] == [f"P{i:02d}" for i in range(1, 21)]
    manifest = json.loads(MANIFEST.read_bytes())
    keys = {ev["source"] for case in cases for ev in case["evidence"]}
    rows = {}
    with (ROOT / "data/processed/phase_3_gitlab/items.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["source_key"] in keys:
                rows[row["source_key"]] = {**row, "locator": row["raw_ref"], "version": row["source_version"]}
    originals = {key: original_text(row, manifest).splitlines() for key, row in rows.items()}
    for case in cases:
        for ev in case["evidence"]:
            first, last = ev["lines"]
            lines = originals[ev["source"]]
            if not 1 <= first <= last <= len(lines) or not has_anchors("\n".join(lines[first - 1:last]), ev["anchors"]):
                raise ValueError(f"Invalid original evidence in {case['id']}")
    return rows


def keys_of(result):
    return [row["source_key"] for row in result["results"]]


def excerpts_match(by_key, evidence):
    for ev in evidence:
        if ev["source"] not in by_key:
            return False
        first, last = ev["lines"]
        chunks = by_key[ev["source"]]["excerpts"]
        matched = [chunk["text"] for chunk in chunks if chunk["original_lines"]
                   and chunk["original_lines"][0] <= last and chunk["original_lines"][1] >= first]
        if not has_anchors("\n".join(matched), ev["anchors"]):
            return False
    return True


def measure(case):
    start = monotonic()
    result = search(case["question"], kinds=case.get("kinds"), excluded=case.get("exclude", ()))
    latency = 1000 * (monotonic() - start)
    whole = query_database(case["question"], mode="baseline")[0]
    assisted = query_database(case["baseline_query"], mode="baseline")[0]
    return result, keys_of(whole), keys_of(assisted), latency


def rank_metrics(records):
    rankings = [[i for i, key in enumerate(row["keys"], 1) if key in row["expected"]] for row in records]
    return (
        sum(len(ranks) / len(row["expected"]) for row, ranks in zip(records, rankings)) / len(records),
        sum(len(ranks) / 5 for ranks in rankings) / len(records),
        sum(1 / ranks[0] for ranks in rankings if ranks) / len(records),
        sum(sum(1 / log2(rank + 1) for rank in ranks) /
            sum(1 / log2(i + 2) for i in range(len(row["expected"])))
            for row, ranks in zip(records, rankings)) / len(records),
    )


def evaluate(cases, gold, workers):
    citations = fallback = 0
    records = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for case, (result, whole, assisted, latency) in zip(cases, pool.map(measure, cases)):
            keys = keys_of(result)
            by_key = {row["source_key"]: row for row in result["results"]}
            expected = {ev["source"] for ev in case["evidence"]}
            for key in expected.intersection(keys):
                source, row = by_key[key], gold[key]
                if (source["url"], source["version"], source["locator"]) != (
                    row["canonical_url"], row["source_version"], row["raw_ref"]
                ):
                    raise ValueError(f"Changed canonical citation in {case['id']}")
            for row in result["results"]:
                citations += len(row["excerpts"])
                fallback += sum(excerpt["original_lines"] is None for excerpt in row["excerpts"])
                if not row["url"].startswith("https://"):
                    raise ValueError(f"Unexpected citation URL in {case['id']}")
            if any(edge["from"] not in keys or edge["to"] not in keys for edge in result["relationships"]):
                raise ValueError(f"Unscoped relationship in {case['id']}")
            row = {"id": case["id"], "type": case["type"], "whole": expected.issubset(whole),
                   "assisted": expected.issubset(assisted), "keys": keys, "expected": expected,
                   "excerpts": excerpts_match(by_key, case["evidence"]), "latency": latency}
            has_required_source = not case.get("require_source") or case["require_source"] in keys
            if case["type"] in {"missing", "ambiguous"}:
                row["control_pass"] = result["status"] == case["expected_status"] and row["excerpts"] and has_required_source
            if case["type"] == "visibility":
                serialized = json.dumps(result)
                row["control_pass"] = (expected.issubset(assisted)
                                       and all(key not in serialized for key in case["exclude"])
                                       and case["withheld_url"] not in serialized and has_required_source
                                       and (not case.get("kinds") or all(r["kind"] in case["kinds"]
                                                                       for r in result["results"])))
            records.append(row)
    return records, citations, fallback


def report(records, citations, fallback, workers):
    answers = [row for row in records if row["type"] in {"single", "cross"}]
    controls = [row for row in records if row["type"] in {"missing", "ambiguous"}]
    filters = [row for row in records if row["type"] == "visibility"]
    complete_documents = sum(row["expected"].issubset(row["keys"]) for row in answers)
    excerpts = sum(row["excerpts"] for row in answers)
    cross = sum(row["excerpts"] for row in answers if row["type"] == "cross")
    regressions = [row["id"] for row in answers if row["assisted"] and not row["excerpts"]]
    recall, precision, mrr, ndcg = rank_metrics(answers)
    latencies = [row["latency"] for row in records]
    controls_passed = sum(row["control_pass"] for row in controls)
    filters_passed = sum(row["control_pass"] for row in filters)
    passed = excerpts >= 10 and cross >= 3 and not regressions and controls_passed == 5 and filters_passed == 3
    lines = [
        "# PostgreSQL retrieval evaluation", "",
        f"**Approved acceptance bar: {'PASS' if passed else 'FAIL'}.**",
        "The lexical path ran in read-only transactions through app_user on the pinned public GitLab snapshot.",
        f"Question fixture SHA-256 `{sha256(QUESTIONS.read_bytes()).hexdigest()}`.", "",
        "| Top-five check | Whole question | Assisted keywords | Implemented retrieval |",
        "| --- | ---: | ---: | ---: |",
        f"| Complete answerable documents | {sum(r['whole'] for r in answers)}/12 | "
        f"{sum(r['assisted'] for r in answers)}/12 | {complete_documents}/12 |",
        f"| Complete supported excerpts | Unmeasured | Unmeasured | {excerpts}/12 |", "",
        f"- Cross-source cited excerpts, {cross}/4. Earlier assisted hits that regressed, {', '.join(regressions) or 'none'}.",
        f"- Missing and ambiguous controls, {controls_passed}/5. Simulated source exclusions, {filters_passed}/3.",
        f"- Returned excerpts verified against pinned source bodies, {citations}. Source-level citations without a unique raw span, {fallback}.",
        f"- Document Recall@5 {recall:.3f}, Precision@5 {precision:.3f}, MRR {mrr:.3f}, nDCG@5 {ndcg:.3f}.",
        f"- Retrieval median {median(latencies):.0f} ms, max {max(latencies):.0f} ms "
        f"with {workers} concurrent evaluator workers.", "",
        "| Case | Gold document ranks | Evidence or control |", "| --- | --- | --- |",
    ]
    for row in records:
        ranks = [str(row["keys"].index(key) + 1) if key in row["keys"] else "miss" for key in sorted(row["expected"])]
        lines.append(f"| {row['id']} | {', '.join(ranks) or 'n/a'} | "
                     f"{'PASS' if row.get('control_pass', row['excerpts']) else 'FAIL'} |")
    lines += ["", "The 20 cases informed implementation and measure regressions on this fixture. "
              "The controls score retrieval evidence and coverage metadata. Generated answers are outside this test.", "",
              "Run `& '.venv/Scripts/python.exe' -B -m evaluation.evaluate_postgres` from the project root.", ""]
    return "\n".join(lines), passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    cases = json.loads(QUESTIONS.read_bytes())
    document, passed = report(*evaluate(cases, verify_gold(cases), args.workers), args.workers)
    if args.write_report:
        REPORT.write_text(document, encoding="utf-8")
    print(document)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()

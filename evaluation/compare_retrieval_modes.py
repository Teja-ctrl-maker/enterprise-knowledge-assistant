"""Compare keyword, semantic, and reciprocal rank fusion with the same verified cases."""

import argparse
import json
from statistics import median
from time import monotonic

from evaluation.evaluate_postgres import QUESTIONS, excerpts_match, rank_metrics, verify_gold
from src.database.load_gitlab import ROOT
from src.retrieval.embedding import embed
from src.retrieval.hybrid import retrieve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    cases = json.loads(QUESTIONS.read_bytes())
    verify_gold(cases)
    cases = [case for case in cases if case["type"] in {"single", "cross"}]
    embed(["Warm up the local encoder"])
    lines = [
        "# Retrieval strategy comparison", "",
        "Compared the same 12 answerable questions from the verified PostgreSQL fixture. "
        "Measured one warm sequential run per strategy through local psql processes.", "",
        "| Strategy | Complete records | Complete excerpts | Recall@5 | Precision@5 | MRR | nDCG@5 | Median latency |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for strategy in ("keyword", "semantic", "hybrid"):
        results, times = [], []
        excerpt_hits = 0
        for case in cases:
            started = monotonic()
            result = retrieve(case["question"], strategy=strategy)
            times.append((monotonic() - started) * 1000)
            keyed = {row["source_key"]: row for row in result["results"]}
            results.append({"keys": list(keyed), "expected": {ev["source"] for ev in case["evidence"]}})
            excerpt_hits += excerpts_match(keyed, case["evidence"])
        complete = sum(r["expected"].issubset(r["keys"]) for r in results)
        recall, precision, mrr, ndcg = rank_metrics(results)
        lines.append(f"| {strategy} | {complete}/12 | {excerpt_hits}/12 | {recall:.3f} | {precision:.3f} | {mrr:.3f} | "
                     f"{ndcg:.3f} | {median(times):.0f} ms |")
    lines += ["", "Semantic mode uses one opening projection per item and exact pgvector cosine distance. "
              "Hybrid mode uses reciprocal rank fusion with k=60, up to 30 candidates per list and five returned records. "
              "Keyword remains the workspace default because it passed the approved evidence and filter acceptance checks.", ""]
    report = "\n".join(lines)
    if args.write_report:
        (ROOT / "evaluation/reports/hybrid_retrieval.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()

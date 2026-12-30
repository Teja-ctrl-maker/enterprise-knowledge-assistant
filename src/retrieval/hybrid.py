"""Retrieve semantic candidates and combine their ranks with PostgreSQL keyword ranks."""

from collections import defaultdict
import json
import subprocess

from src.database.load_gitlab import ROOT, connection
from src.retrieval.embedding import MODEL_HASH, MODEL_ID, database_snapshot_hash, embed
from src.retrieval.search_gitlab import NOTES_QUESTION, REFERENCE, query_database, render_evidence, search


def semantic_keys(question, *, kinds=None, excluded=(), project=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise ValueError("Enter a question of 1 to 500 characters")
    vector = embed([question])[0]
    dsn, env = connection("app_user")
    env["GITLAB_VECTOR_REQUEST"] = json.dumps({
        "model": MODEL_ID, "model_hash": MODEL_HASH, "snapshot_hash": database_snapshot_hash("app_user"),
        "query": "[" + ",".join(f"{item:.8g}" for item in vector) + "]",
        "kinds": kinds, "excluded": excluded, "project": project,
    })
    output = subprocess.check_output(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
         "--file", str(ROOT / "database/vector_search.sql")],
        cwd=ROOT, env=env, encoding="utf-8", timeout=18,
    )
    return json.loads(output)


def fuse(*candidates):
    scores = defaultdict(float)
    for keys in candidates:
        for rank, key in enumerate(dict.fromkeys(keys), 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def retrieve(question, *, strategy="keyword", **scope):
    if strategy not in {"keyword", "semantic", "hybrid"}:
        raise ValueError("Unknown retrieval strategy")
    if strategy == "keyword" or REFERENCE.search(question) or NOTES_QUESTION.search(question):
        return {**search(question, **scope), "method": "keyword"}
    semantic = semantic_keys(question, **scope)
    if strategy == "hybrid":
        lexical, _ = query_database(question, **scope, max_items=30)
        keys = fuse([item["source_key"] for item in lexical["results"]], semantic)
    else:
        keys = semantic
    data, parts = query_database(question, **scope, mode="keys", included=keys[:5])
    return {**render_evidence(question, data, parts), "method": strategy}

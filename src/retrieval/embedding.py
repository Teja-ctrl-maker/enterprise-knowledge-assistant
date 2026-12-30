"""Build and query a local MiniLM document projection without sending GitLab text off the machine."""

import argparse
import csv
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

from src.database.load_gitlab import ROOT, connection, hash_file


REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
REPO = f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}"
MODEL_ID = f"minilm-l6-v2:{REVISION}:avx2-prefix128"
MODEL_ROOT = Path(os.environ.get("GITLAB_MODEL_ROOT", ROOT / "models/artifacts/minilm"))
MIGRATION = ROOT / "database/migrations/002_retrieval_vectors.sql"
ARTIFACTS = {
    "tokenizer.json": (466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
    "onnx/model_quint8_avx2.onnx": (23046789, "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
}
MODEL_FILE = "onnx/model_quint8_avx2.onnx"
MODEL_HASH = ARTIFACTS[MODEL_FILE][1]


def obtain_model():
    MODEL_ROOT.mkdir(parents=True, exist_ok=True)
    for name, (size, checksum) in ARTIFACTS.items():
        path = MODEL_ROOT / Path(name).name
        if path.exists():
            if hash_file(path) == checksum:
                continue
        # Persistent volumes can retain a partial download from an interrupted
        # startup. Verify a fresh artifact before atomically replacing that cache.
        with urlopen(f"{REPO}/{name}", timeout=40) as response:
            data = response.read(size + 1)
        if len(data) != size or sha256(data).hexdigest() != checksum:
            raise ValueError(f"Downloaded model checksum mismatch: {name}")
        with tempfile.NamedTemporaryFile(dir=MODEL_ROOT, prefix=f".{path.name}.", delete=False) as output:
            temporary_path = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    for name, (_, checksum) in ARTIFACTS.items():
        if hash_file(MODEL_ROOT / Path(name).name) != checksum:
            raise ValueError(f"Model checksum mismatch: {name}")
    tokenizer = Tokenizer.from_file(str(MODEL_ROOT / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(str(MODEL_ROOT / Path(MODEL_FILE).name),
                                 sess_options=options, providers=["CPUExecutionProvider"])
    return tokenizer, model


def embed(texts):
    import numpy as np

    tokenizer, model = encoder()
    batch = tokenizer.encode_batch(texts)
    mask = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
    inputs = {"input_ids": np.asarray([item.ids for item in batch], dtype=np.int64),
              "token_type_ids": np.asarray([item.type_ids for item in batch], dtype=np.int64),
              "attention_mask": mask}
    output = model.run(["last_hidden_state"], {key.name: inputs[key.name] for key in model.get_inputs()})[0]
    mean = (output * mask[..., None]).sum(axis=1) / mask.sum(axis=1)[:, None]
    norm = np.linalg.norm(mean, axis=1, keepdims=True)
    if mean.shape != (len(texts), 384) or not np.isfinite(mean).all() or (norm <= 0).any():
        raise ValueError("Model returned invalid vectors")
    return (mean / norm).tolist()


def database_snapshot_hash(role="bootstrap_admin"):
    dsn, env = connection(role)
    command = ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}"]
    try:
        exists = subprocess.run(
            [*command, "--command=SELECT to_regclass('enterprise.ingestion_runs') IS NOT NULL"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20,
        )
        if exists.returncode:
            raise RuntimeError("Could not inspect the loaded PostgreSQL snapshot")
        if exists.stdout.strip() != "t":
            return None
        result = subprocess.run(
            [*command, "--command=SELECT CASE WHEN count(*) = 7 AND count(DISTINCT snapshot_id) = 1 "
             "AND count(DISTINCT snapshot_sha256) = 1 THEN min(snapshot_sha256) ELSE '' END "
             "FROM enterprise.ingestion_runs"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Could not inspect the loaded PostgreSQL snapshot") from None
    if result.returncode:
        raise RuntimeError("Could not inspect the loaded PostgreSQL snapshot")
    return result.stdout.strip() or None


LOAD_BEGIN = """
\\set VERBOSITY terse
\\set SHOW_CONTEXT never
\\getenv model_id GITLAB_EMBEDDING_MODEL
\\getenv model_hash GITLAB_EMBEDDING_HASH
\\getenv snapshot_hash GITLAB_SNAPSHOT_HASH
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('enterprise.vector_build'));
SELECT set_config('enterprise.embedding_snapshot', :'snapshot_hash', true) AS ignored \\gset
CREATE TEMP TABLE vector_input (
    source_key text PRIMARY KEY, content_hash text, projection_hash text NOT NULL, embedding public.vector(384) NOT NULL
) ON COMMIT DROP;
COPY vector_input FROM STDIN WITH (FORMAT csv);
"""
LOAD_END = """
\\.
DO $$
BEGIN
    IF (SELECT count(*) FROM enterprise.ingestion_runs
        WHERE snapshot_sha256 = current_setting('enterprise.embedding_snapshot')) <> 7
       OR EXISTS (SELECT FROM vector_input a LEFT JOIN enterprise.knowledge_items b USING (source_key)
                  WHERE b.id IS NULL OR a.content_hash IS DISTINCT FROM b.content_hash) THEN
        RAISE EXCEPTION 'Embedding input does not match the loaded snapshot';
    END IF;
END $$;
INSERT INTO retrieval.models (model_id, snapshot_sha256, model_sha256, rows_indexed)
SELECT :'model_id', :'snapshot_hash', :'model_hash', count(*) FROM vector_input
ON CONFLICT (model_id) DO UPDATE SET snapshot_sha256 = excluded.snapshot_sha256,
    model_sha256 = excluded.model_sha256, rows_indexed = excluded.rows_indexed, indexed_at = clock_timestamp();
INSERT INTO retrieval.document_embeddings (model_id, item_id, content_hash, projection_hash, embedding)
SELECT :'model_id', k.id, a.content_hash, a.projection_hash, a.embedding
FROM vector_input a JOIN enterprise.knowledge_items k USING (source_key)
ON CONFLICT (model_id, item_id) DO UPDATE SET content_hash = excluded.content_hash,
    projection_hash = excluded.projection_hash, embedding = excluded.embedding;
DELETE FROM retrieval.document_embeddings e USING enterprise.knowledge_items k
WHERE e.item_id = k.id AND e.model_id = :'model_id'
AND NOT EXISTS (SELECT FROM vector_input a WHERE a.source_key = k.source_key);
COMMIT;
"""


def build_index():
    obtain_model()
    snapshot_hash = database_snapshot_hash()
    if not snapshot_hash:
        raise ValueError("PostgreSQL has no consistent loaded snapshot to index")
    dsn, env = connection("bootstrap_admin")
    env.update(GITLAB_EMBEDDING_MODEL=MODEL_ID, GITLAB_EMBEDDING_HASH=MODEL_HASH,
               GITLAB_SNAPSHOT_HASH=snapshot_hash, GITLAB_VECTOR_MIGRATION_SHA256=hash_file(MIGRATION))
    command = ["psql", "-X", "-w", "-q", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}"]
    subprocess.run([*command, "--file", str(MIGRATION)], cwd=ROOT, env=env, check=True)
    result = subprocess.run(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
         "--command=SELECT jsonb_build_object('source_key',source_key,'content_hash',content_hash,"
         "'title',title,'body',body)::text FROM enterprise.knowledge_items ORDER BY source_key"],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    if result.returncode:
        raise RuntimeError("Could not read the loaded snapshot for semantic indexing")
    source_items = [json.loads(line) for line in result.stdout.splitlines() if line]
    batch, count = [], 0
    with subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.PIPE, text=True, encoding="utf-8") as process:
        try:
            process.stdin.write(LOAD_BEGIN)
            writer = csv.writer(process.stdin, lineterminator="\n")
            for item in source_items:
                # shortcut: one opening projection per item, switch to overlapping sections after measuring recall.
                text = ((item["title"] or "") + "\n" + (item["body"] or "")[:2400]).strip()
                if text:
                    batch.append((item["source_key"], item["content_hash"], text))
                if len(batch) == 32:
                    count += write_vectors(writer, batch)
                    batch.clear()
                    if count % 512 == 0:
                        print(f"Encoded {count} source projections", file=sys.stderr, flush=True)
            if batch:
                count += write_vectors(writer, batch)
            if database_snapshot_hash() != snapshot_hash:
                raise ValueError("PostgreSQL snapshot changed during the embedding build")
            process.stdin.write(LOAD_END.lstrip("\n"))
            process.stdin.close()
            if process.wait() != 0:
                raise RuntimeError("PostgreSQL did not commit the embedding load")
        finally:
            if not process.stdin.closed:
                process.stdin.close()
    print(f"Committed {count} document projections for {MODEL_ID}")


def write_vectors(writer, batch):
    for (key, content_hash, text), vector in zip(batch, embed([row[2] for row in batch]), strict=True):
        writer.writerow((key, content_hash, sha256(text.encode("utf-8")).hexdigest(),
                         "[" + ",".join(f"{value:.8g}" for value in vector) + "]"))
    return len(batch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build",))
    parser.parse_args()
    build_index()


if __name__ == "__main__":
    main()

"""Download, inspect, and index the public incident investigation dataset."""

import argparse
import hashlib
import json
import re
import sqlite3
import textwrap
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import urlopen

DATA = Path(__file__).resolve().parents[1] / "data"
RAW = DATA / "raw"
DATABASE = DATA / "processed" / "gitlab_incidents.sqlite3"
PROJECT = "https://gitlab.com/gitlab-com/gl-infra/production"
ISSUE_API = "https://gitlab.com/api/v4/projects/gitlab-com%2Fgl-infra%2Fproduction/issues"
INCIDENT_PAIRS = (
    (15997, 15999),
    (17054, 17057),
    (18490, 18491),
    (18538, 18539),
    (19025, 19028),
    (21192, 21208),
)
RUNBOOK_PATH = "https://gitlab.com/gitlab-com/runbooks/-"
MAX_RESPONSE_BYTES = 1_000_000
MAX_PASSAGE_CHARS = 1600


def fetch(url):
    with urlopen(url, timeout=20) as response:
        final_url = urlsplit(response.geturl())
        if final_url.scheme != "https" or final_url.hostname != "gitlab.com":
            raise ValueError(f"Unexpected source address for {url}")
        content = response.read(MAX_RESPONSE_BYTES + 1)
    if not content or len(content) > MAX_RESPONSE_BYTES:
        raise ValueError(f"Empty or oversized response from {url}")
    return content


def download():
    if RAW.exists():
        print(f"Using the existing raw snapshot at {RAW}")
        return
    with TemporaryDirectory(dir=DATA) as staging:
        snapshot = Path(staging) / "raw"
        snapshot.mkdir()
        entries = []
        for incident, review in INCIDENT_PAIRS:
            for iid, kind in ((incident, "incident"), (review, "review")):
                api_url = f"{ISSUE_API}/{iid}"
                issue = json.loads(fetch(api_url))
                if issue["iid"] != iid or issue["confidential"] is not False:
                    raise ValueError(f"Unexpected or non-public issue {iid}")
                if issue["web_url"] not in {
                    f"{PROJECT}/-/{resource}/{iid}" for resource in ("issues", "work_items")
                }:
                    raise ValueError(f"Unexpected canonical URL for issue {iid}")
                if not issue["description"].strip():
                    raise ValueError(f"Empty description for issue {iid}")
                if kind == "review" and not re.search(
                    rf"(?:#|production/-/(?:issues|work_items)/){incident}\b",
                    issue["title"] + "\n" + issue["description"],
                ):
                    raise ValueError(f"Review #{iid} does not reference incident #{incident}")
                entries.append({
                    "id": str(iid), "kind": kind, "incident": incident,
                    "title": issue["title"], "url": issue["web_url"],
                    "download_url": api_url, "updated_at": issue["updated_at"],
                })
                (snapshot / f"{iid}.md").write_bytes(issue["description"].encode("utf-8"))

        runbook_url = f"{RUNBOOK_PATH}/raw/master/on-call/checklists/eoc.md"
        runbook = fetch(runbook_url)
        if not runbook.decode("utf-8").lstrip().startswith("# Engineer On Call"):
            raise ValueError("Unexpected content at the GitLab on-call runbook URL")
        (snapshot / "eoc_checklist.md").write_bytes(runbook)
        entries.append({
            "id": "eoc_checklist", "kind": "runbook", "incident": None,
            "title": "Engineer On Call (EOC) for GitLab.com",
            "url": f"{RUNBOOK_PATH}/blob/master/on-call/checklists/eoc.md",
            "download_url": runbook_url, "updated_at": None,
        })
        for entry in entries:
            raw_bytes = (snapshot / f"{entry['id']}.md").read_bytes()
            entry["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        manifest = {"downloaded_at_utc": datetime.now(timezone.utc).isoformat(), "sources": entries}
        (snapshot / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        snapshot.rename(RAW)
    print(f"Saved {len(entries)} original GitLab documents to {RAW}")


def clean_inline(line):
    line = re.sub(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])", "", line)
    line = re.sub(r"\[([^\]]+)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", line)
    line = re.sub(r"<?https?://[^\s>|)]+>?", "", line)
    return re.sub(r"</?(?:details|summary)\b[^>]*>", "", line).strip()


def passages(markdown, kind):
    # Keep the original line numbers after removing hidden comments and display markup.
    visible = re.sub(r"<!--.*?(?:-->|\Z)", lambda match: re.sub(r"[^\n]", " ", match[0]), markdown, flags=re.S)
    section = "Overview"
    buffer = []
    size = 0
    skipped_level = 0
    first_line = last_line = 0
    for number, line in enumerate(visible.splitlines(), 1):
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            level = len(heading[1])
            if skipped_level and level > skipped_level:
                continue
            if buffer:
                yield section, first_line, last_line, "\n".join(buffer)
                buffer, size = [], 0
            section = clean_inline(heading[2])
            template = (
                kind == "review" and section in {"Guidelines", "Review Guidelines"}
                or kind == "incident" and section in {":books: References and helpful links", "Deployment Guidance"}
            )
            skipped_level = level if template else 0
            continue
        if skipped_level or re.match(r"^\s*\[[^\]]+\]:\s", line):
            continue
        cleaned = clean_inline(line)
        if re.fullmatch(r"(?:\d+[.)]\s*)?\.{2,}", cleaned):
            continue
        for part in textwrap.wrap(cleaned, MAX_PASSAGE_CHARS):
            if buffer and size + 1 + len(part) > MAX_PASSAGE_CHARS:
                yield section, first_line, last_line, "\n".join(buffer)
                buffer, size = [], 0
            if not buffer:
                first_line = number
            size += len(part) + bool(buffer)
            buffer.append(part)
            last_line = number
    if buffer:
        yield section, first_line, last_line, "\n".join(buffer)


def build():
    manifest = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for source in manifest["sources"]:
        if not re.fullmatch(r"\d+|eoc_checklist", source["id"]):
            raise ValueError("Invalid source ID in the manifest")
        original = (RAW / f"{source['id']}.md").read_bytes()
        if hashlib.sha256(original).hexdigest() != source["sha256"]:
            raise ValueError(f"Raw source hash mismatch for {source['id']}")
        cleaned = list(passages(original.decode("utf-8"), source["kind"]))
        if not cleaned:
            raise ValueError(f"No visible content for {source['id']}")
        print(f"{source['kind']:8} {source['id']:14} {len(original):6} bytes  {len(cleaned):3} passages")
        rows.extend(
            (source["id"], first, last, source["title"], section, body)
            for section, first, last, body in cleaned
        )

    DATABASE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=DATABASE.parent) as staging:
        candidate = Path(staging) / DATABASE.name
        with closing(sqlite3.connect(candidate)) as writer, writer:
            writer.executescript("""
                CREATE TABLE sources (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, incident INTEGER, title TEXT NOT NULL,
                    url TEXT NOT NULL, updated_at TEXT, sha256 TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE passages USING fts5(
                    source_id UNINDEXED, start_line UNINDEXED, end_line UNINDEXED, title, section, body
                );
            """)
            columns = ("id", "kind", "incident", "title", "url", "updated_at", "sha256")
            writer.executemany("INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (tuple(source[key] for key in columns) for source in manifest["sources"]))
            writer.executemany("INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?)", rows)
            writer.execute("INSERT INTO passages(passages) VALUES ('integrity-check')")
        verify(candidate)
        candidate.replace(DATABASE)
    print(f"Stored {len(rows)} searchable passages in {DATABASE}")


def verify(path=DATABASE):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        if reader.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if reader.execute("""
            SELECT id FROM sources EXCEPT SELECT source_id FROM passages
            UNION ALL
            SELECT source_id FROM passages WHERE source_id NOT IN (SELECT id FROM sources)
        """).fetchone():
            raise ValueError("Source and passage tables do not agree")
        if reader.execute("""
            SELECT rowid FROM passages WHERE length(body) = 0 OR start_line > end_line
                OR instr(body, '<!--') > 0 OR instr(body, 'http://') > 0 OR instr(body, 'https://') > 0
                OR section IN ('Guidelines', 'Review Guidelines', ':books: References and helpful links', 'Deployment Guidance')
        """).fetchone():
            raise ValueError("Invalid line range or uncleaned passage")
        for source, phrase in (
            ("15997", '"background jobs"'),
            ("15999", '"outdated production configuration"'),
            ("eoc_checklist", '"beginning your daily on call shift"'),
        ):
            match = reader.execute(
                "SELECT rowid FROM passages WHERE passages MATCH ? AND source_id = ? ORDER BY bm25(passages) LIMIT 1",
                (phrase, source),
            ).fetchone()
            if not match:
                raise ValueError(f"Search could not find the expected evidence in {source}")
        try:
            reader.execute("CREATE TABLE write_probe (id INTEGER)")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_READONLY:
                raise
        else:
            raise RuntimeError("The read-only connection unexpectedly allowed a write")
    print("Verified SQLite integrity, source coverage, three search cases, and write rejection.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("download", "build", "verify"))
    command = parser.parse_args().command
    {"download": download, "build": build, "verify": verify}[command]()

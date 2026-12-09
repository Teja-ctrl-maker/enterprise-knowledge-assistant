"""Retrieve verified excerpts from the approved GitLab snapshot in read-only PostgreSQL."""

import argparse
import base64
from collections import Counter
from hashlib import sha256
import json
import re
import subprocess

from src.database.load_gitlab import MANIFEST, ROOT, connection
from src.processing.text_cleaning import URL, clean_body, markdown, scrub


KINDS = ("handbook", "product_docs", "incident", "incident_review", "issue", "merge_request", "note")
WORD = re.compile(r"[^\W]+")
STOP_WORDS = set("""
    a after all an and any are as at before both by can could did do does for from had has have how in
    into is it its much of on or our should that the their these they this those to was were what when
    where which who why will with would you your many often take during say report use change proposed
""".split())
REFERENCE = re.compile(r"(?<![\w./#!=])(?:(?P<project>[\w.-]+(?:/[\w.-]+)+))?"
                       r"(?P<kind>[#!])(?P<iid>[1-9][0-9]{0,9})(?![\w#])")
PART_SEPARATOR = re.compile(r",?\s+and\s+(?=(?:what|which|who|how|why|when|where)\b)", re.I)
NOTES_QUESTION = re.compile(r"\b(?:commenters?|comments?|discussions?|note bodies)\b", re.I)
MEASUREMENT = re.compile(r"\bhow (?:long|often|many|much)\b|\b(?:duration|deadline|when)\b", re.I)
UNIT = re.compile(r"\b(?:\d[\d,.]*|once|twice|one|two|three)\s*(?:per\s+)?(?:seconds?|minutes?|hours?|days?|weeks?|months?|workflows?)\b", re.I)
TIME_FIELD = re.compile(r"\b(?:impact start time|impact end time|total duration|customers affected)\b", re.I)
LICENSE_LABEL = re.compile(r"\b(?:CC[- ]BY|Creative Commons|Attribution[- ]ShareAlike|SPDX|licensed under)\b", re.I)
CAUSE_SIGNAL = re.compile(r"\b(?:because|due to|root cause|resulted in|restarted .{1,50} before)\b", re.I)
MARKDOWN_TARGET = re.compile(r"\]\([^)\n]*\)")
SQL = ROOT / "database/search_gitlab.sql"


def tokens(text):
    return list(dict.fromkeys(word for word in WORD.findall(text.casefold()) if word not in STOP_WORDS))[:20]


def search_terms(text):
    words = tokens(text)
    if re.search(r"\b(?:new[- ]hires?|new team members?)\b", text, re.I):
        words.append("onboarding")
    if re.search(r"\b(?:lost access|how many .*affected)\b", text, re.I):
        words.extend(("impact", "affected"))
    return list(dict.fromkeys(words))[:20]


def preferred_kinds(text):
    if re.search(r"\b(?:contribut\w*|product development)\b.*\b(?:guide|documentation)\b", text, re.I):
        return ["product_docs"]
    if re.search(r"\b(?:handbook|onboarding|new[- ]hires?|new team members?)\b", text, re.I):
        return ["handbook"]
    if re.search(r"\b(?:incident|outage|review|probes? keep failing|lost access)\b", text, re.I):
        return ["incident", "incident_review"]
    if re.search(r"\b(?:merge request|proposed change)\b", text, re.I):
        return ["merge_request"]
    return []


def search_parts(question, mode):
    if mode == "baseline":
        return [question]
    pair = PART_SEPARATOR.split(question, maxsplit=1)
    if len(pair) == 2 and all(len(tokens(piece)) >= 3 for piece in pair):
        return pair
    return [question]


def clauses_for(parts, mode):
    clauses = []
    for index, part in enumerate(parts):
        references = list(REFERENCE.finditer(part)) if mode != "baseline" else []
        phrase = part if mode == "baseline" else f" {' '.join(WORD.findall(part.casefold()))} "
        clause = {"part": index, "phrase": phrase, "terms": search_terms(part),
                  "preferred": preferred_kinds(part), "iid": None}
        if references:
            for reference in references:
                clauses.append({**clause, "part": len(clauses), "iid": int(reference["iid"]),
                                "ref_type": "issue" if reference["kind"] == "#" else "merge_request",
                                "ref_project": reference["project"]})
        else:
            clauses.append({**clause, "part": len(clauses)})
    return clauses


def query_database(question, *, kinds=None, excluded=(), project=None, mode="search",
                   included=None, max_items=5):
    if not isinstance(question, str) or not question.strip() or len(question) > 500 or "\x00" in question:
        raise ValueError("Enter a question of 1 to 500 characters")
    if kinds is not None and not set(kinds).issubset(KINDS):
        raise ValueError("Unknown source kind")
    if not 1 <= max_items <= 30 or (mode == "keys" and included is None):
        raise ValueError("Invalid retrieval candidate limit or exact-key filter")
    parse_mode = "baseline" if mode == "keys" else mode
    parts = search_parts(question, parse_mode)
    clauses = clauses_for(parts, parse_mode)
    if len(clauses) > 5:
        raise ValueError("Search for at most five issue or merge request references")
    request = {"mode": mode, "clauses": clauses, "kinds": kinds, "excluded": excluded, "project": project,
               "included": included, "max_items": max_items}
    dsn, env = connection("app_user")
    env["GITLAB_SEARCH_REQUEST"] = json.dumps(request, ensure_ascii=True)
    output = subprocess.check_output(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}", "--file", str(SQL)],
        cwd=ROOT, env=env, encoding="utf-8", timeout=20,
    )
    return json.loads(output), parts


def original_text(row, manifest):
    locator = row["locator"]
    path = (ROOT / locator["file"]).resolve()
    if not path.is_relative_to((ROOT / "data/raw").resolve()):
        raise ValueError("Citation locator is outside the raw snapshot")
    contents = path.read_bytes()
    checksum = sha256(contents).hexdigest()
    if checksum != manifest["inputs"].get(locator["file"]) or checksum != locator.get("batch_sha256", checksum):
        raise ValueError(f"Raw evidence checksum mismatch for {row['source_key']}")
    if row["kind"] == "handbook":
        return contents.decode("utf-8-sig")
    record = json.loads(contents.split(b"\n")[locator["line"] - 1])
    if row["kind"] == "product_docs":
        original = base64.b64decode(record["content"], validate=True)
        if record["file_path"] != row["source_id"] or record["commit_id"] != row["version"]:
            raise ValueError("Product documentation locator does not match its pinned revision")
        return original.decode("utf-8-sig")
    if (record["id"], record["iid"], record["project_id"]) != (row["source_id"], row["iid"], row["project_id"]):
        raise ValueError("Raw API identity does not match its citation")
    return record["description"]


def display_line(text):
    return URL.sub("[link]", MARKDOWN_TARGET.sub("]", text)).strip()


def evidence_windows(body, question):
    lines = body.splitlines()
    words = {word[:5] for word in search_terms(question)}
    measure = bool(MEASUREMENT.search(question))
    license_question = "licen" in words
    proposal_question = bool(re.search(r"\b(?:propos\w+|what would)\b", question, re.I))
    cause_question = bool(re.search(r"\b(?:why|cause|trigger\w*)\b", question, re.I))
    in_proposal = False
    candidates = []
    for index, line in enumerate(lines):
        visible = display_line(line)
        if visible.startswith("#"):
            in_proposal = bool(re.search(r"\b(?:proposal|solution|what does .* do)\b", visible, re.I))
            continue
        if not visible or visible.startswith("| ---"):
            continue
        hits = len(words.intersection(word[:5] for word in WORD.findall(visible.casefold())))
        score = 3 * hits + (8 * bool(UNIT.search(visible)) + 6 * bool(TIME_FIELD.search(visible)) if measure else 0)
        score += 12 * (license_question and bool(LICENSE_LABEL.search(visible)))
        score += 5 * (proposal_question and in_proposal and hits > 0)
        score += 9 * (cause_question and hits > 0 and bool(CAUSE_SIGNAL.search(visible)))
        candidates.append((-score, index))
    windows = []
    occupied = set()
    for _, index in sorted(candidates):
        if index in occupied:
            continue
        left, right = max(0, index - 2), min(len(lines), index + 3)
        windows.append((left, right))
        occupied.update(range(max(0, left - 1), right + 1))
        if len(windows) == 4:
            break
    return lines, sorted(windows)


def citation_excerpts(row, question, manifest):
    if not row["body"]:
        return []
    original = original_text(row, manifest)
    document = row["kind"] in {"handbook", "product_docs"}
    clean = markdown(original, Counter())[2] if document else clean_body(original, Counter())
    if clean != row["body"] or sha256(clean.encode("utf-8")).hexdigest() != row["sha256"]:
        raise ValueError(f"Body does not match pinned source for {row['source_key']}")
    normalized_lines, windows = evidence_windows(clean, question)
    raw_lines = [display_line(scrub(line, Counter())) for line in original.splitlines()]
    snippets = []
    for left, right in windows:
        visible = [display_line(line) for line in normalized_lines[left:right]]
        while visible and not visible[0]:
            visible.pop(0)
            left += 1
        while visible and not visible[-1]:
            visible.pop()
        locations = [index for index, line in enumerate(raw_lines) if line == visible[0]
                     and raw_lines[index:index + len(visible)] == visible]
        section = next((heading["path"] for heading in reversed(row["headings"] or [])
                        if heading["body_line"] <= left + 1), [])
        text = "\n".join(visible)
        snippets.append({"text": text if len(text) <= 900 else text[:897] + "...",
                         "section": [display_line(label) for label in section],
                         "original_lines": [locations[0] + 1, locations[0] + len(visible)]
                         if len(locations) == 1 else None})
    return snippets


def search(question, **scope):
    data, parts = query_database(question, **scope)
    return render_evidence(question, data, parts)


def render_evidence(question, data, parts):
    manifest = json.loads(MANIFEST.read_bytes())
    results = []
    for row in data["results"]:
        part = parts[row["part"]] if row["part"] < len(parts) else question
        excerpts = citation_excerpts(row, part, manifest)
        results.append({name: row[name] for name in ("source_key", "kind", "url", "origin", "version", "collected_at", "locator")}
                       | {"title": display_line(row["title"] or ""), "excerpts": excerpts})
    status = "evidence_available" if results else "no_evidence"
    if data["ambiguous_reference"]:
        status = "ambiguous_reference"
    elif NOTES_QUESTION.search(question) and not data["notes_available"] and not data["unmatched_reference"]:
        status = "notes_unavailable"
    return {"status": status, "results": results, "relationships": data["relationships"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--kind", choices=KINDS, action="append")
    parser.add_argument("--project", type=int, choices=(7444821, 278964))
    parser.add_argument("--exclude-source", action="append", default=[])
    args = parser.parse_args()
    try:
        result = search(args.question, kinds=args.kind, excluded=args.exclude_source, project=args.project)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

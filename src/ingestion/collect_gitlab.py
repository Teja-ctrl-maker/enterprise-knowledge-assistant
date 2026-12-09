"""Collect and verify the bounded Phase 2 public GitLab snapshot."""

import argparse
import base64
import hashlib
import json
import os
import random
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "sources.yaml"
CHECKPOINT = Path("data/manifests/phase_2_gitlab.json")
ORIGIN = "https://gitlab.com"
API = ORIGIN + "/api/v4"
PRODUCT_LINK = re.compile(
    r"https://gitlab\.com/gitlab-org/gitlab/-/(issues|work_items|merge_requests)/([1-9]\d*)\b"
)
DOC_LICENSE = "CC BY-SA 4.0; see GitLab documentation license and per-file notices"
ISSUE_LICENSE = "Public at collection; redistribution rights require source-specific review"
GAPS = (
    ("production label catalog", "GET /projects/7444821/labels?search=severity", 401, "Phase 1"),
    ("production review notes", "GET /projects/7444821/issues/20942/notes", 401, "Phase 1"),
    ("production structured issue links", "GET /projects/7444821/issues/20942/links", 401, "Phase 1"),
    ("product issue notes", "GET /projects/278964/issues/646034/notes?activity_filter=only_comments&per_page=5", 401, "Phase 2 preflight"),
    ("product merge request notes", "GET /projects/278964/merge_requests/279644/notes", 401, "Phase 1"),
    ("product merge request discussions", "GET /projects/278964/merge_requests/279644/discussions", 401, "Phase 1"),
    ("production item #20939", "GET /projects/7444821/issues/20939", 404, "Phase 1"),
)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def api_url(endpoint, **params):
    return f"{API}{endpoint}" + (f"?{urlencode(params)}" if params else "")


def validate_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc) != ("https", "gitlab.com") or not parsed.path.startswith("/api/v4/projects/"):
        raise ValueError("Request is outside the approved public GitLab projects API")
    return parsed


def next_page(url, headers):
    current = validate_url(url)
    query = dict(parse_qsl(current.query))
    current_page = int(query.get("page", "1"))
    page = headers.get("X-Next-Page")
    if page:
        if not page.isdigit() or int(page) != current_page + 1:
            raise ValueError("Unexpected next-page header")
        query["page"] = page
        return urlunsplit(current._replace(query=urlencode(query)))
    match = re.search(r'<([^<>]+)>\s*;\s*rel="?next"?', headers.get("Link", ""))
    if match:
        target = validate_url(urljoin(url, match[1]))
        target_query = dict(parse_qsl(target.query))
        if target.path != current.path or target_query.pop("page", None) != str(current_page + 1):
            raise ValueError("Pagination changed endpoint or skipped a page")
        query.pop("page", None)
        if any(target_query.get(key) != value for key, value in query.items()):
            raise ValueError("Pagination changed the original query")
        return target.geturl()
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def delay_for(header):
    if not header:
        return 2 + random.random()
    try:
        return float(header)
    except ValueError:
        return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())


def fetch(url, response_cap):
    validate_url(url)
    opener = build_opener(NoRedirect())
    previous_errors = []
    for attempt in (1, 2):
        result = {"requested_url": url, "utc": now(), "attempts": attempt}
        try:
            request = Request(url, headers={"Accept": "application/json", "User-Agent": "GitLab Phase 2 public collector"})
            with opener.open(request, timeout=20) as response:
                raw = response.read(response_cap + 1)
                result["http_status"] = response.status
                if len(raw) > response_cap:
                    raise ValueError("Response exceeded the configured byte limit")
                result["response_sha256"] = sha256(raw)
                result["response_bytes"] = len(raw)
                result["next_url"] = next_page(url, response.headers)
            result["retry_events"] = previous_errors
            return result, json.loads(raw)
        except HTTPError as error:
            result.update(http_status=error.code, error=f"HTTP {error.code} {error.reason}")
            if attempt == 2 or (error.code != 429 and error.code < 500):
                break
            try:
                delay = delay_for(error.headers.get("Retry-After"))
            except (ValueError, TypeError, OverflowError):
                result["error"] += "; invalid Retry-After, retry deferred"
                break
            if not 0 <= delay <= 30:
                result["error"] += "; Retry-After exceeds the current wait allowance"
                break
        except (TimeoutError, URLError) as error:
            result["error"] = type(error).__name__ + ": " + str(error)[:160]
            if attempt == 2:
                break
            delay = delay_for(None)
        except ValueError as error:
            result["error"] = str(error)
            break
        previous_errors.append(result["error"])
        time.sleep(delay)
    result["retry_events"] = previous_errors
    return result, None


@contextmanager
def run_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_atomic(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(contents)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def read_batch(path):
    first, *rows = path.read_bytes().splitlines()
    return json.loads(first), [json.loads(row) for row in rows]


class Collector:
    def __init__(self, root, config, config_bytes, request=fetch):
        self.root = root
        self.config = config
        self.config_hash = sha256(config_bytes)
        self.limits = config["limits"]
        self.request = request
        self.checkpoint = root / CHECKPOINT
        if self.checkpoint.exists():
            self.state = json.loads(self.checkpoint.read_bytes())
            if self.state["config_sha256"] != self.config_hash:
                raise ValueError("The approved configuration differs from the saved snapshot")
        else:
            self.state = {
                "snapshot_id": config["snapshot_id"], "created_at_utc": now(),
                "config_sha256": self.config_hash, "configuration": config, "requests": {},
                "coverage_gaps": [
                    {"source": source, "request": request_path, "http_status": status, "evidence": evidence,
                     "status": "unavailable_on_anonymous_route"}
                    for source, request_path, status, evidence in GAPS
                ],
            }
        self.consumed_bytes = sum(x.get("file_bytes", 0) for x in self.state["requests"].values())

    def save(self):
        write_atomic(self.checkpoint, (json.dumps(self.state, indent=2, ensure_ascii=True) + "\n").encode())

    def batches(self, source, directory, urls, select, license_name=ISSUE_LICENSE):
        requests = self.state["requests"]
        pending = []
        results = {}
        for url in dict.fromkeys(urls):
            validate_url(url)
            key = f"{source}-{sha256(url.encode())[:20]}"
            relative = Path(directory) / (key + ".jsonl")
            path = self.root / relative
            prior = requests.get(key)
            if path.exists():
                if prior and prior.get("file_sha256") and prior["file_sha256"] != sha256(path.read_bytes()):
                    raise ValueError(f"SHA-256 mismatch for {relative.as_posix()}")
                header, records = read_batch(path)
                if header["requested_url"] != url or header["record_count"] != len(records):
                    raise ValueError(f"Invalid recovered batch {relative.as_posix()}")
                if not prior or "file_sha256" not in prior:
                    self.register_file(key, path, relative, header)
                results[url] = (header, records)
            elif prior and prior.get("file_sha256"):
                raise ValueError(f"Missing checkpointed batch {relative.as_posix()}")
            elif prior and prior.get("state") != "pending":
                results[url] = (prior, [])
            else:
                if not prior and len(requests) >= self.limits["request_urls"]:
                    raise ValueError("Approved request budget exhausted")
                requests[key] = {"source": source, "requested_url": url, "state": "pending"}
                pending.append((key, url, relative))
        if not pending:
            return results
        self.save()
        with ThreadPoolExecutor(max_workers=min(4, len(pending))) as workers:
            outcomes = workers.map(lambda item: self.request(item[1], self.limits["response_bytes"]), pending)
            for (key, url, relative), (meta, data) in zip(pending, outcomes, strict=True):
                meta.update(source=source, snapshot_id=self.config["snapshot_id"], license=license_name)
                if data is None:
                    meta["state"] = "failed"
                    requests[key] = meta
                    self.save()
                    results[url] = (meta, [])
                    continue
                try:
                    records, skipped = select(url, data)
                except (ValueError, KeyError, TypeError) as error:
                    meta.update(state="failed", error=f"Response validation: {error}")
                    requests[key] = meta
                    self.save()
                    results[url] = (meta, [])
                    continue
                meta.update(state="saved", record_count=len(records), skipped=skipped)
                contents = "".join(json.dumps(row, ensure_ascii=True) + "\n" for row in (meta, *records)).encode()
                if self.consumed_bytes + len(contents) > self.limits["new_raw_bytes"]:
                    raise ValueError("Approved disk budget exhausted")
                path = self.root / relative
                write_atomic(path, contents)
                self.register_file(key, path, relative, meta)
                results[url] = (meta, records)
        return {url: results[url] for url in dict.fromkeys(urls)}

    def register_file(self, key, path, relative, header):
        contents = path.read_bytes()
        self.consumed_bytes += len(contents)
        self.state["requests"][key] = {
            **header, "file": relative.as_posix(), "file_bytes": len(contents), "file_sha256": sha256(contents),
        }
        self.save()

    def pages(self, source, directory, url, cap, selector, prior=(), identity="id"):
        records = list(prior)
        visited = set()
        while url and len(records) < cap:
            if url in visited:
                raise ValueError(f"Pagination loop for {source}")
            visited.add(url)
            ids = {row[identity] for row in records}

            def select(_, payload):
                if not isinstance(payload, list):
                    raise ValueError("Expected a list from the paginated endpoint")
                accepted, skipped = [], {"duplicate": 0, "outside_cap": 0, "ineligible": 0}
                for row in payload:
                    if not selector(row):
                        skipped["ineligible"] += 1
                    elif row[identity] in ids:
                        skipped["duplicate"] += 1
                    elif len(records) + len(accepted) >= cap:
                        skipped["outside_cap"] += 1
                    else:
                        ids.add(row[identity])
                        accepted.append(row)
                return accepted, skipped

            meta, received = self.batches(source, directory, [url], select)[url]
            if meta["state"] == "failed":
                break
            records.extend(received)
            url = meta["next_url"]
        return records


def belongs(record, project, kind):
    public = record.get("confidential") is False if kind == "issues" else not record.get("confidential")
    url = record.get("web_url", "")
    prefix = f"{ORIGIN}/{project['path']}/-/"
    return public and record.get("project_id") == project["id"] and isinstance(record.get("id"), int) and url.startswith(prefix)


def references(incidents):
    links = set()
    for record in incidents:
        for match in PRODUCT_LINK.finditer(record.get("description") or ""):
            kind = "merge_requests" if match[1] == "merge_requests" else "issues"
            links.add((record["iid"], kind, int(match[2]), match[0]))
    return sorted(links, key=lambda link: (-link[0], link[1], link[2], link[3]))


def one_record(payload, predicate):
    if not isinstance(payload, dict) or not predicate(payload):
        raise ValueError("Record does not match the requested public source")
    return [payload], {}


def handbook_inventory(root, cap):
    manifest = json.loads((root / "data/manifests/phase_1_handbook.json").read_bytes())
    handbook = root / "data/raw/handbook"
    git = ["git", "--no-optional-locks", "-C", str(handbook)]
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    status = subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=no"], text=True)
    if head != manifest["commit"] or status:
        raise ValueError("Phase 1 handbook does not match its clean pinned snapshot")
    paths = subprocess.check_output([*git, "ls-files", "-z", "--", "content/handbook"]).decode("utf-8").split("\0")
    eligible = sorted(path for path in paths if path.lower().endswith((".md", ".markdown")))
    count, size = 0, 0
    for path in eligible:
        length = (handbook / path).stat().st_size
        if size + length > cap:
            break
        count += 1
        size += length
    return {"commit": head, "tree": manifest["tree"], "source_url": manifest["source_url"],
            "license": manifest["handbook_content_license"], "raw_path": "data/raw/handbook",
            "eligible_markdown": len(eligible), "selected_markdown": count, "selected_bytes": size}


def collect_product(collector, links, window):
    product = collector.config["projects"]["product"]
    prefix = f"/projects/{product['id']}"
    collected = {}
    selections = {}
    for kind in ("issues", "merge_requests"):
        ids = list(dict.fromkeys(link[2] for link in links if link[1] == kind))
        preferred_ids = ids[:collector.limits["preferred_links_per_type"]]
        urls = {api_url(f"{prefix}/{kind}/{iid}"): iid for iid in preferred_ids}
        directory = "data/raw/" + kind
        batches = collector.batches(
            kind + "_linked", directory, urls,
            lambda url, obj: one_record(obj, lambda row: belongs(row, product, kind) and row["iid"] == urls[url]),
        )
        preferred = [row for _, rows in batches.values() for row in rows]
        fallback = api_url(f"{prefix}/{kind}", scope="all", state="all", **window)
        collected[kind] = collector.pages(
            kind, directory, fallback, collector.limits[kind],
            lambda row: belongs(row, product, kind), preferred,
        )
        selections[kind] = {"referenced_iids": len(ids), "attempted_preferred": len(urls),
                            "preferred_collected": len(preferred)}
    return collected, selections


def collect_docs(collector):
    product = collector.config["projects"]["product"]
    prefix = f"/projects/{product['id']}/repository"
    ref = collector.config["docs"]["ref"]
    paths = {}
    for root, quota in collector.config["docs"]["markdown_roots"].items():
        remaining = min(quota, collector.limits["product_docs"] - len(paths))
        url = api_url(prefix + "/tree", path=root, recursive="true", ref=ref, per_page=100)
        catalog = collector.pages(
            "product_doc_tree", "data/manifests/phase_2_catalog", url, remaining,
            lambda row: row.get("type") == "blob" and row.get("path", "").startswith(root + "/")
            and row["path"].lower().endswith(".md"),
            identity="path",
        )
        paths.update({row["path"]: root for row in catalog})
    urls = {api_url(prefix + "/files/" + quote(path, safe=""), ref=ref): path for path in paths}

    def select(url, payload):
        def verify(row):
            body = base64.b64decode(row["content"], validate=True)
            return (row["file_path"] == urls[url] and row["commit_id"] == ref
                    and len(body) == row["size"] and sha256(body) == row["content_sha256"])
        return one_record(payload, verify)

    saved = []
    for start in range(0, len(urls), 12):
        group = list(urls)[start:start + 12]
        batches = collector.batches("product_docs", "data/raw/product_docs", group, select, DOC_LICENSE)
        saved.extend(row for _, rows in batches.values() for row in rows)
        if (start + 12) % 60 == 0 or start + 12 >= len(urls):
            print(f"Verified product documentation files: {len(saved)}/{len(urls)}", flush=True)
    return saved, {root: sum(paths[row["file_path"]] == root for row in saved)
                   for root in collector.config["docs"]["markdown_roots"]}


def collect(collector):
    config = collector.config
    production = config["projects"]["production"]
    prefix = f"/projects/{production['id']}/issues"
    window = {key: config[key] for key in ("created_after", "created_before")}
    window.update(order_by="created_at", sort="desc", per_page=50)
    collector.state["handbook"] = handbook_inventory(collector.root, collector.limits["handbook_markdown_bytes"])
    collector.save()
    incidents = collector.pages(
        "incidents", "data/raw/incidents", api_url(prefix, scope="all", state="all", issue_type="incident", **window),
        collector.limits["incidents"], lambda row: belongs(row, production, "issues") and row["issue_type"] == "incident",
    )
    reviews = collector.pages(
        "incident_reviews", "data/raw/incidents", api_url(prefix, scope="all", state="all", labels="incident-review", **window),
        collector.limits["incident_reviews"],
        lambda row: belongs(row, production, "issues") and row["issue_type"] == "issue"
        and "incident-review" in row.get("labels", []),
    )
    print(f"Production: {len(incidents)} typed incidents, {len(reviews)} review issues", flush=True)
    links = references(incidents + reviews)
    product_records, selections = collect_product(collector, links, window)
    print(f"Product: {len(product_records['issues'])} issues, {len(product_records['merge_requests'])} merge requests", flush=True)
    known = {kind: {record["iid"] for record in rows} for kind, rows in product_records.items()}
    collector.state["explicit_references"] = [
        {"production_iid": prod, "product_type": kind, "product_iid": iid, "public_url": url,
         "target_in_snapshot": iid in known[kind]}
        for prod, kind, iid, url in links
    ]
    collector.state["product_selection"] = selections
    product = config["projects"]["product"]
    mrs = product_records["merge_requests"][:collector.limits["closing_issue_samples"]]
    url_to_mr = {
        api_url(f"/projects/{product['id']}/merge_requests/{row['iid']}/closes_issues", per_page=5): row["iid"]
        for row in mrs
    }

    def select_closing(_, payload):
        if not isinstance(payload, list):
            raise ValueError("Expected a list of linked issues")
        eligible = [row for row in payload if belongs(row, product, "issues")]
        return eligible[:5], {"ineligible": len(payload) - len(eligible), "outside_cap": max(0, len(eligible) - 5)}

    closing = collector.batches("mr_closing_issues", "data/raw/relationships", url_to_mr, select_closing)
    collector.state["closing_issue_samples"] = [
        {"merge_request_iid": url_to_mr[url], "issue_iids": [row["iid"] for row in rows],
         "http_status": meta.get("http_status"), "next_page": bool(meta.get("next_url"))}
        for url, (meta, rows) in closing.items()
    ]
    collector.save()
    docs, by_root = collect_docs(collector)
    collector.state["counts"] = {"incidents": len(incidents), "incident_reviews": len(reviews),
                                 **{kind: len(rows) for kind, rows in product_records.items()},
                                 "notes": 0, "product_docs": len(docs)}
    collector.state["docs_by_root"] = by_root
    collector.state["optional_status"] = "deferred; Phase 1 verified the public RSS URL"
    collector.state["collection_finished_at_utc"] = now()
    collector.save()


def verify(collector):
    from collections import Counter

    counts = Counter()
    seen = set()
    for batch in collector.state["requests"].values():
        if batch["state"] != "saved":
            continue
        path = collector.root / batch["file"]
        if sha256(path.read_bytes()) != batch["file_sha256"]:
            raise ValueError(f"SHA-256 mismatch for {batch['file']}")
        header, rows = read_batch(path)
        if header["record_count"] != len(rows):
            raise ValueError(f"Record count mismatch for {batch['file']}")
        source = header["source"].removesuffix("_linked")
        counts[source] += len(rows)
        if source in collector.state["counts"]:
            for row in rows:
                key = source, row["file_path"] if source == "product_docs" else row["id"]
                if key in seen:
                    raise ValueError(f"Duplicate {source} record in stored pages")
                seen.add(key)
    for source, expected in collector.state["counts"].items():
        if counts[source] != expected or expected > collector.limits[source]:
            raise ValueError(f"Stored count or cap mismatch for {source}")
    print(json.dumps({"counts": collector.state["counts"], "saved_bytes": collector.consumed_bytes,
                      "requests": len(collector.state["requests"]),
                      "failed": sum(row["state"] == "failed" for row in collector.state["requests"].values())}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("collect", "verify"))
    command = parser.parse_args().command
    raw_config = CONFIG.read_bytes()
    with run_lock(ROOT / "data/manifests/.phase_2_gitlab.lock"):
        collector = Collector(ROOT, yaml.safe_load(raw_config), raw_config)
        if command == "collect" and "collection_finished_at_utc" not in collector.state:
            collect(collector)
        verify(collector)

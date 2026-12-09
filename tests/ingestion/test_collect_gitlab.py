import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "ingestion"))

from collect_gitlab import Collector, api_url, next_page, references


class CollectionTests(unittest.TestCase):
    def test_pagination_preserves_scope(self):
        first = api_url("/projects/42/issues", scope="all", per_page=2)
        second = api_url("/projects/42/issues", scope="all", per_page=2, page=2)
        self.assertEqual(next_page(first, {"X-Next-Page": "2"}), second)
        self.assertEqual(next_page(first, {"Link": f'<{second}>; rel="next"'}), second)
        for changed in (
            second.replace("gitlab.com", "elsewhere.example"),
            second.replace("scope=all", "scope=assigned_to_me"),
        ):
            with self.assertRaises(ValueError):
                next_page(first, {"Link": f'<{changed}>; rel="next"'})

    def test_deduplicates_and_resumes_with_no_new_requests(self):
        config = {
            "snapshot_id": "test",
            "limits": {"request_urls": 2, "response_bytes": 5000, "new_raw_bytes": 5000},
        }
        first = api_url("/projects/42/issues", per_page=2)
        second = first + "&page=2"
        pages = {first: ([{"id": 1}, {"id": 2}], second),
                 second: ([{"id": 2}, {"id": 3}, {"id": 4}], None)}
        calls = []

        def request(url, _):
            calls.append(url)
            rows, continuation = pages[url]
            return {"requested_url": url, "http_status": 200, "next_url": continuation}, rows

        with TemporaryDirectory(dir=ROOT / "tests") as temporary:
            root = Path(temporary)
            first_run = Collector(root, config, b"same config", request=request)
            expected = [{"id": 1}, {"id": 2}, {"id": 3}]
            self.assertEqual(first_run.pages("issues", "data/raw/issues", first, 3, lambda row: True), expected)
            self.assertEqual(calls, [first, second])
            entries = list(first_run.state["requests"].values())
            self.assertEqual(entries[1]["skipped"], {"duplicate": 1, "outside_cap": 1, "ineligible": 0})
            with self.assertRaises(ValueError):
                Collector(root, config, b"changed config", request=request)

            # Simulate a crash after committing a raw batch and before updating the manifest.
            key = next(key for key, value in first_run.state["requests"].items() if value["requested_url"] == second)
            first_run.state["requests"][key] = {"state": "pending", "requested_url": second}
            first_run.save()
            resumed = Collector(root, config, b"same config", request=request)
            self.assertEqual(resumed.pages("issues", "data/raw/issues", first, 3, lambda row: True), expected)
            self.assertEqual(calls, [first, second])
            resumed_checkpoint = json.loads(resumed.checkpoint.read_bytes())
            self.assertIn("file_sha256", resumed_checkpoint["requests"][key])

    def test_denied_requests_are_distinct_from_empty_successes(self):
        config = {
            "snapshot_id": "test",
            "limits": {"request_urls": 2, "response_bytes": 5000, "new_raw_bytes": 5000},
        }
        denied = api_url("/projects/42/issues/7/notes")
        empty = api_url("/projects/42/merge_requests/8/closes_issues")

        def request(url, _):
            if url == denied:
                return {"requested_url": url, "http_status": 401, "error": "Unauthorized"}, None
            return {"requested_url": url, "http_status": 200, "next_url": None}, []

        with TemporaryDirectory(dir=ROOT / "tests") as temporary:
            collector = Collector(Path(temporary), config, b"fixture", request=request)
            outcomes = collector.batches("test", "data/raw/test", [denied, empty], lambda _, rows: (rows, {}))
            self.assertEqual(outcomes[denied][0]["state"], "failed")
            self.assertEqual(outcomes[empty][0]["record_count"], 0)
            self.assertEqual(len(list((Path(temporary) / "data/raw/test").glob("*.jsonl"))), 1)

    def test_only_explicit_product_links_are_used(self):
        item = {"iid": 5, "description": (
            "https://gitlab.com/gitlab-org/gitlab/-/issues/99 "
            "https://gitlab.com/gitlab-org/gitlab/-/merge_requests/22 "
            "https://example.com/gitlab-org/gitlab/-/issues/900 #100"
        )}
        self.assertEqual([(kind, iid) for _, kind, iid, _ in references([item])],
                         [("issues", 99), ("merge_requests", 22)])

    def test_repository_tree_path_is_a_query_parameter(self):
        self.assertEqual(api_url("/projects/42/repository/tree", path="doc/development"),
                         "https://gitlab.com/api/v4/projects/42/repository/tree?path=doc%2Fdevelopment")


if __name__ == "__main__":
    unittest.main()

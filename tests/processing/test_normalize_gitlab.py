import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "processing"))

from normalize_gitlab import explicit_relationships, key_for, linked_contributors, page_url, utc
from profile_gitlab import field_rates, plan_chunks
from text_cleaning import EMAIL, PHONE_URI, headings_and_links, markdown, scrub


class NormalizationTests(unittest.TestCase):
    def test_redacts_patterns_and_strips_link_parameters(self):
        synthetic = "glpat-" + "A" * 25
        source = (
            f"private_token={synthetic}\n"
            "Write to maintainer@example.test.\n"
            "https://user:password@example.test/file?X-Goog-Signature=placeholder#pane\n"
            "[Relative](/docs/list?token=placeholder)\n"
            "[Call](tel:+12025550148)\n"
            "-----BEGIN PRIVATE KEY-----\nplaceholder\n-----END PRIVATE KEY-----"
        )
        counts = Counter()
        cleaned = scrub(source, counts)
        for removed in (synthetic, "maintainer@example.test", "X-Goog-Signature", "user:password", "token=placeholder"):
            self.assertNotIn(removed, cleaned)
        self.assertEqual(counts["credential_token"], 1)
        self.assertEqual(counts["private_key"], 1)
        self.assertEqual(counts["signed_or_sensitive_url_query"], 2)
        self.assertIn("https://example.test/file", cleaned)
        self.assertIn("[Relative](/docs/list)", cleaned)
        self.assertIsNone(EMAIL.search(cleaned))
        self.assertIsNone(PHONE_URI.search(cleaned))
        self.assertEqual(counts["phone_uri"], 1)

    def test_markdown_structure_and_unsafe_yaml_fallback(self):
        front, status, body = markdown(
            "---\ntitle: Pager rotation\nlang: en\n---\n<!-- private draft comment -->\n"
            "# Support\n### On call\n~~~text\n# fenced example\n~~~\n[Issue](https://gitlab.com/project/-/issues/4)",
            Counter(),
        )
        self.assertEqual(status, "parsed")
        self.assertEqual(front["title"], "Pager rotation")
        headings, links = headings_and_links(body)
        self.assertEqual([row["path"] for row in headings], [["Support"], ["Support", "On call"]])
        self.assertEqual(links, ["https://gitlab.com/project/-/issues/4"])
        self.assertNotIn("private draft", body)
        invalid, status, body = markdown("---\ntitle: !unknown example\n---\n# Public page", Counter())
        self.assertEqual((invalid, status, body), ({}, "invalid", "# Public page"))

    def test_url_and_timestamp_scope(self):
        self.assertEqual(page_url("handbook", "content/handbook/engineering/_index.md", {}),
                         "https://handbook.gitlab.com/handbook/engineering/")
        self.assertEqual(page_url("product_docs", "doc/user/project/repository/_index.md", {}),
                         "https://docs.gitlab.com/user/project/repository/")
        self.assertEqual(utc("2026-12-09T18:00:00+05:30"), "2026-12-09T12:30:00Z")
        self.assertIsNone(utc("2026-12-09"))

    def test_roles_are_explicit_and_deduplicated(self):
        item = {"source_key": "gitlab:1:issue:12", "raw_ref": {"file": "raw/test.jsonl", "line": 2}}
        user = {"id": 9, "username": "public-user", "email": "omit@example.test"}
        values = list(linked_contributors(item, {"author": user, "assignees": [user], "assignee": user}))
        self.assertEqual([row["role"] for _, row in values], ["author", "assignee"])
        self.assertNotIn("email", values[0][0])

    def test_verified_missing_relationship_keeps_null_target(self):
        origin = key_for(7444821, "issue", 5)
        evidence_url = "https://gitlab.com/gitlab-org/gitlab/-/issues/12"
        rows = explicit_relationships(
            {origin: {"kind": "incident", "source_url": "https://gitlab.com/example",
                      "canonical_url": "https://gitlab.com/example", "raw_ref": {"file": "raw/test.jsonl", "line": 2}}},
            {5: "See " + evidence_url},
            [{"production_iid": 5, "product_type": "issues", "product_iid": 12, "public_url": evidence_url}],
        )
        self.assertIsNone(rows[0]["to_key"])
        self.assertEqual(rows[0]["target_source_key"], "gitlab:278964:issue:12")
        self.assertEqual(rows[0]["description_line"], 1)

    def test_null_empty_and_chunk_limits_are_distinct(self):
        self.assertEqual(field_rates([{"body": None}, {"body": ""}, {"body": "ok"}], "body")["null"], 1)
        self.assertEqual(field_rates([{"body": None}, {"body": ""}, {"body": "ok"}], "body")["empty"], 1)
        self.assertEqual([plan_chunks(n) for n in (0, 512, 513, 960, 961)], [0, 1, 2, 2, 3])


if __name__ == "__main__":
    unittest.main()

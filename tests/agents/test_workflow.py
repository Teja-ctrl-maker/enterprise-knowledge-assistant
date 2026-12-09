import json
import subprocess
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from src.agents.contracts import AgentResult, Finding, Task, UserRequest, validate_result
from src.agents.server import WorkspaceServer
from src.agents.workflow import Execution, Workflow, plan_layers
from src.database.load_gitlab import connection
from src.retrieval.hybrid import fuse, retrieve, semantic_keys


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = Workflow()

    def run_workflow(self, question, **settings):
        return self.workflow.execute(UserRequest(question, **settings))

    def test_execution_plan_rejects_cycles_and_unknown_tools(self):
        with self.assertRaises(ValueError):
            plan_layers([Task("search", "start", ("summary",)), Task("summary", "finish", ("search",))])
        ctx = Execution(self.workflow.drafts, [Task("search", "read")])
        with self.assertRaises(ValueError):
            ctx.use("search", "draft", {}, False)
        with self.assertRaises(ValueError):
            UserRequest("Find records", project=999)

    def test_claim_validator_rejects_invented_or_unregistered_evidence(self):
        result = AgentResult("summary", findings=[Finding("A claim lacking evidence", ("fake",))])
        with self.assertRaises(ValueError):
            validate_result(result, "summary", {})
        with self.assertRaises(ValueError):
            validate_result(result, "summary", {"fake": {"text": "different excerpt"}})

    def test_compound_incident_reuses_scoped_evidence(self):
        response = self.run_workflow("Investigate Secrets Manager outage #23353 and identify contributors.")
        self.assertEqual(response["status"], "complete")
        self.assertEqual([a["agent"] for a in response["agents"]], ["search", "summary", "expert"])
        self.assertEqual([t["tool"] for t in response["trace"]].count("retrieve"), 1)
        self.assertTrue(response["evidence"])
        self.assertTrue(response["agents"][2]["details"]["candidates"])
        self.assertTrue(response["agents"][0]["details"]["relationships"])
        self.assertTrue(all(edge.get("depth", 0) <= 2 for edge in response["agents"][0]["details"]["relationships"]))
        for fact in response["agents"][1]["findings"]:
            self.assertTrue(set(fact["evidence"]).issubset(response["evidence"]))

    def test_summary_preserves_reported_and_computed_duration(self):
        result = self.run_workflow("Summarize incident #21208 and tell me how long it lasted.")
        summary = result["agents"][1]
        self.assertTrue(summary["details"]["conflicting_duration"])
        claim = next(f for f in summary["findings"] if f["kind"] == "derived")
        self.assertIn("4 h 53 min", claim["text"])
        self.assertIn("5 h 14 min", claim["text"])

    def test_dates_are_applied_to_scoped_incident_counts(self):
        result = self.run_workflow("Count production incidents from 2025-01-01 until 2026-01-01")
        details = result["agents"][0]["details"]
        self.assertEqual(details["total"], 202)
        self.assertEqual(details["severity"]["CRITICAL"], 9)
        excluded = self.run_workflow("Count production incidents", kinds=("product_docs",))
        self.assertEqual(excluded["agents"][0]["details"]["total"], 0)

    def test_policy_fails_safely_without_authorized_handbook(self):
        r = self.run_workflow("Can I share the handbook externally?", workflow="compliance", kinds=("issue",))
        self.assertEqual(r["agents"][0]["details"]["verdict"], "insufficient_evidence")
        self.assertFalse(r["evidence"])
        self.assertFalse(r["trace"])

    def test_draft_requires_exact_approval_and_prevents_duplicate_receipts(self):
        result = self.run_workflow("Create a follow-up issue for incident #23353", project=7444821)
        agent = result["agents"][-1]
        preview = agent["details"]
        self.assertEqual(agent["status"], "blocked")
        self.assertEqual(preview["external_execution"], "disabled")
        with self.assertRaises(ValueError):
            self.workflow.drafts.approve(preview["action_id"], "changed")
        receipt = Workflow().drafts.approve(preview["action_id"], preview["payload_sha256"])
        self.assertEqual(receipt, self.workflow.drafts.approve(preview["action_id"], preview["payload_sha256"]))
        self.assertEqual(receipt["status"], "approved_for_local_use")
        self.assertEqual(receipt["external_execution"], "disabled")

    def test_draft_database_role_cannot_read_or_write_knowledge(self):
        dsn, env = connection("workflow_runtime")
        sql = ("SELECT has_schema_privilege(current_user,'enterprise','USAGE'),"
               " has_table_privilege(current_user,(SELECT oid FROM pg_class "
               "WHERE relnamespace='enterprise'::regnamespace AND relname='knowledge_items'),"
               " 'SELECT,INSERT,UPDATE,DELETE'),"
               " has_table_privilege(current_user,'workflow.drafts','SELECT,INSERT,UPDATE,DELETE'),"
               " has_function_privilege(current_user,'workflow.approve_draft(uuid,text)','EXECUTE')")
        output = subprocess.check_output(["psql", "-X", "-w", "-qAt", "-d", dsn, "-c", sql],
                                         env=env, text=True).strip()
        self.assertEqual(output, "f|f|f|t")

    def test_exact_reference_scope_precedes_scoring_and_protects_returned_evidence(self):
        r = self.run_workflow("Look up incident #23353", kinds=("product_docs",))
        self.assertEqual(r["agents"][0]["details"]["retrieval_status"], "no_evidence")
        self.assertFalse(r["evidence"])
        r = self.run_workflow("Look up incident #23353", excluded=("gitlab:7444821:issue:23353",))
        self.assertFalse(r["evidence"])

    def test_semantic_and_hybrid_read_the_pinned_index_without_scope_leaks(self):
        self.assertEqual(fuse(["a", "b"], ["b", "c"])[0], "b")
        key = "gitlab:278964:issue:607703"
        q = "Lazy loading an OpenBao namespace on first use"
        full = semantic_keys(q, kinds=("issue",))
        self.assertIn(key, full)
        self.assertNotIn(key, semantic_keys(q, kinds=("issue",), excluded=(key,)))
        response = retrieve(q, strategy="hybrid", kinds=("issue",), excluded=(key,))
        self.assertTrue(response["results"])
        self.assertNotIn(key, json.dumps(response))
        self.assertTrue(all(item["kind"] == "issue" for item in response["results"]))

    def test_loopback_api_runs_workflow_and_enforces_origin(self):
        with WorkspaceServer(0) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base, timeout=8) as response:
                    self.assertIn(b"Search and investigate GitLab", response.read())
                payload = json.dumps({"question": "Count incidents by severity"}).encode()
                headers = {"Content-Type": "application/json", "Origin": "https://outside.example"}
                with self.assertRaises(HTTPError) as denied:
                    urlopen(Request(f"{base}/api/run", data=payload, headers=headers), timeout=10)
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                headers["Origin"] = base
                with urlopen(Request(f"{base}/api/run", data=payload, headers=headers), timeout=10) as response:
                    self.assertEqual(json.load(response)["agents"][0]["details"]["total"], 225)
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()

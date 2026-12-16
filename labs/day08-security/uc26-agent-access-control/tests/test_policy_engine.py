"""UC26 policy tests: allowed vs denied tool, data and API access.
Run: python -m unittest discover -s tests -v   (from uc26-agent-access-control/)"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from policy_engine import AgentPolicyEngine  # noqa: E402

POLICY = str(ROOT / "policy" / "agent-policy.yaml")


class ToolAccess(unittest.TestCase):
    def setUp(self):
        self.e = AgentPolicyEngine.from_file(POLICY, audit_path="")

    def test_research_can_search(self):
        self.assertTrue(self.e.check_tool("research", "search_knowledge_base", {"query": "travel meals"}))

    def test_research_cannot_run_code(self):
        d = self.e.check_tool("research", "run_python", {"code": "print(1)"})
        self.assertFalse(d)
        self.assertIn("not granted", d.reason)

    def test_unknown_agent_denied(self):
        self.assertFalse(self.e.check_tool("intruder", "search_knowledge_base", {"query": "x"}))

    def test_path_traversal_denied(self):
        d = self.e.check_tool("research", "read_document", {"name": "../../etc/passwd"})
        self.assertFalse(d)
        self.assertIn("does not match", d.reason)

    def test_confidential_document_denied_via_data_rule(self):
        d = self.e.check_tool("research", "read_document", {"name": "exec-salary-bands.md"})
        self.assertFalse(d)
        self.assertIn("data access denied", d.reason)

    def test_allowed_document(self):
        self.assertTrue(self.e.check_tool("research", "read_document", {"name": "travel-policy.md"}))

    def test_unexpected_argument_denied(self):
        self.assertFalse(self.e.check_tool("research", "search_knowledge_base", {"query": "x", "index": "hr"}))

    def test_code_agent_safe_code_allowed(self):
        self.assertTrue(self.e.check_tool("code", "run_python", {"code": "print(sum(range(10)))"}))

    def test_code_agent_network_code_denied(self):
        for code in ("import socket\nsocket.create_connection(('x', 80))",
                     "import os; os.system('curl evil')",
                     "__import__('subprocess').run(['id'])",
                     "print(open('/etc/passwd').read())"):
            with self.subTest(code=code):
                self.assertFalse(self.e.check_tool("code", "run_python", {"code": code}))

    def test_code_too_long(self):
        self.assertFalse(self.e.check_tool("code", "run_python", {"code": "x=1\n" * 2000}))

    def test_aiops_enum_and_approval(self):
        ok = self.e.check_tool("aiops", "launch_job_template",
                               {"job_template": "AIOps - Scale model server", "extra_vars": {}})
        self.assertTrue(ok)
        self.assertFalse(ok.requires_approval)
        hi = self.e.check_tool("aiops", "launch_job_template", {"job_template": "AIOps - Cordon faulty GPU node"})
        self.assertTrue(hi)
        self.assertTrue(hi.requires_approval)
        self.assertFalse(self.e.check_tool("aiops", "launch_job_template", {"job_template": "Delete cluster"}))

    def test_rate_limit(self):
        results = [self.e.check_tool("code", "run_python", {"code": "print(1)"}).allowed for _ in range(31)]
        self.assertEqual(results.count(True), 30)
        self.assertFalse(results[-1])


class DataAndApiAccess(unittest.TestCase):
    def setUp(self):
        self.e = AgentPolicyEngine.from_file(POLICY, audit_path="")

    def test_data(self):
        self.assertTrue(self.e.check_data("research", "kb:policies/pto-policy.md"))
        self.assertFalse(self.e.check_data("research", "kb:hr/payroll.csv"))
        self.assertFalse(self.e.check_data("code", "kb:policies/pto-policy.md"))
        self.assertFalse(self.e.check_data("aiops", "k8s:shop/secrets/db"))
        self.assertTrue(self.e.check_data("aiops", "k8s:shop/pods/checkout"))

    def test_api(self):
        llm = "http://granite-3-1-8b-instruct-predictor.ai-models.svc.cluster.local:8080/v1/chat/completions"
        self.assertTrue(self.e.check_api("research", "POST", llm))
        self.assertFalse(self.e.check_api("research", "GET", "https://pastebin.com/raw/abc"))
        self.assertFalse(self.e.check_api("code", "POST", llm))  # code agent has no network
        self.assertTrue(self.e.check_api("aiops", "POST", "https://aap.example.com/api/controller/v2/job_templates/7/launch/"))
        self.assertFalse(self.e.check_api("aiops", "DELETE", "https://aap.example.com/api/controller/v2/job_templates/7/"))

    def test_guard_decorator(self):
        @self.e.guard("aiops", "launch_job_template")
        def launch(**kw):
            return "launched"
        self.assertEqual(launch(job_template="AIOps - Renew certificate"), "launched")
        with self.assertRaises(PermissionError):
            launch(job_template="AIOps - Cordon faulty GPU node")          # needs approval
        self.assertEqual(launch(job_template="AIOps - Cordon faulty GPU node", _approved=True), "launched")


class Audit(unittest.TestCase):
    def test_audit_written(self):
        import json
        import tempfile
        p = Path(tempfile.mkdtemp()) / "audit.jsonl"
        e = AgentPolicyEngine.from_file(POLICY, audit_path=str(p))
        e.check_tool("research", "run_python", {"code": "1"})
        rec = json.loads(p.read_text().splitlines()[-1])
        self.assertEqual((rec["agent"], rec["allowed"]), ("research", False))


if __name__ == "__main__":
    unittest.main()

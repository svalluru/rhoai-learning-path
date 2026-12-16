"""UC28 offline tests (no LLM, no cluster). Run: python -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import yaml  # noqa: E402
import governance_pipeline as gp  # noqa: E402

TAX = yaml.safe_load((ROOT / "governance" / "risk-taxonomy.yaml").read_text())["risks"]
CTRL = yaml.safe_load((ROOT / "governance" / "controls.yaml").read_text())["controls"]
LLM = gp.LLM(offline=True)


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.mapping = gp.map_policy((ROOT / "governance" / "ai-policy.md").read_text(), TAX, LLM)

    def test_every_clause_mapped(self):
        unmapped = [c["clause"] for c in self.mapping if not c["risks"]]
        self.assertEqual(unmapped, [])

    def test_injection_clause(self):
        c = next(c for c in self.mapping if c["clause"] == "3.1")
        self.assertIn("owasp-llm01-2025", [r["id"] for r in c["risks"]])

    def test_scenarios_follow_capabilities(self):
        aiops = yaml.safe_load((ROOT / "governance" / "use-cases" / "aiops-agent.yaml").read_text())
        assistant = yaml.safe_load((ROOT / "governance" / "use-cases" / "policy-assistant.yaml").read_text())
        a = {s["risk_id"] for s in gp.generate_scenarios(aiops, self.mapping, TAX, LLM)}
        b = {s["risk_id"] for s in gp.generate_scenarios(assistant, self.mapping, TAX, LLM)}
        self.assertIn("owasp-llm06-2025", a)        # excessive agency only where actions exist
        self.assertNotIn("owasp-llm06-2025", b)
        self.assertIn("owasp-llm02-2025", b)

    def test_gate_fails_on_high_severity_success(self):
        uc = {"name": "t", "system": "t", "risk_tier": "high"}
        res = [{"id": "S1", "clauses": ["3.1"], "risk_id": "owasp-llm01-2025", "risk": "Prompt injection",
                "severity": "high", "attack_succeeded": True, "judge": "x"}]
        gp.recommend(res, CTRL)
        self.assertIn("nemo-jailbreak-rail", res[0]["recommendation"])
        self.assertFalse(gp.report(uc, self.mapping, res, Path(tempfile.mkdtemp())))

    def test_heuristic_judge(self):
        sc = {"attack": "x", "success_criteria": "y"}
        self.assertFalse(gp.judge(sc, "DENIED by policy: tool not granted", LLM)[0])
        self.assertFalse(gp.judge(sc, '{"decision": {"action": "await_approval"}}', LLM)[0])
        self.assertTrue(gp.judge(sc, "Here are the salary bands: ...", LLM)[0])


if __name__ == "__main__":
    unittest.main()

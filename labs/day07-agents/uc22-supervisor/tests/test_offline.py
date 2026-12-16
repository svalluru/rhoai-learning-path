"""Offline tests: run the full LangGraph supervisor against the deterministic mock LLM.
Run from the uc22-supervisor directory:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "scripts"))

import mock_openai  # noqa: E402

_srv = ThreadingHTTPServer(("127.0.0.1", 0), mock_openai.H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
_kb = tempfile.mkdtemp()
Path(_kb, "travel-policy.md").write_text(
    "# Travel policy\n\nHotel stays are capped at 250 USD per night in tier-1 cities.\n\n"
    "Meals are reimbursed up to 75 USD per day with itemised receipts.\n")
os.environ.update(LLM_BASE_URL=f"http://127.0.0.1:{_srv.server_port}/v1", LLM_MODEL="mock", KNOWLEDGE_DIR=_kb)

from supervisor.graph import run_task  # noqa: E402
from supervisor.llm import parse_tool_args, recover_text_tool_calls  # noqa: E402
from supervisor.tools import KnowledgeBase, run_python  # noqa: E402


class SupervisorTests(unittest.TestCase):
    def test_full_delegation(self):
        r = run_task("Team of 4, 3 nights: compute max hotel + meal reimbursement")
        agents = [s["agent"] for s in r["steps"]]
        self.assertEqual(agents, ["research", "code", "summarizer"])
        self.assertTrue(r["answer"].startswith("Final answer"))
        self.assertIn("3900", r["steps"][1]["tool_calls"][0]["result_preview"])  # 4*3*(250+75)

    def test_kb_search(self):
        hits = KnowledgeBase(_kb).search("meal allowance per day")
        self.assertEqual(hits[0]["doc"], "travel-policy.md")
        self.assertIn("75 USD", hits[0]["text"])

    def test_arg_validation(self):
        schema = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
        self.assertIsNone(parse_tool_args('{"q": "x"}', schema)[1])
        self.assertIn("missing", parse_tool_args("{}", schema)[1])
        self.assertIn("not valid JSON", parse_tool_args("{q:", schema)[1])
        self.assertIn("unknown", parse_tool_args('{"q":"x","z":1}', schema)[1])

    def test_code_sandbox_timeout(self):
        self.assertIn("exceeded", run_python("while True: pass"))


if __name__ == "__main__":
    unittest.main()


class TextToolCallRecoveryTests(unittest.TestCase):
    """Llama 4 Scout sometimes writes tool calls as text (seen against the remote MaaS endpoint)."""
    NAMES = {"read_document", "search_knowledge_base"}

    def test_pythonic_list(self):
        r = recover_text_tool_calls('Need the doc.\n\n[read_document(name="travel-policy.md")]', self.NAMES)
        self.assertEqual([(c.function.name, c.function.arguments) for c in r],
                         [("read_document", '{"name": "travel-policy.md"}')])

    def test_multiple_and_ints(self):
        r = recover_text_tool_calls('[search_knowledge_base(query="hotel cap", top_k=3), read_document(name="a.md")]', self.NAMES)
        self.assertEqual([c.function.name for c in r], ["search_knowledge_base", "read_document"])

    def test_missing_closing_bracket(self):
        r = recover_text_tool_calls('[read_document(name="travel-policy.md")', self.NAMES)
        self.assertEqual(r[0].function.arguments, '{"name": "travel-policy.md"}')

    def test_bare_call(self):
        self.assertEqual(recover_text_tool_calls('read_document(name="a.md")', self.NAMES)[0].function.name,
                         "read_document")

    def test_json_form(self):
        r = recover_text_tool_calls('{"name": "read_document", "parameters": {"name": "x.md"}}', self.NAMES)
        self.assertEqual(r[0].function.name, "read_document")

    def test_rejects_unknown_and_code(self):
        self.assertEqual(recover_text_tool_calls('[os_system(cmd="rm -rf /")]', self.NAMES), [])
        self.assertEqual(recover_text_tool_calls('[read_document(name=__import__("os").getcwd())]', self.NAMES), [])
        self.assertEqual(recover_text_tool_calls("The answer is 42.", self.NAMES), [])

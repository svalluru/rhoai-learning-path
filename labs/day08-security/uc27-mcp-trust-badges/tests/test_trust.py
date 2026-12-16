"""UC27 tests: policy evaluation, agent guard, and live read-only badge detection against the
sample MCP server (started twice: read-only and with ENABLE_WRITE_TOOLS=true).
Run from uc27-mcp-trust-badges/:  python -m unittest discover -s tests -v   (needs mcp<2, uvicorn)"""
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import yaml  # noqa: E402
from mcp_guard import MCPGuard, UntrustedMCPServer  # noqa: E402
from verify_mcp_trust import check_tls, check_tools, evaluate  # noqa: E402

POLICY = yaml.safe_load((ROOT / "policy" / "trust-policy.yaml").read_text())
ALL4 = ["verified_source", "secure_endpoint", "sast", "read_only_tools"]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Evaluation(unittest.TestCase):
    def test_all_badges_allowed_everywhere(self):
        d = evaluate({"badges": ALL4, "tools": [{"name": "a"}], "tools_reviewed": ["a"]}, POLICY)
        self.assertTrue(all(v["allowed"] for v in d.values()))

    def test_partner_two_badges(self):  # e.g. Terraform: staging/dev only after review
        d = evaluate({"badges": ALL4[:2], "tools_reviewed": []}, POLICY)
        self.assertFalse(d["production"]["allowed"])
        self.assertTrue(d["staging"]["allowed"])

    def test_two_badges_without_review(self):
        d = evaluate({"badges": ALL4[:2]}, POLICY)
        self.assertFalse(d["staging"]["allowed"])
        self.assertIn("tool list not reviewed", d["staging"]["reasons"])

    def test_three_badges_no_read_only_blocks_production(self):  # e.g. Lightspeed/Insights server
        d = evaluate({"badges": ALL4[:3], "tools_reviewed": []}, POLICY)
        self.assertFalse(d["production"]["allowed"])
        self.assertIn("read_only_tools", str(d["production"]["reasons"]))

    def test_new_unreviewed_tool_blocks_staging(self):
        d = evaluate({"badges": ALL4[:2], "tools": [{"name": "a"}, {"name": "drop_db"}], "tools_reviewed": ["a"]}, POLICY)
        self.assertFalse(d["staging"]["allowed"])


    def test_read_only_server_exempt_from_review(self):
        d = evaluate({"badges": ["verified_source", "secure_endpoint", "read_only_tools"]}, POLICY)
        self.assertTrue(d["staging"]["allowed"])
        self.assertFalse(d["production"]["allowed"])


class Guard(unittest.TestCase):
    AL = {"production": [{"name": "policy-docs", "url": "https://p:8443/mcp", "tools": ["get_policy"]}],
          "staging": []}

    def test_guard(self):
        g = MCPGuard(self.AL, "production")
        self.assertTrue(g.assert_trusted("policy-docs", "https://p:8443/mcp", "get_policy"))
        with self.assertRaises(UntrustedMCPServer):
            g.assert_trusted("mongodb-mcp-server")
        with self.assertRaises(UntrustedMCPServer):
            g.assert_trusted("policy-docs", "https://evil:8443/mcp")
        with self.assertRaises(UntrustedMCPServer):
            g.assert_trusted("policy-docs", tool="update_policy")
        with self.assertRaises(UntrustedMCPServer):
            MCPGuard(self.AL, "staging").assert_trusted("policy-docs")


class LiveServer(unittest.TestCase):
    procs = []

    @classmethod
    def start(cls, write: bool) -> str:
        port = free_port()
        kb = ROOT.parents[2] / "data" / "policies"
        env = {**os.environ, "PORT": str(port), "KNOWLEDGE_DIR": str(kb), "ENABLE_WRITE_TOOLS": str(write).lower()}
        p = subprocess.Popen([sys.executable, str(ROOT / "mcp-server" / "server.py")], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.procs.append(p)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.2)
        return f"http://127.0.0.1:{port}/mcp"

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()

    def test_read_only_server_earns_badge(self):
        ok, detail, tools = check_tools(self.start(False), None)
        self.assertTrue(ok, detail)
        self.assertEqual({t["name"] for t in tools}, {"list_policies", "get_policy", "search_policies"})

    def test_write_tool_loses_badge(self):
        ok, detail, _ = check_tools(self.start(True), None)
        self.assertFalse(ok)
        self.assertIn("update_policy", detail)

    def test_plain_http_is_not_secure_endpoint(self):
        self.assertFalse(check_tls("http://127.0.0.1:1/mcp", None)[0])


if __name__ == "__main__":
    unittest.main()

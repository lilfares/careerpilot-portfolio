"""Offline smoke tests; no Gmail, AI API or external search calls."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "HQ2"))
from fastapi.testclient import TestClient
import contacts, gmail_hq, pilot, server, writing

class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.local = patch.object(gmail_hq, "LOCAL", Path(self.temp.name) / "gmail.dpapi")
        self.local.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.local.stop)

    def test_dashboard_and_guard(self):
        c = TestClient(server.app, base_url="http://127.0.0.1:8765")
        self.assertEqual(c.get("/").status_code, 200)
        self.assertIn("CareerPilot", c.get("/").text)
        self.assertEqual(c.get("/api/account").status_code, 403)
        self.assertFalse(c.get("/api/account", headers={"X-HQ": "1"}).json()["account"])

    def test_deduplication(self):
        account = {"email": "candidate@example.com"}
        contacts.record(account, ["Jobs@example.org", "jobs@example.org"], "fixture")
        self.assertTrue(contacts.has(account, "JOBS@example.org"))
        self.assertEqual(contacts.status(account)["count"], 1)
        self.assertFalse(contacts.has({"email": "other@example.com"}, "jobs@example.org"))

    def test_local_model_config(self):
        with patch.dict(os.environ, {"CAREERPILOT_OLLAMA_MODEL": "qwen3.5:2b"}):
            self.assertEqual(writing.local_model(), "qwen3.5:2b")

    def test_draft_without_model(self):
        item = pilot.Opportunity(company="Example Company", role="Database Analyst",
                                 to="jobs@example.org", evidence="SQL and reporting")
        profile = "I'm Alex Candidate. I built a SQL reporting project."
        out = writing.draft(item, profile, "")
        self.assertEqual(out["to"], "jobs@example.org")
        self.assertIn("Example Company", out["subject"])
        self.assertIn("SQL", out["body"])
        self.assertEqual(out["method"], "Local ranking")

if __name__ == "__main__":
    unittest.main()

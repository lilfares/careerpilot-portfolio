"""Offline regressions for the public version. No real accounts or web requests."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "HQ2"))
import discovery
import employers
import gmail_hq
import pilot
import research


class SearchTests(unittest.TestCase):
    def test_broad_queries_use_directory(self):
        for query in ("companies in riyadh", "شركات في الرياض", "Riyadh companies"):
            with self.subTest(query=query):
                sources, saved = employers.seeds(query, set())
                self.assertTrue(sources)
                self.assertFalse(saved)
                self.assertEqual(sources[0]["snippet"], "Riyadh")
                self.assertTrue(any("software" in q for q in employers.queries(query)))

    def test_previously_contacted_company_is_excluded(self):
        sites, _ = employers.seeds("companies in riyadh", set())
        host = employers.domain(sites[0]["url"])
        sources, _ = employers.seeds("companies in riyadh", {"jobs@" + host})
        self.assertNotIn(host, [employers.domain(s["url"]) for s in sources])

    def test_directory_works_without_search_provider(self):
        req = discovery.Search(mode="companies", query="companies in riyadh",
                               goal=20, profile="SQL")
        items = [{"title": "Example", "url": "https://company.example/careers",
                  "snippet": "Riyadh"}]
        html = ("<title>Careers</title>Riyadh office. Software development. "
                "Send your CV to jobs@company.example.")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(gmail_hq, "LOCAL", Path(tmp) / "gmail.dpapi"), \
                patch.object(discovery, "sessions", {}), \
                patch.object(discovery, "active", None), \
                patch.object(employers, "seeds", return_value=(items, [])), \
                patch.object(pilot, "page", return_value=html), \
                patch.object(research, "search", side_effect=research.NoMatches("No results")) as search:
            employers.cache.clear()
            self.addCleanup(employers.cache.clear)
            # Intercept only discovery's coordinator. Leave the executor's workers intact.
            class Coordinator:
                def __init__(self, target, args, daemon):
                    self.target, self.args = target, args
                def start(self):
                    self.target(*self.args)
            with patch.object(discovery, "threading", type("Threads", (), {
                    "Thread": Coordinator, "Event": discovery.threading.Event})):
                result = discovery.start(req)
            self.assertFalse(result["running"])
            self.assertEqual(result["rows"][0]["to"], "jobs@company.example")
            self.assertIn("Employer directory", result["providers"])
            self.assertEqual(search.call_count, 9)

    def test_footer_is_not_a_recruitment_instruction(self):
        page = pilot.Listing()
        text = "Upload your CV. Contact us. Mail us info@company.example"
        page.feed(text)
        found, _ = employers.published("https://company.example/careers", page, text)
        self.assertEqual(found["info@company.example"][0], 2)

    def test_old_job_list_is_filtered_before_fetch(self):
        req = discovery.Search(mode="jobs", query="software engineer", profile="Python")
        listing = {"title": "Software Engineer Jobs in Riyadh - April 2022",
                   "url": "https://board.example/jobs-in-riyadh", "snippet": "Riyadh"}
        with patch.object(pilot, "page") as fetch:
            self.assertEqual(discovery.inspect(listing, req, set()), ([], "filtered", None))
            fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Offline regressions for the public version. No real accounts or web requests."""
import sys
import tempfile
import unittest
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "HQ2"))
import discovery
import employers
import gmail_hq
import pilot
import research
import search_plan,partner_directory,mail_dns,search_cache,settings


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
                               goal=1, profile="SQL")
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
                patch.object(mail_dns, "status", return_value="mx"), \
                patch.object(search_plan, "plan", return_value=[]), \
                patch.object(partner_directory, "discover", return_value=[]), \
                patch.object(research, "search", side_effect=research.NoMatches("No results")):
            employers.cache.clear()
            self.addCleanup(employers.cache.clear)
            discovery.start(req)
            deadline=time.monotonic()+5
            while discovery.state("companies")["running"] and time.monotonic()<deadline:
                time.sleep(.02)
            result=discovery.state("companies")
            self.assertFalse(result["running"])
            self.assertEqual(result["rows"][0]["to"], "jobs@company.example")
            self.assertIn("Employer directory", result["providers"])

    def test_cache_does_not_repeat_provider_call(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(search_cache,"path",return_value=Path(tmp)/"cache.sqlite3"), patch.object(research,"_search",return_value=("Mock",[{"url":"https://example.com/","title":"Example","snippet":"Public"}])) as provider:
            research.search("public example query",3)
            result=research.search("public example query",3)
            self.assertEqual(provider.call_count,1)
            self.assertEqual(result[0],"Cached Mock")

    def test_quota_saver_disables_tavily_fallback(self):
        with patch.object(research,"ddgs_python",return_value=None), patch.object(research,"html_search",return_value=[]), patch.object(research,"serper",return_value=[]), patch.object(research,"tavily",side_effect=AssertionError("Unexpected Tavily call")):
            with self.assertRaises(research.NoMatches):
                research._search("public example",3,prefer_tavily=False,allow_tavily=False)

    def test_serper_adapter(self):
        class Response:
            status_code=200
            def raise_for_status(self):pass
            def json(self):return {"organic":[{"title":"Example","link":"https://example.com/careers","snippet":"Saudi Arabia"}]}
        with patch.object(settings,"serper_key",return_value="fictional-test-key"), patch.object(settings,"reserve_serper",return_value=True), patch("httpx.Client.post",return_value=Response()) as post:
            self.assertEqual(research.serper("Riyadh companies",3,False)[0]["url"],"https://example.com/careers")
            self.assertEqual(post.call_args.kwargs["json"]["gl"],"sa")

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

import unittest
from datetime import timezone

from kvak_common.models import SUPPORTED_ATS, Company
from scan_worker.adapters import ADAPTERS, get_adapter
from scan_worker.adapters.ashby import AshbyAdapter
from scan_worker.adapters.base import AdapterError, NotFound, PermanentAdapterError, guess_work_mode, parse_dt
from scan_worker.adapters.greenhouse import EU_HOST, GLOBAL_HOST, GreenhouseAdapter
from scan_worker.adapters.lever import LeverAdapter

from helpers import load_fixture


def company(ats, region="global", token="acme"):
    return Company(1, "Acme", ats, region, token)


class GreenhouseTest(unittest.TestCase):
    def setUp(self):
        self.adapter = GreenhouseAdapter()
        self.vacancies = self.adapter.parse(load_fixture("greenhouse_board.json"))

    def test_malformed_items_are_skipped(self):
        self.assertEqual([v.external_id for v in self.vacancies], ["7001", "7002", "7003"])

    def test_fields(self):
        v = self.vacancies[0]
        self.assertEqual(v.title, "Senior Frontend Engineer (Angular)")
        self.assertEqual(v.location, "Limassol, Cyprus (Hybrid)")
        self.assertEqual(v.work_mode, "hybrid")
        self.assertEqual(v.department, "Engineering")
        self.assertEqual(v.url, "https://job-boards.greenhouse.io/acme/jobs/7001")

    def test_description_is_clean_text(self):
        d = self.vacancies[0].description
        self.assertIn("- 5+ years of Angular", d)
        self.assertIn("- TypeScript & RxJS", d)
        self.assertIn("Nice to have: Docker", d)
        self.assertNotIn("<", d)
        self.assertNotIn("&lt;", d)

    def test_posted_at_prefers_first_published_and_is_aware(self):
        dt = self.vacancies[0].posted_at
        self.assertEqual(dt.year, 2026)
        self.assertEqual(dt.day, 1)           # first_published, not updated_at
        self.assertIsNotNone(dt.tzinfo)

    def test_remote_detected_and_missing_values(self):
        self.assertEqual(self.vacancies[1].work_mode, "remote")
        self.assertIsNone(self.vacancies[1].department)
        self.assertIsNone(self.vacancies[2].location)
        self.assertIsNone(self.vacancies[2].description)        # empty content -> None
        self.assertEqual(self.vacancies[2].department, "Operations")   # first department wins

    def test_unexpected_payload_raises(self):
        for bad in ({}, {"jobs": "x"}, [], None):
            with self.assertRaises(AdapterError):
                self.adapter.parse(bad)

    def test_empty_board_is_valid(self):
        self.assertEqual(self.adapter.parse({"jobs": []}), [])

    def test_candidate_urls_region_order(self):
        glob = self.adapter.candidate_urls(company("greenhouse", "global"))
        eu = self.adapter.candidate_urls(company("greenhouse", "eu"))
        self.assertTrue(glob[0].startswith(GLOBAL_HOST) and glob[1].startswith(EU_HOST))
        self.assertTrue(eu[0].startswith(EU_HOST) and eu[1].startswith(GLOBAL_HOST))
        self.assertTrue(glob[0].endswith("/v1/boards/acme/jobs?content=true"))


class LeverTest(unittest.TestCase):
    def setUp(self):
        self.adapter = LeverAdapter()
        self.vacancies = self.adapter.parse(load_fixture("lever_postings.json"))

    def test_basic_fields(self):
        self.assertEqual(len(self.vacancies), 2)
        v = self.vacancies[0]
        self.assertEqual((v.external_id, v.title, v.location, v.department),
                         ("aaaa-1111", "Senior DevOps Engineer", "Limassol", "Platform"))
        self.assertEqual(v.work_mode, "hybrid")          # from workplaceType

    def test_description_combines_sections(self):
        d = self.vacancies[0].description
        self.assertIn("Run our Kubernetes platform.", d)
        self.assertIn("Requirements", d)
        self.assertIn("- Kubernetes", d)
        self.assertIn("relocation support", d)

    def test_epoch_millis_and_fallbacks(self):
        self.assertEqual(self.vacancies[0].posted_at.tzinfo, timezone.utc)
        self.assertEqual(self.vacancies[0].posted_at.year, 2025)
        v = self.vacancies[1]
        self.assertEqual(v.work_mode, "remote")                         # 'unspecified' -> guessed from title
        self.assertEqual(v.description, "Test automation with Playwright")  # html description fallback

    def test_not_a_list_raises(self):
        with self.assertRaises(AdapterError):
            self.adapter.parse({"jobs": []})

    def test_eu_region_uses_eu_host_first(self):
        urls = self.adapter.candidate_urls(company("lever", "eu", "xm"))
        self.assertEqual(urls[0], "https://api.eu.lever.co/v0/postings/xm?mode=json")


class AshbyTest(unittest.TestCase):
    def setUp(self):
        self.adapter = AshbyAdapter()
        self.vacancies = self.adapter.parse(load_fixture("ashby_board.json"))

    def test_fields_and_modes(self):
        a, b = self.vacancies
        self.assertEqual((a.title, a.work_mode, a.department), ("Staff Frontend Engineer", "hybrid", "Engineering"))
        self.assertEqual(b.work_mode, "remote")             # isRemote
        self.assertIn("- Python", b.description)            # html fallback
        self.assertEqual(a.posted_at.year, 2026)

    def test_secondary_locations_are_kept(self):
        # Kraken / Payward list Cyprus only among the secondary locations of a remote job
        payload = {"jobs": [{"id": "1", "title": "Rust Engineer", "jobUrl": "https://jobs.ashbyhq.com/Payward/1",
                             "location": "United Kingdom", "workplaceType": "Remote",
                             "secondaryLocations": [{"location": "Ireland"}, {"location": "Cyprus"},
                                                    {"location": "United Kingdom"}, {"bad": 1}]}]}
        v, = self.adapter.parse(payload)
        self.assertEqual(v.location, "United Kingdom; Ireland; Cyprus")

    def test_url(self):
        self.assertEqual(self.adapter.candidate_urls(company("ashby", token="kraken.com")),
                         ["https://api.ashbyhq.com/posting-api/job-board/kraken.com"])


class RegistryAndHelpersTest(unittest.TestCase):
    def test_registry_matches_supported_ats(self):
        self.assertEqual(set(ADAPTERS), set(SUPPORTED_ATS))

    def test_unknown_adapter_is_permanent_error(self):
        with self.assertRaises(PermanentAdapterError):
            get_adapter("workday")

    def test_guess_work_mode(self):
        self.assertEqual(guess_work_mode("Remote - EU"), "remote")
        self.assertEqual(guess_work_mode("Limassol (Hybrid)"), "hybrid")
        self.assertEqual(guess_work_mode("On-site, Nicosia"), "onsite")
        self.assertIsNone(guess_work_mode("Limassol", None))

    def test_parse_dt(self):
        self.assertEqual(parse_dt("2026-11-01T10:00:00Z").hour, 10)
        self.assertIsNotNone(parse_dt("2026-11-01T10:00:00").tzinfo)    # naive -> UTC
        self.assertIsNone(parse_dt("not a date"))
        self.assertIsNone(parse_dt(None))


class FetchTest(unittest.IsolatedAsyncioTestCase):
    """fetch(): only 404 falls through to the next host."""

    class Resp:
        def __init__(self, status, payload=None):
            self.status_code, self._payload = status, payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._payload

    class Client:
        def __init__(self, responses):
            self.responses, self.calls = list(responses), []

        async def get(self, url):
            self.calls.append(url)
            return self.responses.pop(0)

    async def test_404_then_success_on_second_host(self):
        client = self.Client([self.Resp(404), self.Resp(200, {"jobs": []})])
        result = await GreenhouseAdapter().fetch(client, company("greenhouse", "global"))
        self.assertEqual(result, [])
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(client.calls[1].startswith(EU_HOST))

    async def test_404_everywhere_is_permanent_not_found(self):
        client = self.Client([self.Resp(404), self.Resp(404)])
        with self.assertRaises(NotFound):
            await GreenhouseAdapter().fetch(client, company("greenhouse"))

    async def test_server_error_is_raised_without_trying_next_host(self):
        client = self.Client([self.Resp(500)])
        with self.assertRaises(RuntimeError):
            await GreenhouseAdapter().fetch(client, company("greenhouse"))
        self.assertEqual(len(client.calls), 1)


if __name__ == "__main__":
    unittest.main()

import asyncio
import unittest

from kvak_common.models import Company
from scan_worker.adapters import ADAPTERS
from scan_worker.adapters.bamboohr import BambooHRAdapter
from scan_worker.adapters.base import (AdapterError, NotFound, PermanentAdapterError, RateLimited,
                                       host_from_token, join_locations, map_limited, parse_dt, validate_slug)
from scan_worker.adapters.recruitee import RecruiteeAdapter
from scan_worker.adapters.smartrecruiters import SmartRecruitersAdapter
from scan_worker.adapters.teamtailor import TeamtailorAdapter
from scan_worker.adapters.workable import WorkableAdapter

from helpers import MapClient, Resp, load_fixture


def company(ats, token="acme", region="global"):
    return Company(1, "Acme", ats, region, token)


# ------------------------------------------------------------------ shared helpers
class HelpersTest(unittest.TestCase):
    def test_validate_slug(self):
        self.assertEqual(validate_slug("libertex-europe"), "libertex-europe")
        for bad in ("", "a/b", "a b", "../x", "a.b", None, "x" * 100, "-x"):
            with self.assertRaises(PermanentAdapterError, msg=bad):
                validate_slug(bad)

    def test_host_from_token(self):
        self.assertEqual(host_from_token("Acme", "recruitee.com"), "acme.recruitee.com")
        self.assertEqual(host_from_token("Careers.Acme.com", "recruitee.com"), "careers.acme.com")
        for bad in ("evil.com/x", "a@evil.com", "evil.com:8080", "a?b", "a#b", "-a", "a..b", "x.y", "localhost."):
            with self.assertRaises(PermanentAdapterError, msg=bad):
                host_from_token(bad, "recruitee.com")

    def test_custom_domain_can_be_forbidden(self):
        with self.assertRaises(PermanentAdapterError):
            host_from_token("careers.acme.com", "bamboohr.com", allow_custom_domain=False)

    def test_parse_dt_formats(self):
        self.assertEqual(parse_dt("2026-10-28 13:21:58 UTC").hour, 13)       # Recruitee
        self.assertEqual(parse_dt("2026-05-29").day, 29)                       # Workable date only
        self.assertIsNotNone(parse_dt("2026-05-29").tzinfo)

    def test_join_locations_is_deterministic(self):
        self.assertEqual(join_locations(["Nicosia", "Limassol", "Nicosia", "", None]), "Limassol; Nicosia")
        self.assertIsNone(join_locations([None, " "]))

    def test_registry_has_all_new_adapters(self):
        for name in ("workable", "recruitee", "teamtailor", "bamboohr", "smartrecruiters"):
            self.assertIn(name, ADAPTERS)


class MapLimitedTest(unittest.IsolatedAsyncioTestCase):
    async def test_order_and_concurrency_cap(self):
        running = peak = 0

        async def work(i):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            running -= 1
            return i * 2

        result = await map_limited(work, list(range(20)), limit=3)
        self.assertEqual(result, [i * 2 for i in range(20)])
        self.assertLessEqual(peak, 3)

    async def test_error_propagates(self):
        async def boom(i):
            if i == 2:
                raise ValueError("x")
            return i
        with self.assertRaises(ValueError):
            await map_limited(boom, [1, 2, 3], limit=2)


# ------------------------------------------------------------------ Workable
class WorkableTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = WorkableAdapter()
        self.vacancies = self.adapter.parse(load_fixture("workable_widget.json"))

    def test_duplicates_merged_and_locations_stable(self):
        self.assertEqual([v.external_id for v in self.vacancies], ["AAA111", "BBB222"])
        self.assertEqual(self.vacancies[0].location, "Limassol, Cyprus; Nicosia, Cyprus")

    def test_fields(self):
        a, b = self.vacancies
        self.assertEqual((a.title, a.department, a.work_mode), ("Senior Backend Engineer", "Engineering", None))
        self.assertEqual(a.url, "https://apply.workable.com/j/AAA111")
        self.assertEqual(a.posted_at.year, 2026)
        self.assertIn("- PostgreSQL", a.description)
        self.assertIn("5+ years of experience", a.description)       # requirements appended
        self.assertIn("Private health insurance", a.description)     # benefits appended
        self.assertEqual(b.work_mode, "remote")                       # telecommuting
        self.assertEqual(b.location, "Athens, Attica, Greece")        # from locations[]
        self.assertEqual(b.posted_at.month, 11)                       # created_at fallback

    def test_bad_payload(self):
        with self.assertRaises(AdapterError):
            self.adapter.parse({"results": []})

    def test_url_and_token_validation(self):
        self.assertEqual(self.adapter.candidate_urls(company("workable", "libertex-europe")),
                         ["https://apply.workable.com/api/v1/widget/accounts/libertex-europe?details=true"])
        with self.assertRaises(PermanentAdapterError):
            self.adapter.candidate_urls(company("workable", "a/b"))

    async def test_429_is_retryable_and_404_is_permanent(self):
        url = self.adapter.candidate_urls(company("workable"))[0]
        with self.assertRaises(RateLimited):
            await self.adapter.fetch(MapClient({url: Resp(429)}), company("workable"))
        with self.assertRaises(NotFound):
            await self.adapter.fetch(MapClient({url: Resp(404)}), company("workable"))

    async def test_non_json_body_is_an_error(self):
        url = self.adapter.candidate_urls(company("workable"))[0]
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(MapClient({url: Resp(200, not_json=True)}), company("workable"))


# ------------------------------------------------------------------ Recruitee
class RecruiteeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = RecruiteeAdapter()
        self.vacancies = self.adapter.parse(load_fixture("recruitee_offers.json"))

    def test_filtering_and_modes(self):
        self.assertEqual([v.external_id for v in self.vacancies], ["2800490", "2800491", "2800492"])
        self.assertEqual([v.work_mode for v in self.vacancies], ["hybrid", "remote", "onsite"])

    def test_fields(self):
        v = self.vacancies[0]
        self.assertEqual(v.url, "https://careers.acme.com/o/data-scientist-marketing-3")
        self.assertEqual((v.department, v.location), ("Growth", "Amsterdam, Noord-Holland, Netherlands"))
        self.assertIn("Analyse campaigns.", v.description)
        self.assertIn("- SQL", v.description)
        self.assertEqual((v.posted_at.year, v.posted_at.hour), (2026, 13))
        self.assertEqual(self.vacancies[1].posted_at.day, 30)           # created_at fallback
        self.assertIsNone(self.vacancies[2].description)

    def test_urls(self):
        self.assertEqual(self.adapter.candidate_urls(company("recruitee", "bunq")), ["https://bunq.recruitee.com/api/offers/"])
        self.assertEqual(self.adapter.candidate_urls(company("recruitee", "careers.bunq.com")),
                         ["https://careers.bunq.com/api/offers/"])
        with self.assertRaises(PermanentAdapterError):
            self.adapter.candidate_urls(company("recruitee", "evil.com/x"))

    async def test_401_gives_actionable_message(self):
        url = self.adapter.candidate_urls(company("recruitee"))[0]
        with self.assertRaises(PermanentAdapterError) as ctx:
            await self.adapter.fetch(MapClient({url: Resp(401)}), company("recruitee"))
        self.assertIn("X-Careers-Sites-Token", str(ctx.exception))


# ------------------------------------------------------------------ Teamtailor
class TeamtailorTest(unittest.IsolatedAsyncioTestCase):
    P1 = "https://acme.teamtailor.com/jobs.json?per_page=50"
    P2 = "https://acme.teamtailor.com/jobs.json?page=2&per_page=50"

    def setUp(self):
        self.adapter = TeamtailorAdapter()

    def test_parse_page(self):
        vacancies, next_url = self.adapter.parse_page(load_fixture("teamtailor_page1.json"))
        self.assertEqual(next_url, self.P2)
        a, b = vacancies
        self.assertEqual(a.external_id, "8114527")                        # numeric id, not the UUID
        self.assertEqual(a.location, "Limassol, CY; Nicosia, CY")
        self.assertIn("- Angular", a.description)
        self.assertEqual(a.posted_at.year, 2026)
        self.assertEqual(b.external_id, "8114528")
        self.assertEqual((b.work_mode, b.location), ("remote", "Berlin, DE"))   # TELECOMMUTE + dict jobLocation

    def test_bad_payload(self):
        with self.assertRaises(AdapterError):
            self.adapter.parse_page({"jobs": []})

    async def test_pagination_followed(self):
        client = MapClient({self.P1: Resp(200, load_fixture("teamtailor_page1.json")),
                            self.P2: Resp(200, load_fixture("teamtailor_page2.json"))})
        result = await self.adapter.fetch(client, company("teamtailor"))
        self.assertEqual([v.external_id for v in result], ["8114527", "8114528", "8114529"])
        self.assertEqual(client.calls, [self.P1, self.P2])
        self.assertEqual(result[2].work_mode, "hybrid")                      # from the title

    async def test_next_url_to_foreign_host_is_rejected(self):
        page = load_fixture("teamtailor_page1.json")
        page["next_url"] = "https://evil.example.com/jobs.json?page=2"
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(MapClient({self.P1: Resp(200, page)}), company("teamtailor"))

    async def test_non_https_next_url_is_rejected(self):
        page = load_fixture("teamtailor_page1.json")
        page["next_url"] = "http://acme.teamtailor.com/jobs.json?page=2"
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(MapClient({self.P1: Resp(200, page)}), company("teamtailor"))

    async def test_pagination_loop_is_detected(self):
        page = load_fixture("teamtailor_page1.json")
        page["next_url"] = self.P2
        loop_page = dict(load_fixture("teamtailor_page2.json"), next_url=self.P2)
        client = MapClient({self.P1: Resp(200, page), self.P2: Resp(200, loop_page)})
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(client, company("teamtailor"))

    async def test_custom_domain(self):
        url = "https://career.kairostek.ai/jobs.json?per_page=50"
        self.assertEqual(self.adapter.candidate_urls(company("teamtailor", "career.kairostek.ai")), [url])
        client = MapClient({url: Resp(200, {"items": [], "feed_url": url})})
        self.assertEqual(await self.adapter.fetch(client, company("teamtailor", "career.kairostek.ai")), [])

    async def test_unknown_board(self):
        with self.assertRaises(NotFound):
            await self.adapter.fetch(MapClient({self.P1: Resp(404)}), company("teamtailor"))


# ------------------------------------------------------------------ BambooHR
class BambooHRTest(unittest.IsolatedAsyncioTestCase):
    BASE = "https://acme.bamboohr.com"

    def setUp(self):
        self.adapter = BambooHRAdapter()

    def test_list_filters_bad_rows(self):
        rows = self.adapter.parse_list(load_fixture("bamboohr_list.json"))
        self.assertEqual([r["id"] for r in rows], ["101", "102", "103"])       # "../evil" dropped

    async def test_fetch_list_plus_details_skips_vanished_posting(self):
        client = MapClient({
            f"{self.BASE}/careers/list": Resp(200, load_fixture("bamboohr_list.json")),
            f"{self.BASE}/careers/101/detail": Resp(200, load_fixture("bamboohr_detail_101.json")),
            f"{self.BASE}/careers/102/detail": Resp(200, load_fixture("bamboohr_detail_102.json")),
            f"{self.BASE}/careers/103/detail": Resp(404),
        })
        result = await self.adapter.fetch(client, company("bamboohr"))
        self.assertEqual([v.external_id for v in result], ["101", "102"])
        a, b = result
        self.assertEqual(a.url, f"{self.BASE}/careers/101")
        self.assertEqual((a.title, a.department, a.location), ("Frontend Developer", "Engineering", "Nicosia, Cyprus"))
        self.assertIn("- Angular", a.description)
        self.assertEqual(a.posted_at.day, 3)
        self.assertEqual(b.work_mode, "remote")                                # isRemote
        self.assertEqual(len(client.calls), 4)

    async def test_detail_server_error_fails_the_scan(self):
        client = MapClient({
            f"{self.BASE}/careers/list": Resp(200, {"result": [{"id": "1", "jobOpeningName": "X"}]}),
            f"{self.BASE}/careers/1/detail": Resp(500),
        })
        with self.assertRaises(RuntimeError):          # retried later; never produce versions without descriptions
            await self.adapter.fetch(client, company("bamboohr"))

    def test_token_cannot_retarget_the_request(self):
        for bad in ("evil.com/x", "a@evil.com", "careers.acme.com"):
            with self.assertRaises(PermanentAdapterError, msg=bad):
                self.adapter.candidate_urls(company("bamboohr", bad))

    async def test_unknown_company(self):
        with self.assertRaises(NotFound):
            await self.adapter.fetch(MapClient({f"{self.BASE}/careers/list": Resp(404)}), company("bamboohr"))

    async def test_bad_list_payload(self):
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(MapClient({f"{self.BASE}/careers/list": Resp(200, {"nope": 1})}), company("bamboohr"))


# ------------------------------------------------------------------ SmartRecruiters
class SmartRecruitersTest(unittest.IsolatedAsyncioTestCase):
    BASE = "https://api.smartrecruiters.com/v1/companies/Acme/postings"

    def setUp(self):
        self.adapter = SmartRecruitersAdapter()

    def responses(self):
        return {
            f"{self.BASE}?limit=100&offset=0": Resp(200, load_fixture("smartrecruiters_list_p1.json")),
            f"{self.BASE}?limit=100&offset=2": Resp(200, load_fixture("smartrecruiters_list_p2.json")),
            f"{self.BASE}/7430001": Resp(200, load_fixture("smartrecruiters_detail_7430001.json")),
            f"{self.BASE}/7430002": Resp(200, load_fixture("smartrecruiters_detail_7430002.json")),
            f"{self.BASE}/7430003": Resp(404),
        }

    async def test_pagination_details_and_vanished_posting(self):
        client = MapClient(self.responses())
        result = await self.adapter.fetch(client, company("smartrecruiters", "Acme"))
        self.assertEqual([v.external_id for v in result], ["7430001", "7430002"])     # 7430003 -> 404, skipped
        self.assertEqual(len(client.calls), 5)

    async def test_fields(self):
        a, b = await self.adapter.fetch(MapClient(self.responses()), company("smartrecruiters", "Acme"))
        self.assertEqual(a.url, "https://jobs.smartrecruiters.com/Acme/7430001-senior-java-developer")
        self.assertEqual((a.location, a.work_mode, a.department), ("Limassol, Cyprus", "hybrid", "Engineering"))
        self.assertIn("Job Description\nBuild services.", a.description)
        self.assertIn("- Java", a.description)
        self.assertIn("Qualifications\n5 years of Spring", a.description)
        self.assertNotIn("We are Acme", a.description)                  # company boilerplate left out
        self.assertEqual(a.posted_at.year, 2026)
        self.assertEqual(b.url, "https://jobs.smartrecruiters.com/Acme/7430002")     # built when postingUrl is missing
        self.assertEqual((b.location, b.work_mode), ("Athens, GR", "remote"))

    async def test_unknown_company_returns_empty_board(self):
        client = MapClient({f"{self.BASE}?limit=100&offset=0": Resp(200, {"offset": 0, "limit": 100, "totalFound": 0, "content": []})})
        self.assertEqual(await self.adapter.fetch(client, company("smartrecruiters", "Acme")), [])

    async def test_endless_pagination_is_bounded(self):
        class Endless:
            calls = 0

            async def get(self, url):
                Endless.calls += 1
                return Resp(200, {"totalFound": 10**9, "content": [{"id": f"{Endless.calls}", "name": "x"}]})

        # details also hit Endless.get; every call succeeds, so only the page bound can stop the loop
        with self.assertRaises(AdapterError):
            await self.adapter.fetch(Endless(), company("smartrecruiters", "Acme"))

    async def test_rate_limit(self):
        with self.assertRaises(RateLimited):
            await self.adapter.fetch(MapClient({f"{self.BASE}?limit=100&offset=0": Resp(429)}),
                                     company("smartrecruiters", "Acme"))

    def test_token_validation(self):
        for bad in ("a.b", "../x", "a/b", ""):
            with self.assertRaises(PermanentAdapterError, msg=bad):
                self.adapter.candidate_urls(company("smartrecruiters", bad))


if __name__ == "__main__":
    unittest.main()

import json
import unittest

from kvak_common.models import Company
from scan_worker.adapters import ADAPTERS, get_adapter
from scan_worker.adapters.base import AdapterError, NotFound, PermanentAdapterError
from scan_worker.adapters.pages import (BlockedByBotProtection, elements, get_html, inner_html, json_ld,
                                        json_values, next_data, next_flight_text)
from scan_worker.adapters.sites import SITES
from scan_worker.adapters.sites.amdocs import SEARCH as AMDOCS_SEARCH
from scan_worker.adapters.sites.base import SiteScraper
from scan_worker.adapters.sites.bolt import BoltSite

from helpers import FIXTURES, MapClient, Resp, load_fixture, load_recording

BOLT_URL = "https://bolt.eu/en/careers/positions/"
CF_BODY = ("<html><title>Just a moment...</title><script>window._cf_chl_opt = {};"
           "a.src = '/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1';</script></html>")


def bolt_html() -> str:
    return (FIXTURES / "bolt_positions.html").read_text(encoding="utf-8")


def company(token):
    return Company(1, "Acme", "custom", "global", token)


def flight_page(*chunks: str) -> str:
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(c)}])</script>" for c in chunks)


# ------------------------------------------------------------------ extractors
class ExtractorsTest(unittest.TestCase):
    def test_json_ld_flattens_lists_and_graph_and_skips_broken_blocks(self):
        html = """
        <script type="application/ld+json">{"@type": "Organization", "name": "Acme"}</script>
        <script type='application/ld+json'>{ broken </script>
        <script type="application/ld+json">[{"@type": "JobPosting", "title": "A"}]</script>
        <script type="application/ld+json">{"@graph": [{"@type": ["JobPosting"], "title": "B"}]}</script>"""
        self.assertEqual(len(json_ld(html)), 3)
        self.assertEqual([j["title"] for j in json_ld(html, "JobPosting")], ["A", "B"])

    def test_next_data(self):
        html = '<script id="__NEXT_DATA__" type="application/json">{"props": {"jobs": [1, 2]}}</script>'
        self.assertEqual(next_data(html)["props"]["jobs"], [1, 2])
        with self.assertRaises(AdapterError):
            next_data("<html></html>")

    def test_next_flight_joins_chunks_split_mid_value(self):
        html = flight_page('1:{"jobs":[{"t":"Back', 'end \\"Dev\\""}]}\n')
        self.assertEqual(next_flight_text(html), '1:{"jobs":[{"t":"Backend \\"Dev\\""}]}\n')
        with self.assertRaises(AdapterError):
            next_flight_text("<html>no flight</html>")

    def test_json_values_yields_every_decodable_value(self):
        text = 'x {"a": 1} {"a":[1,2]} "a": oops {"a":"s"}'
        self.assertEqual(list(json_values(text, "a")), [[1, 2], "s"])   # '"a": 1' has a space: no match


# ------------------------------------------------------------------ HTTP / bot protection
class GetHtmlTest(unittest.IsolatedAsyncioTestCase):
    async def test_cloudflare_challenge_is_permanent(self):
        client = MapClient({"https://x.test/": Resp(403, text=CF_BODY, headers={"cf-mitigated": "challenge"})})
        with self.assertRaises(BlockedByBotProtection) as cm:
            await get_html(client, "https://x.test/")
        self.assertIsInstance(cm.exception, PermanentAdapterError)

    async def test_challenge_detected_by_body_without_header(self):
        client = MapClient({"https://x.test/": Resp(503, text=CF_BODY)})
        with self.assertRaises(BlockedByBotProtection):
            await get_html(client, "https://x.test/")

    async def test_plain_errors(self):
        client = MapClient({"https://x.test/a": Resp(404, text="nope"), "https://x.test/b": Resp(403, text="denied")})
        with self.assertRaises(NotFound):
            await get_html(client, "https://x.test/a")
        with self.assertRaises(PermanentAdapterError) as cm:
            await get_html(client, "https://x.test/b")
        self.assertNotIsInstance(cm.exception, BlockedByBotProtection)


# ------------------------------------------------------------------ registry / adapter
class CustomAdapterTest(unittest.IsolatedAsyncioTestCase):
    def test_registered(self):
        self.assertIn("custom", ADAPTERS)
        self.assertIn("bolt", SITES)

    def test_every_site_has_fixed_https_url(self):
        for key, site in SITES.items():
            self.assertEqual(site.key, key)
            self.assertTrue(site.url.startswith("https://"), key)

    async def test_unknown_site_is_permanent_error(self):
        with self.assertRaises(PermanentAdapterError) as cm:
            await get_adapter("custom").fetch(MapClient({}), company("https://evil.test/"))
        self.assertIn("bolt", str(cm.exception))        # lists the known keys

    async def test_fetch_goes_to_the_site_url(self):
        client = MapClient({BOLT_URL: Resp(200, text=bolt_html())})
        vacancies = await get_adapter("custom").fetch(client, company("bolt"))
        self.assertEqual(client.calls, [BOLT_URL])
        self.assertEqual(len(vacancies), 3)


# ------------------------------------------------------------------ Bolt
class BoltTest(unittest.TestCase):
    def test_parse_real_page_excerpt(self):
        vs = BoltSite().parse(bolt_html())
        self.assertEqual([v.external_id for v in vs], ["9b174ed7-41bf-4bdb-b443-a329d869de15",
                                                       "871aaddd-4293-46a0-8f22-bd2d476659ab",
                                                       "2e9d5bb0-fd08-419a-9c04-dcb88f6a3355"])
        first, multi = vs[0], vs[1]
        self.assertEqual(first.title, "Account Manager")
        self.assertEqual(first.location, "Kyiv, Ukraine")
        self.assertEqual(first.url, "https://bolt.eu/en/careers/positions/9b174ed7-41bf-4bdb-b443-a329d869de15/")
        self.assertTrue(first.department)
        self.assertTrue(first.description)
        self.assertEqual(first.posted_at.isoformat(), "2026-10-26T00:00:00+00:00")
        self.assertEqual(multi.title, "AI & Automation Lead (Sales & GTM)")
        self.assertEqual(multi.location, "Lisbon, Portugal; London, United Kingdom; Tallinn, Estonia")

    def test_skips_malformed_items(self):
        html = flight_page('5:{"parsedJobs":[{"id":"not-a-uuid","header":{"roleTitle":"X"}},'
                           '{"id":"9b174ed7-41bf-4bdb-b443-a329d869de15","header":{"roleTitle":""}},'
                           '"junk",{"id":"9b174ed7-41bf-4bdb-b443-a329d869de15","header":{"roleTitle":"Ok"}}]}')
        vs = BoltSite().parse(html)
        self.assertEqual([v.title for v in vs], ["Ok"])
        self.assertIsNone(vs[0].location)
        self.assertIsNone(vs[0].posted_at)

    def test_missing_job_list_is_an_error_not_an_empty_board(self):
        # an empty result would close every vacancy; a layout change must fail the scan instead
        with self.assertRaises(AdapterError):
            BoltSite().parse(flight_page('1:{"something":"else"}'))


# ------------------------------------------------------------------ markup helpers
class MarkupTest(unittest.TestCase):
    HTML = ('<div x-data="{open: w >= 1024}" class="wrap">'
            '<div class="card big">A<div>nested</div><br/></div>'
            '<p class="card">not a div</p><div class=\'card\'>B</div><div class="cards">no</div></div>')

    def test_elements_by_class_token_nesting_aware(self):
        self.assertEqual(elements(self.HTML, "card"),
                         ['<div class="card big">A<div>nested</div><br/></div>', "<div class='card'>B</div>"])
        self.assertEqual(elements(self.HTML, "card", tag="p"), ['<p class="card">not a div</p>'])
        self.assertEqual(elements(self.HTML, "car"), [])

    def test_inner_html_survives_gt_inside_attributes(self):
        self.assertTrue(inner_html(self.HTML, "wrap").startswith('<div class="card big">'))
        self.assertTrue(inner_html(self.HTML, "wrap").endswith('<div class="cards">no</div>'))
        self.assertIsNone(inner_html(self.HTML, "missing"))

    def test_unclosed_element_is_an_error(self):
        with self.assertRaises(AdapterError):
            inner_html('<div class="x"><div>', "x")


class DetailsTest(unittest.IsolatedAsyncioTestCase):
    async def test_404_is_skipped_other_errors_fail(self):
        async def ok_or_gone(i):
            if i == 2:
                raise NotFound("gone")
            return i

        self.assertEqual(await SiteScraper().details(ok_or_gone, [1, 2, 3]), [1, 3])

        async def broken(i):
            raise AdapterError("500")
        with self.assertRaises(AdapterError):
            await SiteScraper().details(broken, [1])


# ------------------------------------------------------------------ sites on recorded traffic
async def run_site(key, fixture):
    client = load_recording(fixture)
    return await SITES[key].fetch(client), client


class SitesOnRecordingsTest(unittest.IsolatedAsyncioTestCase):
    async def test_all_registered_sites_have_a_recording(self):
        recorded = {"bolt", "playrix", "nexters", "wisebits", "spotware", "fxbo", "g5", "amdocs-cyprus", "fanzino",
                    "albourne", "nekki", "mygames", "funcorp", "axlebolt", "eurobank-cyprus"}
        self.assertEqual(set(SITES), recorded)

    async def test_playrix(self):
        vs, client = await run_site("playrix", "site_playrix.json")
        self.assertEqual([v.external_id for v in vs], ["54703", "19138"])          # the hidden posting is skipped
        lead, art = vs
        self.assertEqual(art.url, "https://playrix.com/job/open/art-director-HS")  # upper-case code accepted
        self.assertEqual(lead.department, "С++ Development")
        self.assertEqual(lead.work_mode, "remote")
        self.assertIn("Responsibilities\n", lead.description)
        self.assertEqual(lead.posted_at.isoformat(), "2026-11-09T17:32:13+00:00")
        self.assertEqual(client.posted[0][1], {"action": "job/getList", "options": {"lang": "en"}})

    async def test_playrix_failed_answer_is_an_error(self):
        url = "POST https://playrix.com/api/v1/index.php?action=job/getList"
        client = MapClient({url: Resp(200, {"success": False, "items": []})})
        with self.assertRaises(AdapterError):
            await SITES["playrix"].fetch(client)

    async def test_nexters(self):
        vs, client = await run_site("nexters", "site_nexters.json")
        self.assertEqual([v.title for v in vs], ["Economy Game Designer", "Backend C# Developer"])
        self.assertEqual(vs[0].url, "https://www.nexters.com/careers/?vacancy=economy-game-designer-1794415631")
        self.assertEqual(vs[0].department, "Game Design and Product Management")
        self.assertTrue(vs[0].description.startswith("About Nexters"))
        self.assertEqual(len(client.calls), 3)                                    # list + one detail per job

    async def test_nexters_vacancy_gone_between_list_and_detail(self):
        entries = load_fixture("site_nexters.json")
        responses = {e["url"]: Resp(e["status"], e["json"]) for e in entries}
        responses[entries[2]["url"]] = Resp(404, {"errors": []})
        vs = await SITES["nexters"].fetch(MapClient(responses))
        self.assertEqual([v.external_id for v in vs], ["37926"])

    async def test_fanzino(self):
        vs, client = await run_site("fanzino", "site_fanzino.json")
        # the menu (several links) and the text-only record are not jobs
        self.assertEqual([(v.external_id, v.title) for v in vs],
                         [("golangdev", "Senior Golang Developer"), ("vfxart", "Frontend Developer")])
        self.assertEqual(vs[0].url, "https://fanzino.com/golangdev")
        self.assertEqual(vs[0].location, "Limassol, Cyprus")
        self.assertTrue(vs[0].description.startswith("Key Responsibilities\n- Design, develop, and maintain"))
        self.assertIn("\n\nRequirements\n", vs[0].description)
        self.assertEqual(len(client.calls), 3)                                    # list + one page per job

    async def test_fanzino_layout_change_is_an_error(self):
        client = MapClient({"https://fanzino.com/careers": Resp(200, text="<html><body>new site</body></html>")})
        with self.assertRaises(AdapterError):
            await SITES["fanzino"].fetch(client)

    async def test_albourne(self):
        vs, _ = await run_site("albourne", "site_albourne.json")
        self.assertEqual([v.external_id for v in vs], ["VN10599", "VN10603", "VN10611"])
        dev, athens, us = vs
        self.assertEqual((dev.title, dev.location, dev.department), ("Software Developer", "Nicosia, Cyprus", "IT"))
        self.assertEqual(dev.url, "https://albournepartners.my.salesforce-sites.com/recruit/fRecruit__ApplyJob"
                                  "?vacancyNo=VN10599")
        self.assertEqual(dev.posted_at.isoformat(), "2026-10-08T00:00:00+00:00")
        self.assertNotIn("Created:", dev.description)
        self.assertEqual(athens.location, "Athens")                              # the logo instead of a flag
        self.assertEqual(us.location, "United States")                           # a flag without an office name

    async def test_albourne_empty_and_changed(self):
        url = "https://www-eu.albourne.com/albourne/workwithus"
        empty = MapClient({url: Resp(200, text='<div class="row pb-5 empty-job-listings"></div>')})
        self.assertEqual(await SITES["albourne"].fetch(empty), [])
        with self.assertRaises(AdapterError):
            await SITES["albourne"].fetch(MapClient({url: Resp(200, text="<html>redesigned</html>")}))

    async def test_wisebits(self):
        vs, _ = await run_site("wisebits", "site_wisebits.json")
        self.assertEqual([v.external_id for v in vs], ["240", "239"])
        self.assertEqual(vs[0].title, "Project Manager (AdTech/Affiliate stream)")    # double space collapsed
        self.assertEqual(vs[0].url, "https://wisebits.com/vacancies/240-project-manager-adtechaffiliate-stream")
        self.assertGreater(len(vs[1].description), 500)

    async def test_spotware(self):
        vs, _ = await run_site("spotware", "site_spotware.json")
        self.assertEqual([(v.external_id, v.title, v.department) for v in vs],
                         [("223354", "B2B Marketing Lead", "Marketing"),
                          ("256104", "Business Development Manager", "Business Development")])
        self.assertTrue(vs[0].description.startswith("Spotware Systems is looking for"))

    def test_spotware_layout_change_is_an_error_not_an_empty_board(self):
        site = SITES["spotware"]
        self.assertEqual(site.parse_list('<button wire:click="clearFilters">x</button>'), [])   # really empty
        with self.assertRaises(AdapterError):
            site.parse_list("<html>redesigned</html>")
        with self.assertRaises(AdapterError):
            site.parse_list('wire:click="clearFilters" <a href="https://careers.spotware.com/jobs/1">x</a>')

    async def test_fxbo(self):
        vs, _ = await run_site("fxbo", "site_fxbo.json")
        self.assertEqual(len(vs), 1)
        v = vs[0]
        self.assertEqual((v.external_id, v.title, v.location, v.department),
                         ("90677", "Backend Developer", "Cyprus; Remote; Russia", "Backend Developers"))
        self.assertIn("Symfony", v.description)
        with self.assertRaises(AdapterError):
            SITES["fxbo"].parse_list("<html></html>")

    async def test_g5_merges_a_job_open_in_several_locations(self):
        vs, client = await run_site("g5", "site_g5.json")
        self.assertEqual(client.calls, ["https://jobs.g5.com/", "https://jobs.g5.com/remote", "https://jobs.g5.com/cyprus"])
        by_id = {v.external_id: v for v in vs}
        self.assertEqual(set(by_id), {"547", "545", "544", "475"})
        self.assertEqual(by_id["544"].location, "Limassol; Remote")
        self.assertEqual(by_id["544"].department, "Marketing & PR")
        self.assertEqual(by_id["547"].url, "https://jobs.g5.com/remote/hr/547")
        self.assertTrue(by_id["547"].description.startswith("At least 2+ years"))
        with self.assertRaises(AdapterError):
            SITES["g5"].parse_cities("<html></html>")
        empty = '<main class="main"><section class="no_vacancies"><p>There are no open positions</p></section></main>'
        self.assertEqual(SITES["g5"].parse_city(empty), [])
        with self.assertRaises(AdapterError):
            SITES["g5"].parse_city("<html></html>")

    async def test_nekki(self):
        vs, client = await run_site("nekki", "site_nekki.json")
        self.assertEqual(client.calls[0], "https://nekki.com/")
        self.assertEqual([v.external_id for v in vs], ["product-analyst", "head-of-animation", "qa-engineer-ue"])
        analyst, _, qa = vs                       # the duplicate from another department tab is merged
        self.assertEqual((analyst.title, analyst.location, analyst.work_mode), ("Product Analyst", "Remote", "remote"))
        self.assertEqual(analyst.url, "https://nekki.com/vacancy/product-analyst/")
        self.assertIn("Responsibilities:", analyst.description)
        self.assertNotIn("Jobs requirements", analyst.description)   # the visually hidden heading is dropped
        self.assertEqual(qa.title, "QA Engineer (Console/PC, UE5) (8 months contract)")
        self.assertEqual((qa.location, qa.work_mode), ("Yerevan (on-site / hybrid)", "hybrid"))
        with self.assertRaises(AdapterError):
            SITES["nekki"].parse_list("<html></html>")

    async def test_mygames(self):
        vs, client = await run_site("mygames", "site_mygames.json")
        self.assertEqual(client.calls[0], "https://careers.my.games/all")
        by_id = {v.external_id: v for v in vs}
        self.assertEqual(list(by_id), ["26108", "26123", "26200"])
        analyst = by_id["26123"]
        self.assertEqual((analyst.title, analyst.location, analyst.work_mode), ("Product Analyst", "Remote", "remote"))
        self.assertEqual(analyst.url, "https://careers.my.games/26123")
        self.assertTrue(analyst.description.startswith("MY.GAMES is a leading European developer"))
        office = by_id["26200"]                   # an unknown town: no guessed location, not remote
        self.assertEqual((office.location, office.work_mode), (None, None))
        self.assertIn("Run the office", office.description)
        empty = '<div class="jobs-search-full-list"></div>'
        self.assertEqual(SITES["mygames"].parse_list(empty), [])
        with self.assertRaises(AdapterError):
            SITES["mygames"].parse_list("<html></html>")

    async def test_funcorp(self):
        vs, client = await run_site("funcorp", "site_funcorp.json")
        self.assertEqual(client.calls, ["https://funcorp.dev/"])
        guitar, go = vs                           # the CMS copy of the first vacancy is merged into it
        self.assertEqual((guitar.external_id, guitar.url), ("mlguitar", "https://funcorp.dev/vacancies/mlguitar"))
        self.assertEqual((guitar.location, guitar.work_mode, guitar.department), ("Remote", "remote", "New Products"))
        self.assertEqual(guitar.posted_at.isoformat(), "2026-09-02T11:32:12.098000+00:00")
        self.assertIn("- Run research based on real guitar jam sessions", guitar.description)
        self.assertEqual((go.title, go.location, go.work_mode), ("Senior Go Developer", "Limassol, Cyprus", None))
        with self.assertRaises(AdapterError):
            SITES["funcorp"].parse("<html></html>")

    async def test_axlebolt(self):
        vs, client = await run_site("axlebolt", "site_axlebolt.json")
        self.assertEqual(client.calls[0], "https://axlebolt.com/vacancies/")
        art, producer, data = vs
        self.assertEqual((art.external_id, art.title), ("art/art-direktor", "Art Director"))
        self.assertEqual((art.location, art.work_mode, art.department), (None, "onsite", "Арт-направление"))
        self.assertEqual(producer.url, "https://axlebolt.com/vacancies/game-design/987FDD5C-9690-3BAE-122F-CDF46A8015C4/")
        self.assertEqual((producer.location, producer.work_mode), ("Remote", "remote"))
        self.assertIn("Apache Airflow", data.description)
        self.assertIn("Задачи, которые ждут вас:", art.description)
        with self.assertRaises(AdapterError):
            SITES["axlebolt"].parse_list("<html></html>")

    async def test_eurobank(self):
        vs, client = await run_site("eurobank-cyprus", "site_eurobank.json")
        api = "https://www.eurobank.cy/api/Vacancies/VacanciesListFetchData"
        self.assertEqual(client.calls[:2], ["https://www.eurobank.cy/en/group/open-vacancies", f"POST {api}"])  # cookie first
        self.assertEqual(client.posted, [(api, {"page": 1, "pageSize": 50, "departments": [], "locations": []})])
        mobile, lead = vs
        self.assertEqual((mobile.external_id, mobile.title),
                         ("D4E0BBF80E014556A15B35B79129D0B1", "Software Engineer (Mobile), Digital Banking Engineering"))
        self.assertEqual(mobile.url, "https://www.eurobank.cy/en/group/open-vacancies/semdbe2026")
        self.assertEqual((mobile.location, mobile.department, mobile.posted_at), ("Nicosia", "Technology & Digital", None))
        self.assertIn("Position Overview\n", mobile.description)
        self.assertEqual(lead.department, "Group International IT Digital Team")

    async def test_eurobank_errors_and_foreign_links(self):
        site = SITES["eurobank-cyprus"]
        with self.assertRaises(AdapterError):
            site.parse_page({"hasError": True, "errorMessages": ["boom"], "data": None})
        record = {"id": "X", "title": "T", "link": {"url": "https://evil.example/job"}}
        self.assertEqual(site.parse_page({"hasError": False, "data": {"recordsCount": 1, "records": [record]}}), ([], 1))
        with self.assertRaises(AdapterError):
            await site.fetch(MapClient({site.url: Resp(200, text="<html>no widget</html>")}))

    async def test_amdocs(self):
        vs, client = await run_site("amdocs-cyprus", "site_amdocs.json")
        self.assertEqual([v.title for v in vs], ["Infra / IT Engineer", "Finance System Analyst"])
        v = vs[0]
        self.assertEqual(v.url, "https://jobs.amdocs.com/careers/job/563431015008705")
        self.assertEqual(v.location, "Cyprus; Cyprus- Limassol (Amdocs Site)")
        self.assertEqual(v.work_mode, "hybrid")
        self.assertEqual(v.posted_at.isoformat(), "2026-10-07T09:00:45+00:00")       # epoch seconds, not ms
        self.assertIn("Cyprus- Limassol", v.description)

    async def test_amdocs_paginates_by_count(self):
        def pos(i):
            return {"id": i, "name": f"Job {i}", "locations": ["Cyprus"], "workLocationOption": "onsite"}
        detail = Resp(200, {"data": {"jobDescription": "<p>x</p>"}})
        responses = {AMDOCS_SEARCH.format(start=0): Resp(200, {"data": {"positions": [pos(1), pos(2)], "count": 3}}),
                     AMDOCS_SEARCH.format(start=2): Resp(200, {"data": {"positions": [pos(3)], "count": 3}})}
        for i in (1, 2, 3):
            responses[f"https://jobs.amdocs.com/api/pcsx/position_details?position_id={i}&domain=amdocs.com&hl=en"] = detail
        vs = await SITES["amdocs-cyprus"].fetch(MapClient(responses))
        self.assertEqual([v.external_id for v in vs], ["1", "2", "3"])
        self.assertEqual(vs[0].work_mode, "onsite")


if __name__ == "__main__":
    unittest.main()

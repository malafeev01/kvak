import asyncio
import unittest

from helpers import MapClient, Resp, load_fixture, load_recording
from kvak_common.models import Company
from scan_worker.adapters import get_adapter
from scan_worker.adapters.base import AdapterError, PermanentAdapterError
from scan_worker.adapters.zohorecruit import ZohoRecruitAdapter

BASE = "https://p9dt.zohorecruit.eu/recruit/v2/public/Job_Openings"
Q = "?pagename=Careers&source=CareerSite"
LIST = BASE + Q
PYTHON, SALES = "19634000000914133", "19634000006174172"


def company(token="p9dt", region="eu"):
    return Company(1, "Point Nine", "zohorecruit", region, token)


class ZohoRecruitTest(unittest.TestCase):
    def run_fetch(self, client=None, **kw):
        client = client or load_recording("zohorecruit_p9dt.json")
        return asyncio.run(ZohoRecruitAdapter().fetch(client, company(**kw))), client

    def test_registered_and_hosts(self):
        self.assertIsInstance(get_adapter("zohorecruit"), ZohoRecruitAdapter)
        self.assertEqual(ZohoRecruitAdapter().candidate_urls(company()), [LIST])
        self.assertEqual(ZohoRecruitAdapter().candidate_urls(company(region="global")),
                         ["https://p9dt.zohorecruit.com/recruit/v2/public/Job_Openings" + Q])

    def test_parses_the_recording(self):
        vs, client = self.run_fetch()
        self.assertEqual(client.calls, [LIST, f"{BASE}/{PYTHON}{Q}", f"{BASE}/{SALES}{Q}"])
        python, sales = vs
        self.assertEqual((python.external_id, python.title), (PYTHON, "Python Developer"))
        self.assertEqual(python.url, f"https://p9dt.zohorecruit.eu/jobs/Careers/{PYTHON}/Python-Developer?source=CareerSite")
        self.assertEqual((python.location, python.work_mode), ("Nicosia, Cyprus", "hybrid"))   # Hybrid + Remote
        self.assertEqual(python.department, "Technology")
        self.assertEqual(python.posted_at.isoformat()[:10], "2026-12-03")
        self.assertIn("Python", python.description)
        self.assertIsNone(sales.work_mode)                    # no Job_Location_Options
        self.assertEqual(sales.posted_at.isoformat()[:10], "2026-09-10")

    def test_filled_and_vanished_jobs_are_skipped(self):
        recorded = {e["url"]: e["json"] for e in load_fixture("zohorecruit_p9dt.json")}
        listing = recorded[LIST]
        filled = {**listing["data"][0], "id": "1", "Publish": False}
        client = MapClient({LIST: Resp(200, {**listing, "data": listing["data"] + [filled]}),
                            f"{BASE}/{PYTHON}{Q}": Resp(204),
                            f"{BASE}/{SALES}{Q}": Resp(200, recorded[f"{BASE}/{SALES}{Q}"])})
        vs, client = self.run_fetch(client)
        self.assertEqual([v.external_id for v in vs], [SALES])
        self.assertNotIn(f"{BASE}/1{Q}", client.calls)

    def test_errors(self):
        with self.assertRaises(PermanentAdapterError):      # wrong data centre / unknown org
            self.run_fetch(MapClient({LIST: Resp(403, {"code": "ORG_NOT_FOUND", "status": "error"})}))
        with self.assertRaises(AdapterError):
            self.run_fetch(MapClient({LIST: Resp(200, {"code": "success"})}))
        with self.assertRaises(PermanentAdapterError):
            self.run_fetch(token="evil.com/x")


if __name__ == "__main__":
    unittest.main()

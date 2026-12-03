import asyncio
import unittest

from kvak_common.models import Company
from kvak_common.relevance import is_relevant
from scan_worker.adapters import get_adapter
from scan_worker.adapters.base import AdapterError, PermanentAdapterError
from scan_worker.adapters.rippling import RipplingAdapter

from helpers import MapClient, Resp, load_recording

LIST = "https://ats.rippling.com/api/v2/board/nexcess/jobs?page={}&pageSize=100"


def company(token="nexcess"):
    return Company(1, "Nexcess", "rippling", "global", token)


class RipplingTest(unittest.TestCase):
    def fetch(self, client=None):
        return asyncio.run(RipplingAdapter().fetch(client or load_recording("rippling_nexcess.json"), company()))

    def test_registered(self):
        self.assertIsInstance(get_adapter("rippling"), RipplingAdapter)

    def test_bad_token(self):
        with self.assertRaises(PermanentAdapterError):
            RipplingAdapter().candidate_urls(company("../evil"))

    def test_real_traffic(self):
        vs = {v.title: v for v in self.fetch()}
        self.assertEqual(len(vs), 3)                        # 5 list items, 3 jobs: per-location items merged
        cy = vs["Backend Developer (Cloud Services)"]
        self.assertEqual(cy.location, "Lemesos, Cyprus")
        self.assertEqual(cy.work_mode, "onsite")
        self.assertTrue(cy.description and "<" not in cy.description)
        self.assertNotIn("boilerplate", cy.description)     # only the role part, not the company blurb
        self.assertIsNotNone(cy.posted_at)
        self.assertEqual(vs["RMA Specialist"].location, "Santa Clara, United States; Sunnyvale, United States")
        self.assertEqual(vs["SAP Systems Analyst"].work_mode, "remote")
        relevant = [v.title for v in vs.values() if is_relevant(v.location, v.work_mode)]
        self.assertEqual(relevant, ["Backend Developer (Cloud Services)"])   # remote India is not open to Cyprus

    def test_pagination(self):
        job = lambda i: {"id": str(i), "name": f"Job {i}", "url": f"https://ats.rippling.com/nexcess/jobs/{i}",
                         "locations": []}
        page = '<script id="__NEXT_DATA__" type="application/json">{"props": {}}</script>'
        client = MapClient({
            LIST.format(0): Resp(200, {"items": [job(1)], "totalPages": 2}),
            LIST.format(1): Resp(200, {"items": [job(2)], "totalPages": 2}),
            "https://ats.rippling.com/nexcess/jobs/1": Resp(200, None, not_json=True, text=page),
            "https://ats.rippling.com/nexcess/jobs/2": Resp(200, None, not_json=True, text=page),
        })
        self.assertEqual(sorted(v.external_id for v in self.fetch(client)), ["1", "2"])

    def test_closed_between_calls_is_skipped(self):
        job = {"id": "1", "name": "Gone", "url": "https://ats.rippling.com/nexcess/jobs/1", "locations": []}
        client = MapClient({LIST.format(0): Resp(200, {"items": [job], "totalPages": 1}),
                            "https://ats.rippling.com/nexcess/jobs/1": Resp(404)})
        self.assertEqual(self.fetch(client), [])

    def test_foreign_job_url_is_refused(self):
        job = {"id": "1", "name": "X", "url": "https://evil.example/jobs/1", "locations": []}
        client = MapClient({LIST.format(0): Resp(200, {"items": [job], "totalPages": 1})})
        with self.assertRaises(AdapterError):
            self.fetch(client)

    def test_bad_payload(self):
        with self.assertRaises(AdapterError):
            self.fetch(MapClient({LIST.format(0): Resp(200, {"jobs": []})}))


if __name__ == "__main__":
    unittest.main()

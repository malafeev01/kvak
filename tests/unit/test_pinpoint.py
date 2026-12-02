import asyncio
import unittest

from kvak_common.models import Company
from kvak_common.relevance import is_relevant
from scan_worker.adapters import get_adapter
from scan_worker.adapters.base import AdapterError, NotFound, PermanentAdapterError
from scan_worker.adapters.pinpoint import PinpointAdapter

from helpers import MapClient, Resp, load_recording


def company(token="indrive"):
    return Company(1, "inDrive", "pinpoint", "global", token)


class PinpointTest(unittest.TestCase):
    def fetch(self):
        return asyncio.run(PinpointAdapter().fetch(load_recording("pinpoint_postings.json"), company()))

    def test_registered(self):
        self.assertIsInstance(get_adapter("pinpoint"), PinpointAdapter)

    def test_urls(self):
        self.assertEqual(PinpointAdapter().candidate_urls(company()), ["https://indrive.pinpointhq.com/postings.json"])
        self.assertEqual(PinpointAdapter().candidate_urls(company("jobs.acme.com")), ["https://jobs.acme.com/postings.json"])
        with self.assertRaises(PermanentAdapterError):
            PinpointAdapter().candidate_urls(company("evil.com/x"))

    def test_parse_real_traffic(self):
        vs = {v.external_id: v for v in self.fetch()}
        self.assertEqual(len(vs), 4)
        pm = vs["437883"]
        self.assertEqual(pm.title, "Senior Product Manager (SuperApp)")
        self.assertEqual(pm.location, "Limassol, Cyprus")
        self.assertEqual(pm.work_mode, "hybrid")
        self.assertTrue(pm.department)
        self.assertTrue(pm.url.startswith("https://indrive.pinpointhq.com/en/postings/"))
        self.assertNotIn("<", pm.description)
        self.assertIsNone(pm.posted_at)
        self.assertEqual(vs["514906"].work_mode, "remote")
        self.assertEqual(vs["469102"].work_mode, "onsite")
        self.assertEqual(vs["428672"].location, "Almaty, Kazakhstan")

    def test_only_cyprus_passes_the_filter(self):
        relevant = [v.external_id for v in self.fetch() if is_relevant(v.location, v.work_mode)]
        self.assertEqual(relevant, ["437883"])   # the remote Recruiter is tied to Tbilisi

    def test_bad_payloads(self):
        with self.assertRaises(AdapterError):
            PinpointAdapter().parse({"postings": []})
        self.assertEqual(PinpointAdapter().parse({"data": [{"id": 1, "title": "", "url": "u"}]}), [])
        loc = PinpointAdapter().parse({"data": [{"id": 1, "title": "X", "url": "u",
                                                  "location": {"city": "Cyprus", "name": "Cyprus"}}]})
        self.assertEqual(loc[0].location, "Cyprus")

    def test_404(self):
        client = MapClient({"https://nope.pinpointhq.com/postings.json": Resp(404)})
        with self.assertRaises(NotFound):
            asyncio.run(PinpointAdapter().fetch(client, company("nope")))


if __name__ == "__main__":
    unittest.main()

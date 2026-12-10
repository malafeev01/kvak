import asyncio
import unittest

from helpers import MapClient, Resp, load_recording
from kvak_common.models import Company
from scan_worker.adapters import get_adapter
from scan_worker.adapters.base import AdapterError, PermanentAdapterError
from scan_worker.adapters.hibob import HiBobAdapter

URL = "https://altery.careers.hibob.com/api/job-ad"


def company(token="altery"):
    return Company(1, "Altery", "hibob", "global", token)


class HiBobTest(unittest.TestCase):
    def run_fetch(self, client=None, token="altery"):
        client = client or load_recording("hibob_altery.json")
        return asyncio.run(HiBobAdapter().fetch(client, company(token))), client

    def test_registered(self):
        self.assertIsInstance(get_adapter("hibob"), HiBobAdapter)

    def test_parses_the_recording(self):
        vs, client = self.run_fetch()
        self.assertEqual(client.headers, [(URL, {"companyIdentifier": "altery"})])
        by_title = {v.title: v for v in vs}
        office = by_title["Office Manager"]
        self.assertEqual(office.url, f"https://altery.careers.hibob.com/jobs/{office.external_id}")
        self.assertEqual((office.location, office.work_mode), ("Limassol, Cyprus", "onsite"))
        self.assertEqual(office.department, "Corporate Administration & Executive Operations")
        self.assertIn("What you'll be doing at Altery\n", office.description)
        self.assertEqual(office.posted_at.isoformat()[:10], "2026-11-20")
        # what the page shows (postingLocations) wins over the top-level site
        self.assertEqual((by_title["KYB Analyst"].location, by_title["KYB Analyst"].work_mode), ("Worldwide", "remote"))
        # no postingLocations: the top-level site and country
        self.assertEqual(by_title["Agentic Product Engineer"].location, "Limassol, Cyprus")
        self.assertEqual(by_title["Senior Compliance Manager (NL)"].location, "Netherlands")

    def test_bad_payload_and_token(self):
        with self.assertRaises(AdapterError):
            self.run_fetch(MapClient({URL: Resp(200, {"message": "nope"})}))
        with self.assertRaises(PermanentAdapterError):
            self.run_fetch(token="evil.com/x")


if __name__ == "__main__":
    unittest.main()

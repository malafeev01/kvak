import unittest

from kvak_common.models import Company
from scan_worker.adapters import get_adapter
from scan_worker.adapters.base import AdapterError, PermanentAdapterError
from scan_worker.adapters.comeet import ComeetAdapter

from helpers import MapClient, Resp, load_recording

PLUS500 = "A1.00F_1AF6BCA1AF27A1A35E86B6BC50D0"
MEDVIDI = "2A.003_A2346F51E6946F55B3B511832AFA23288CA23"


def company(token):
    return Company(1, "Acme", "comeet", "global", token)


class ComeetTokenTest(unittest.TestCase):
    def test_split_token(self):
        self.assertEqual(ComeetAdapter.split_token("a1.00f_1af6bca1af27a1a35e86b6bc50d0"),
                         ("A1.00F", "1AF6BCA1AF27A1A35E86B6BC50D0"))
        for bad in ("A1.00F", "A1.00F:1AF6BCA1AF27A1A35E86", "A1.00F_short", "x/y_1AF6BCA1AF27A1A35E86",
                    "A1.00F_1AF6BCA1AF27A1A35E86&evil=1", None, ""):
            with self.assertRaises(PermanentAdapterError, msg=bad):
                ComeetAdapter.split_token(bad)

    def test_url_has_details(self):
        self.assertEqual(ComeetAdapter().candidate_urls(company(PLUS500)),
                         ["https://www.comeet.co/careers-api/2.0/company/A1.00F/positions"
                          "?token=1AF6BCA1AF27A1A35E86B6BC50D0&details=true"])


class ComeetParseTest(unittest.IsolatedAsyncioTestCase):
    async def test_plus500_real_answer(self):
        client = load_recording("comeet_positions.json")
        vs = await get_adapter("comeet").fetch(client, company(PLUS500))
        self.assertEqual(len(client.calls), 1)                      # descriptions come in the same request
        self.assertEqual([v.external_id for v in vs], ["09.371", "19.575"])
        v = vs[0]
        self.assertEqual(v.title, "Affiliate Manager")
        self.assertEqual(v.url, "https://careers.plus500.com/?pid=09.371")
        self.assertEqual((v.location, v.department, v.work_mode), ("Haifa", "Marketing", "onsite"))
        self.assertTrue(v.description.startswith("Description\n"))
        self.assertIn("\n\nRequirements\n", v.description)
        self.assertEqual(v.posted_at.isoformat(), "2026-11-30T08:12:06+00:00")

    async def test_medvidi_skips_internal_and_empty_sections(self):
        vs = await get_adapter("comeet").fetch(load_recording("comeet_positions.json"), company(MEDVIDI))
        self.assertEqual([v.external_id for v in vs], ["6F.F6B", "A6.D6F"])   # internal posting skipped
        self.assertEqual(vs[0].work_mode, "remote")
        self.assertEqual(vs[0].location, "Remote USA")
        self.assertNotIn("What we offer", vs[0].description)                   # empty section dropped
        self.assertNotIn("Responsibilities", vs[1].description)

    async def test_wrong_token_is_permanent(self):
        url = ComeetAdapter().candidate_urls(company(PLUS500))[0]
        with self.assertRaises(PermanentAdapterError):
            await get_adapter("comeet").fetch(MapClient({url: Resp(400, {"error": "bad token"})}), company(PLUS500))

    def test_fallbacks(self):
        vs = ComeetAdapter().parse([
            {"uid": "AA.001", "name": "Dev", "url_comeet_hosted_page": "https://www.comeet.com/jobs/x/AA.001",
             "location": {"city": "Limassol", "country": "CY", "is_remote": False}, "workplace_type": "Hybrid"},
            {"uid": "AA.002", "name": "Remote dev", "url_active_page": "https://x.test/2",
             "location": {"name": "Anywhere", "is_remote": True}},
            {"uid": "AA.003", "name": "", "url_active_page": "https://x.test/3"},          # no title: skipped
            {"uid": "AA.004", "name": "No url"},                                            # no url: skipped
        ])
        self.assertEqual([(v.external_id, v.location, v.work_mode) for v in vs],
                         [("AA.001", "Limassol, CY", "hybrid"), ("AA.002", "Anywhere", "remote")])
        self.assertEqual(vs[0].url, "https://www.comeet.com/jobs/x/AA.001")

    def test_unexpected_payload(self):
        with self.assertRaises(AdapterError):
            ComeetAdapter().parse({"error": "x"})


if __name__ == "__main__":
    unittest.main()

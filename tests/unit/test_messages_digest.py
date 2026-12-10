import json
import unittest

from kvak_common.digest import build_digest, format_line, short_location
from kvak_common.messages import InvalidMessage, RunCompleted, ScanCompany

RUN = "5f0c1c2e-8f43-4c2b-9a53-2b6a1f0d7e11"


class MessagesTest(unittest.TestCase):
    def test_roundtrip(self):
        m = ScanCompany(RUN, 7)
        self.assertEqual(ScanCompany.from_bytes(m.to_bytes()), m)
        r = RunCompleted(RUN)
        self.assertEqual(RunCompleted.from_bytes(r.to_bytes()), r)

    def test_unknown_fields_are_ignored(self):
        data = json.dumps({"run_id": RUN, "company_id": 1, "added_in_v2": True}).encode()
        self.assertEqual(ScanCompany.from_bytes(data).company_id, 1)

    def test_invalid_messages(self):
        bad = [b"not json", b"[]", b"{}", json.dumps({"run_id": "nope", "company_id": 1}).encode(),
               json.dumps({"run_id": RUN}).encode(), json.dumps({"run_id": RUN, "company_id": "1"}).encode(),
               json.dumps({"run_id": RUN, "company_id": True}).encode()]
        for data in bad:
            with self.assertRaises(InvalidMessage, msg=data):
                ScanCompany.from_bytes(data)
        with self.assertRaises(InvalidMessage):
            RunCompleted.from_bytes(b"{}")


class DigestTest(unittest.TestCase):
    row = {"company": "R&D <Co>", "title": "Dev <b>", "location": "Limassol", "work_mode": "remote",
           "url": 'http://x/?a=1&b="2"'}

    def test_html_is_escaped(self):
        line = format_line(self.row)
        self.assertIn("R&amp;D &lt;Co&gt;", line)
        self.assertIn("Dev &lt;b&gt;", line)
        self.assertIn("a=1&amp;b=&quot;2&quot;", line)
        self.assertIn("(Limassol) [remote]", line)

    def test_optional_fields(self):
        line = format_line({"company": "A", "title": "T", "url": "http://x", "location": None, "work_mode": None})
        self.assertEqual(line, '• <b>A</b>: <a href="http://x">T</a>')

    def test_short_digest_is_one_message(self):
        msgs = build_digest([self.row] * 3, "Новые вакансии: 3")
        self.assertEqual(len(msgs), 1)
        self.assertTrue(msgs[0].startswith("Новые вакансии: 3"))

    def test_long_digest_is_split_without_cutting_lines(self):
        rows = [dict(self.row, title=f"Vacancy number {i} " + "x" * 100) for i in range(100)]
        msgs = build_digest(rows, "Header", max_len=1000)
        self.assertGreater(len(msgs), 5)
        self.assertTrue(all(len(m) <= 1000 for m in msgs))
        self.assertEqual(sum(m.count("<a href") for m in msgs), 100)      # nothing lost
        self.assertTrue(all(m.count("<a ") == m.count("</a>") for m in msgs))   # no cut tags




class ShortLocationTest(unittest.TestCase):
    def test_short_lists_stay(self):
        self.assertEqual(short_location("Limassol, Cyprus"), "Limassol, Cyprus")
        self.assertEqual(short_location("Cyprus; Remote; Russia"), "Cyprus; Remote; Russia")

    def test_long_lists_are_cut_with_cyprus_first(self):
        loc = "United Kingdom; Brazil; Ireland; Peru; Cyprus; Poland"
        self.assertEqual(short_location(loc), "Cyprus, United Kingdom +4")
        self.assertEqual(short_location("A; B; C; D"), "A, B +2")
        line = format_line({"company": "Payward", "title": "Rust Engineer", "url": "https://x", "location": loc})
        self.assertIn("(Cyprus, United Kingdom +4)", line)


if __name__ == "__main__":
    unittest.main()

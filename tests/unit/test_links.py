import unittest
from urllib.parse import parse_qs, urlsplit

from kvak_common.digest import format_line
from kvak_common.links import add_links, sign, tracked_url

URL = "https://boards.greenhouse.io/acme/jobs/1?gh_src=x&a=b"


class LinksTest(unittest.TestCase):
    def test_tracked_url(self):
        u = tracked_url(42, URL, "secret")
        parts = urlsplit(u)
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "kvak.me", "/j/42"))
        q = parse_qs(parts.query)
        self.assertEqual(q["u"], [URL])
        self.assertEqual(q["s"], [sign("secret", 42, URL)])
        self.assertEqual(len(q["s"][0]), 22)

    def test_signature_depends_on_id_url_and_secret(self):
        base = sign("secret", 42, URL)
        self.assertNotEqual(base, sign("secret", 43, URL))
        self.assertNotEqual(base, sign("secret", 42, URL + "x"))
        self.assertNotEqual(base, sign("other", 42, URL))

    def test_plain_url_without_secret_or_id(self):
        self.assertEqual(tracked_url(42, URL, ""), URL)
        self.assertEqual(tracked_url(None, URL, "secret"), URL)
        self.assertEqual(tracked_url(42, "mailto:x@y", "secret"), "mailto:x@y")

    def test_digest_line_uses_the_link(self):
        rows = add_links([{"vacancy_id": 7, "company": "A", "title": "T", "url": URL}], "secret")
        line = format_line(rows[0])
        self.assertIn('href="https://kvak.me/j/7?u=', line)
        self.assertIn("&amp;s=", line)


if __name__ == "__main__":
    unittest.main()

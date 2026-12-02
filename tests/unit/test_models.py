import unittest

from kvak_common.models import Vacancy


def vac(**kw):
    base = dict(external_id="1", title="Dev", url="http://x", location="Limassol", description="Text")
    base.update(kw)
    return Vacancy(**base)


class ContentHashTest(unittest.TestCase):
    def test_same_content_same_hash(self):
        self.assertEqual(vac().content_hash(), vac().content_hash())

    def test_whitespace_changes_do_not_change_hash(self):
        self.assertEqual(vac(description="a  b\n c").content_hash(), vac(description="a b c").content_hash())

    def test_real_changes_change_hash(self):
        self.assertNotEqual(vac().content_hash(), vac(description="Other").content_hash())
        self.assertNotEqual(vac().content_hash(), vac(title="Senior Dev").content_hash())
        self.assertNotEqual(vac().content_hash(), vac(work_mode="remote").content_hash())

    def test_url_and_external_id_not_part_of_hash(self):
        self.assertEqual(vac().content_hash(), vac(url="http://y", external_id="2").content_hash())


if __name__ == "__main__":
    unittest.main()

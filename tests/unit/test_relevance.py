import unittest

from bot.commands import parse_command
from kvak_common.relevance import is_relevant

# (location, work_mode) pairs taken from real vacancies
KEEP = [
    ("Limassol, CY", None), ("Limassol, Limassol, Cyprus", "hybrid"), ("Cyprus, Ypsonas", "onsite"),
    ("Nicosia", None), ("Paphos, Paphos, Cyprus", None), ("Limassol, CY; Tbilisi, GE", None),
    ("Limassol, or Pireaus, Cyprus", None), ("Cyprus - Remote; Hong Kong - Remote", "remote"),
    ("Kraków, Lesser Poland Voivodeship, Poland; Limassol, Limassol, Cyprus", "remote"),
    ("Home based - Worldwide", None), ("Home based - EMEA", None),
    ("Home Based - Americas; Home based - EMEA", None), ("Home based - EMEA; Office Based - London, UK", None),
    ("Remote, Europe", "remote"), ("Remote Europe", "hybrid"), ("Remote EU", "remote"), ("Remote", "remote"),
    ("Remote", None), ("Remote job", "remote"), ("Remote; Tbilisi", "remote"),
    ("Remote or from one of the company’s offices.", "remote"), ("Remote or from one of our offices.", "remote"),
    (None, "remote"), ("", "remote"),
]
DROP = [
    ("Tallinn, Estonia", None), ("London", None), ("Europe", None), ("Dubai", "onsite"),
    ("Home Based - Americas", None), ("Home Based - APAC", None), ("Home Based - Shenzhen, China", None),
    ("United States", "remote"), ("Poland", "remote"), ("Remote USA", "remote"), ("United States - Remote", "remote"),
    ("Remote Canada", "remote"), ("Remote Turkey", "remote"), ("Remote - South Africa, Nigeria, Kenya", "remote"),
    ("Remote, within CIS region", "remote"), ("Czechia; Germany; Netherlands; Romania; Serbia", "remote"),
    ("Remote or from one of the company’s offices (Armenia, Georgia, Kazakhstan)", "remote"),
    ("Sydney", None), ("CYBER city", None), (None, None), (None, "hybrid"),
]


class RelevanceTest(unittest.TestCase):
    def test_kept(self):
        for loc, mode in KEEP:
            self.assertTrue(is_relevant(loc, mode), (loc, mode))

    def test_dropped(self):
        for loc, mode in DROP:
            self.assertFalse(is_relevant(loc, mode), (loc, mode))

    def test_no_location_falls_back_to_company_city(self):
        self.assertTrue(is_relevant(None, None, "Limassol"))
        self.assertFalse(is_relevant(None, None, "Warsaw"))
        self.assertFalse(is_relevant("London", None, "Limassol"))   # an explicit location wins


class BotCommandsTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_command("/start", "KvakBot"), "start")
        self.assertEqual(parse_command("/Stop extra words", "KvakBot"), "stop")
        self.assertEqual(parse_command("/start@kvakbot", "KvakBot"), "start")
        self.assertIsNone(parse_command("/start@OtherBot", "KvakBot"))
        self.assertIsNone(parse_command("hello", "KvakBot"))
        self.assertIsNone(parse_command("", "KvakBot"))
        self.assertIsNone(parse_command(None, "KvakBot"))
        self.assertIsNone(parse_command("/", "KvakBot"))


if __name__ == "__main__":
    unittest.main()

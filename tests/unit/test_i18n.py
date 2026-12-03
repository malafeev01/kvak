import unittest

from bot.commands import COMMANDS, TEXTS, format_companies, format_results, text
from kvak_common.i18n import digest_header, lang_of

ROW = {"company": "Acme", "title": "Python Developer", "url": "https://x/1", "location": "Limassol", "work_mode": None}


class LangTest(unittest.TestCase):
    def test_russian_only_for_ru_codes(self):
        for code in ("ru", "RU", "ru-RU"):
            self.assertEqual(lang_of(code), "ru", code)
        for code in ("en", "en-GB", "uk", "de", "", None):
            self.assertEqual(lang_of(code), "en", code)

    def test_digest_header(self):
        self.assertEqual(digest_header("ru", 3), "Новые вакансии: 3")
        self.assertEqual(digest_header("en", 3), "New jobs: 3")
        self.assertEqual(digest_header("en", 2, failed=1, total=50), "New jobs: 2 (could not scan 1 of 50 companies)")


class BotTextsTest(unittest.TestCase):
    def test_both_languages_have_every_text_and_command(self):
        self.assertEqual(set(TEXTS["ru"]), set(TEXTS["en"]))
        self.assertEqual([c for c, _ in COMMANDS["ru"]], [c for c, _ in COMMANDS["en"]])
        self.assertIn("Ribbit", text("en", "welcome"))
        self.assertIn("Ква", text("ru", "welcome"))

    def test_unknown_language_falls_back_to_english(self):
        self.assertEqual(text("de", "already"), TEXTS["en"]["already"])

    def test_english_search_results(self):
        self.assertIn("Nothing found", format_results("zzz", [], 0, "en")[0])
        self.assertIn("1 job", format_results("q", [ROW], 1, "en")[0])
        msgs = format_results("q", [ROW] * 2, 21, "en")
        self.assertIn("21 jobs", msgs[0])
        self.assertIn("Showing the 2 best matches", msgs[-1])

    def test_english_companies(self):
        rows = [{"name": "Acme", "careers_url": None, "open_count": 4}]
        self.assertIn("Watching 1 company. Matching open jobs: 4.", format_companies(rows, lang="en")[0])
        self.assertIn("за 1 компанией", format_companies(rows)[0])     # Russian stays the default


if __name__ == "__main__":
    unittest.main()

import unittest

from bot.commands import DESCRIPTIONS, SHORT_DESCRIPTIONS, TEXTS, parse_command


class PrivacyTest(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(parse_command("/deletedata", "KvakBot"), "deletedata")
        self.assertEqual(parse_command("/deletedata_confirm@KvakBot", "KvakBot"), "deletedata_confirm")
        self.assertEqual(parse_command("/privacy", "KvakBot"), "privacy")

    def test_texts_in_both_languages(self):
        for lang in ("ru", "en"):
            t = TEXTS[lang]
            self.assertEqual(set(TEXTS["ru"]), set(t))
            self.assertIn("/deletedata_confirm", t["deletedata_ask"])
            self.assertIn("https://kvak.me/privacy", t["privacy"])
            self.assertIn("/deletedata", t["help"])
            self.assertIn("https://kvak.me/privacy", t["help"])

    def test_profile_fits_telegram_limits(self):
        for lang in ("ru", "en"):
            self.assertLessEqual(len(DESCRIPTIONS[lang]), 512)
            self.assertLessEqual(len(SHORT_DESCRIPTIONS[lang]), 120)


if __name__ == "__main__":
    unittest.main()

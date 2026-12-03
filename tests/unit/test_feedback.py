import unittest
from datetime import datetime

from bot.commands import (FEEDBACK_PROMPTS, TEXTS, feedback_list_header, feedback_ref, format_admin_feedback,
                          is_feedback_prompt, parse_command)

ROW = {"id": 12, "chat_id": 5, "chat_type": "private", "user_id": 7, "username": "frog", "name": "Kermit <K>",
       "language": "en", "text": "Please add <Acme> https://acme.example/jobs", "created_at": datetime(2026, 12, 3, 15, 4)}


class FeedbackTest(unittest.TestCase):
    def test_command(self):
        self.assertEqual(parse_command("/feedback add Acme", "kvakcyprusbot"), "feedback")
        self.assertEqual(parse_command("/feedback@KvakCyprusBot", "kvakcyprusbot"), "feedback")

    def test_prompt_is_recognised_in_both_languages(self):
        for lang in ("ru", "en"):
            self.assertTrue(is_feedback_prompt(TEXTS[lang]["feedback_prompt"]))
            self.assertTrue(is_feedback_prompt(FEEDBACK_PROMPTS[lang] + "\n"))
        self.assertFalse(is_feedback_prompt("New jobs: 3"))
        self.assertFalse(is_feedback_prompt(None))

    def test_admin_copy_escapes_and_keeps_the_reference(self):
        copy = format_admin_feedback(ROW)
        self.assertIn("#fb12", copy)
        self.assertIn("@frog (Kermit &lt;K&gt;)", copy)
        self.assertIn("&lt;Acme&gt;", copy)
        self.assertEqual(feedback_ref(copy), 12)

    def test_group_author(self):
        self.assertIn("@frog (Kermit &lt;K&gt;), supergroup chat", format_admin_feedback(ROW | {"chat_type": "supergroup"}))
        self.assertIn("id 7", format_admin_feedback(ROW | {"username": None, "name": None}))

    def test_reference(self):
        self.assertEqual(feedback_ref("📝 #fb3 · @x · ru"), 3)
        self.assertIsNone(feedback_ref("New jobs: 3"))
        self.assertIsNone(feedback_ref(None))

    def test_list_header(self):
        self.assertIn("нет", feedback_list_header(0, 0))
        self.assertIn("Без ответа: 3.", feedback_list_header(3, 3))
        self.assertIn("последние 10", feedback_list_header(14, 10))

    def test_placeholder_fits_telegram_limit_after_cut(self):
        for lang in ("ru", "en"):
            self.assertTrue(TEXTS[lang]["feedback_placeholder"][:64])


if __name__ == "__main__":
    unittest.main()

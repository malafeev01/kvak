import unittest
from datetime import datetime

from bot.commands import (FEEDBACK_PROMPTS, TEXTS, feedback_list_header, feedback_ref, format_admin_feedback,
                          format_admin_stats,
                          is_feedback_prompt, parse_command, parse_start_source)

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


    def test_admin_stats(self):
        subs = dict(active=120, people=110, groups=10, ru=90, en=30, new_7d=15, new_30d=60, left_7d=2, left_30d=5)
        msg = format_admin_stats(subs, dict(today=4, d7=80, d30=310), [{"company": "A&B", "clicks": 40}], 2)
        for part in ("Подписчики: 120", "люди 110 · группы 10", "ru 90 · en 30", "+15 / −2", "+60 / −5",
                     "сегодня 4 · 7 дней 80 · 30 дней 310", "A&amp;B 40", "без ответа: 2 (/feedbacks)"):
            self.assertIn(part, msg)
        self.assertNotIn("топ", format_admin_stats(subs, dict(today=0, d7=0, d30=0), [], 0))
        msg = format_admin_stats(subs, dict(today=0, d7=0, d30=0), [], 0,
                                 [{"source": "threads", "active": 40, "new_30d": 12}, {"source": None, "active": 5, "new_30d": 0}])
        self.assertIn("threads: 40 · +12", msg)
        self.assertIn("без метки: 5 · +0", msg)

    def test_start_source(self):
        self.assertEqual(parse_start_source("Threads"), "threads")
        self.assertEqual(parse_start_source("site-linkedin_2"), "site-linkedin_2")
        self.assertEqual(parse_start_source("threads extra"), "threads")   # only the first word
        for bad in ("", "  ", "привет", "x" * 65, "<script>"):
            self.assertIsNone(parse_start_source(bad))


if __name__ == "__main__":
    unittest.main()

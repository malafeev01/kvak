import unittest

from bot.commands import command_args, format_companies, format_results, like_pattern, parse_command, parse_query, rank_results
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


class BotSearchTest(unittest.TestCase):
    def test_parse_query(self):
        self.assertEqual(parse_query("Senior  Python"), ["senior", "python"])
        self.assertEqual(parse_query("C++ / C# .NET node.js"), ["c++", "c#", "net", "node.js"])
        self.assertEqual(parse_query("a, b; dev dev"), ["dev"])
        self.assertEqual(parse_query("Разработчик"), ["разработчик"])
        self.assertEqual(len(parse_query("one two three four five six seven")), 5)
        self.assertEqual(parse_query("!!! ?"), [])

    def test_command_args(self):
        self.assertEqual(command_args("/search senior python"), "senior python")
        self.assertEqual(command_args("/search"), "")

    def test_like_pattern_is_literal(self):
        self.assertEqual(like_pattern("100%_x"), "%100\\%\\_x%")

    def test_rare_word_in_title_ranks_first(self):
        # query "senior python": "senior" is in most titles, "python" in few
        rows = [{"title": f"Senior {i}", "hits": [True, False], "first_seen_at": 10} for i in range(5)]
        rows.append({"title": "Python Developer", "hits": [False, True], "first_seen_at": 1})
        rows.append({"title": "Senior Python", "hits": [True, True], "first_seen_at": 0})
        ranked = [r["title"] for r in rank_results(rows)]
        self.assertEqual(ranked[:2], ["Senior Python", "Python Developer"])
        self.assertEqual(rank_results([]), [])

    def test_format_results(self):
        row = {"company": "Wargaming", "title": "Python <Dev>", "location": "Nicosia", "work_mode": None,
               "url": "https://x/1"}
        msgs = format_results("python <b>", [row] * 2, 21)
        self.assertIn("«python &lt;b&gt;»: 21 вакансия", msgs[0])
        self.assertIn("Python &lt;Dev&gt;", msgs[0])
        self.assertIn("Показаны 2", msgs[-1])
        self.assertIn("ничего не нашлось", format_results("zzz", [], 0)[0])
        self.assertIn("3 вакансии", format_results("q", [row] * 3, 3)[0])
        self.assertIn("12 вакансий", format_results("q", [row] * 12, 12)[0])


class BotCompaniesTest(unittest.TestCase):
    def test_format_companies(self):
        rows = [{"name": "A&B", "careers_url": "https://a.b/?x=1&y=2", "open_count": 3},
                {"name": "NoSite", "careers_url": None, "open_count": 0}]
        msg = format_companies(rows)
        self.assertEqual(len(msg), 1)
        self.assertIn("Слежу за 2 компаниями. Открыто подходящих вакансий: 3.", msg[0])
        self.assertIn('<a href="https://a.b/?x=1&amp;y=2">A&amp;B</a>: 3', msg[0])
        self.assertIn("• NoSite: 0", msg[0])
        self.assertIn("за 1 компанией", format_companies(rows[:1])[0])

    def test_split_long_list(self):
        rows = [{"name": f"Company {i}", "careers_url": "https://example.com/" + "x" * 80, "open_count": i}
                for i in range(100)]
        msgs = format_companies(rows)
        self.assertGreater(len(msgs), 1)
        self.assertTrue(all(len(m) <= 3800 for m in msgs))
        self.assertEqual(sum(m.count("• ") for m in msgs), 100)


if __name__ == "__main__":
    unittest.main()

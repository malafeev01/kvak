import unittest

from kvak_common.text import html_to_text


class HtmlToTextTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(html_to_text(None), "")
        self.assertEqual(html_to_text(""), "")

    def test_escaped_html_from_greenhouse(self):
        src = "&lt;p&gt;Hello&lt;/p&gt;&lt;p&gt;World&lt;/p&gt;"
        self.assertEqual(html_to_text(src), "Hello\nWorld")

    def test_lists_become_bullets(self):
        self.assertEqual(html_to_text("<ul><li>Angular</li><li>RxJS</li></ul>"), "- Angular\n- RxJS")

    def test_paragraph_inside_list_item(self):
        self.assertEqual(html_to_text("<ul><li><p>Angular</p></li></ul>"), "- Angular")

    def test_entities_and_nbsp(self):
        self.assertEqual(html_to_text("<p>R&amp;D&nbsp;team</p>"), "R&D team")

    def test_scripts_and_styles_dropped(self):
        self.assertEqual(html_to_text("<style>p{}</style><p>Hi</p><script>x()</script>"), "Hi")

    def test_empty_blocks_do_not_create_blank_lines(self):
        self.assertEqual(html_to_text("<p>a</p><p></p><p></p><p></p><p>b</p>"), "a\nb")


if __name__ == "__main__":
    unittest.main()

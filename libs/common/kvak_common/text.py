"""HTML -> plain text for vacancy descriptions (stdlib only)."""
import html
import re
from html.parser import HTMLParser
from typing import Optional

_BLOCK = {"p", "div", "br", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
          "section", "article", "tr", "table", "hr"}
_SKIP = {"script", "style"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def _newline(self) -> None:
        """Start a new line, but never emit two line breaks in a row."""
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        elif tag == "li":
            self._newline()
            self.parts.append("- ")
        elif tag in _BLOCK:
            self._newline()

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "li" or tag in _BLOCK:
            self._newline()

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(value: Optional[str]) -> str:
    if not value:
        return ""
    s = value
    # Greenhouse returns HTML escaped as entities: "&lt;p&gt;..."
    if "<" not in s and "&lt;" in s:
        s = html.unescape(s)
    parser = _TextExtractor()
    parser.feed(s)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"(?m)^-\n+(?=\S)", "- ", text)   # "<li><p>x</p></li>" -> "- x"
    return re.sub(r"\n{3,}", "\n\n", text).strip()

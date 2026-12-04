from __future__ import annotations

import html as htmllib
import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from ..pages import get_html
from .base import SiteScraper

BASE = "https://fanzino.com"
_RECORD = re.compile(r'<div id="rec\d+"')
_TEXT = re.compile(r"field='tn_text_\d+'>(.*?)</div>", re.S)
_LINK = re.compile(r'<a\b[^>]*\bhref="/([a-z0-9_-]{1,60})"')
_PLACE = re.compile(r"\b(cyprus|limassol|nicosia|larnaca|paphos|remote|hybrid)\b", re.I)
_CARD_TITLE = re.compile(r'field="li_title__\d+">(.*?)</div>', re.S)
_CARD_DESCR = re.compile(r'field="li_descr__\d+">(.*?)</div>\s*</div>', re.S)


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ").split())


class FanzinoSite(SiteScraper):
    """fanzino.com (game studio, Limassol), a Tilda site.

    /careers: one Tilda record (<div id="rec…">) per job, holding two text atoms (title, place) and a
    single button linking the job page (/golangdev, …). Menus have several links and text blocks
    none, so a record with exactly one internal link, a place-like text and a title is a job. The
    slug is the id. Job page: Tilda cards (t846), each a heading (Key Responsibilities,
    Requirements, …) and a bullet list, joined into the description. One extra request per job.
    """

    key = "fanzino"
    url = f"{BASE}/careers"

    def parse_list(self, html: str) -> list[tuple[str, str, str]]:
        if "tn_text_" not in html:
            raise AdapterError("Fanzino: no Tilda text blocks on /careers (layout changed?)")
        jobs: dict[str, tuple[str, str, str]] = {}
        for record in _RECORD.split(html)[1:]:
            links = set(_LINK.findall(record))
            texts = [t for t in (_text(x) for x in _TEXT.findall(record)) if t]
            if len(links) != 1 or len(texts) < 2:
                continue
            places = [t for t in texts if len(t) <= 60 and _PLACE.search(t)]
            titles = [t for t in texts if t not in places and len(t) <= 120]
            if places and titles:
                slug = links.pop()
                jobs.setdefault(slug, (slug, titles[0], places[0]))
        return list(jobs.values())

    def parse_description(self, html: str) -> Optional[str]:
        parts = []
        for title, body in zip(_CARD_TITLE.findall(html), _CARD_DESCR.findall(html)):
            heading, text = _text(title), html_to_text(body)
            if text:
                parts.append(f"{heading}\n{text}" if heading else text)
        return "\n\n".join(parts) or None

    async def fetch(self, client) -> list[Vacancy]:
        jobs = self.parse_list(await get_html(client, self.url))

        async def one(job: tuple[str, str, str]) -> Vacancy:
            slug, title, place = job
            page = f"{BASE}/{slug}"
            return Vacancy(external_id=slug, title=title, url=page, location=place,
                           work_mode=guess_work_mode(title, place),
                           description=self.parse_description(await get_html(client, page)))

        return await self.details(one, jobs)

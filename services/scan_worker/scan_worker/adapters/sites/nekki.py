from __future__ import annotations

import html as htmllib
import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from ..pages import get_html
from .base import SiteScraper

BASE = "https://nekki.com"
_ITEM = re.compile(r'<li class="vacations-tab__item"[^>]*>\s*<a href="https://nekki\.com/vacancy/([a-z0-9-]{1,100})/"'
                   r'[^>]*>\s*<span class="link__text">(.*?)</span>', re.S)
_ACCENT = re.compile(r'<b class="link__accent">(.*?)</b>(.*)', re.S)
_REQUIREMENTS = re.compile(r'<section class="requirements"[^>]*>(.*?)</section>', re.S)


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ").split())


class NekkiSite(SiteScraper):
    """nekki.com (Shadow Fight, Vector; Limassol), WordPress.

    The home page has the open positions in tabs (one tab per department plus "all", so a job appears
    several times): <li class="vacations-tab__item"><a href="/vacancy/<slug>/"><span class="link__text">
    <b class="link__accent">Title,</b> Remote</span>. The slug is the id, the text after the title is
    the place. Job page: <section class="requirements"> holds the intro, responsibilities, requirements
    and conditions, used as the description. One extra request per job. (/*? URLs are disallowed in
    robots.txt; the home page and /vacancy/ pages are not.)
    """

    key = "nekki"
    url = f"{BASE}/"

    def parse_list(self, html: str) -> list[tuple[str, str, Optional[str]]]:
        if "vacations-tab" not in html:
            raise AdapterError("Nekki: no vacancies block on nekki.com (layout changed?)")
        jobs: dict[str, tuple[str, str, Optional[str]]] = {}
        for slug, text in _ITEM.findall(html):
            accent = _ACCENT.search(text)
            if accent:
                title, place = _text(accent.group(1)).rstrip(","), _text(accent.group(2)).lstrip(", ")
            else:
                title, place = _text(text), ""
            if title:
                jobs.setdefault(slug, (slug, title, place or None))
        return list(jobs.values())

    def parse_description(self, html: str) -> Optional[str]:
        block = _REQUIREMENTS.search(html)
        if not block:
            return None
        body = re.sub(r'<h2 class="[^"]*visually-hidden[^"]*">.*?</h2>', "", block.group(1), flags=re.S)
        return html_to_text(body) or None

    async def fetch(self, client) -> list[Vacancy]:
        jobs = self.parse_list(await get_html(client, self.url))

        async def one(job: tuple[str, str, Optional[str]]) -> Vacancy:
            slug, title, place = job
            page = f"{BASE}/vacancy/{slug}/"
            return Vacancy(external_id=slug, title=title, url=page, location=place,
                           work_mode=guess_work_mode(place, title),
                           description=self.parse_description(await get_html(client, page)))

        return await self.details(one, jobs)

from __future__ import annotations

import html as htmllib
import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError
from ..pages import elements, get_html, inner_html
from .base import SiteScraper

BASE = "https://axlebolt.com"
_LINK = re.compile(r'<a href="/vacancies/([a-z0-9-]{1,80}/[A-Za-z0-9-]{1,80})/"[^>]*class="vacancy__content__el__tittle"'
                   r'[^>]*>(.*?)</a>', re.S)
_SUBTITLE = re.compile(r'<span class="vacancy__content__el__subtittle">(.*?)</span>', re.S)
_MODES = {"удаленно": "remote", "удалённо": "remote", "в офисе": "onsite", "гибрид": "hybrid", "гибридно": "hybrid"}


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ").split())


class AxleboltSite(SiteScraper):
    """axlebolt.com (Standoff 2; offices in Limassol and Almaty), HostCMS, server-rendered.

    /vacancies/ (the Russian version: the English one misses some jobs; titles are in English in both)
    lists <div class="vacancy__content__el"> with a link /vacancies/<category>/<slug>/ (the path is the
    id) and "<department> / Удаленно|В офисе". The office of an on-site job is not named anywhere (Limassol
    or Almaty), so it gets no location and the company city applies; a remote job is "Remote". Job page:
    <div class="vacancy__content__description"> (team intro, tasks, skills, benefits). One request per job.
    """

    key = "axlebolt"
    url = f"{BASE}/vacancies/"

    def parse_list(self, html: str) -> list[dict]:
        if "vacancy__content" not in html:
            raise AdapterError("Axlebolt: no vacancy list on /vacancies/ (layout changed?)")
        jobs: dict[str, dict] = {}
        for card in elements(html, "vacancy__content__el"):
            link = _LINK.search(card)
            if not link or not _text(link.group(2)):
                continue
            sub = _SUBTITLE.search(card)
            parts = [p.strip() for p in _text(sub.group(1)).split("/")] if sub else []
            mode = _MODES.get(parts[-1].lower()) if len(parts) > 1 else None
            jobs.setdefault(link.group(1), {
                "path": link.group(1), "title": _text(link.group(2)), "mode": mode,
                "department": parts[0] if len(parts) > 1 and parts[0] else None})
        return list(jobs.values())

    def parse_description(self, html: str) -> Optional[str]:
        block = inner_html(html, "vacancy__content__description")
        return (html_to_text(block) or None) if block else None

    async def fetch(self, client) -> list[Vacancy]:
        jobs = self.parse_list(await get_html(client, self.url))

        async def one(job: dict) -> Vacancy:
            page = f"{BASE}/vacancies/{job['path']}/"
            return Vacancy(external_id=job["path"], title=job["title"], url=page,
                           location="Remote" if job["mode"] == "remote" else None, work_mode=job["mode"],
                           department=job["department"],
                           description=self.parse_description(await get_html(client, page)))

        return await self.details(one, jobs)

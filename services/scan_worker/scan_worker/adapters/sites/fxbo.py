from __future__ import annotations

import html as htmllib
import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode, join_locations
from ..pages import elements, get_html, inner_html
from .base import SiteScraper

BASE = "https://careers.fxbo.com"
_HREF = re.compile(r"href=\"/careers/(\d+)\"")
_DIVISION = re.compile(r"data-division=\"([^\"]*)\"")
_TITLE = re.compile(r"<div class=\"vacancy-item-title\">(.*?)</div>", re.S)
_TAG = re.compile(r"<div class=\"tag[^\"]*\">(.*?)</div>", re.S)


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


class FxboSite(SiteScraper):
    """careers.fxbo.com (FX Back Office), server-rendered.

    /careers: <a class="vacancy-item" href="/careers/{id}" data-division="cyprus,remote,russia"> with the
    title and a department tag, inside <div id="careers-list">. Description: <div class="text-content">
    on the job page, one extra request per job.
    """

    key = "fxbo"
    url = f"{BASE}/careers"

    def parse_list(self, html: str) -> list[dict]:
        if 'id="careers-list"' not in html:
            raise AdapterError("FXBO: no careers list on the page (layout changed?)")
        rows = []
        for card in elements(html, "vacancy-item", tag="a"):
            href, title = _HREF.search(card), _TITLE.search(card)
            if not href or not title or not _text(title.group(1)):
                continue
            division = _DIVISION.search(card)
            places = [p.strip().title() for p in (division.group(1) if division else "").split(",")]
            tag = _TAG.search(card)
            rows.append({"id": href.group(1), "title": _text(title.group(1)),
                         "location": join_locations(places),
                         "department": _text(tag.group(1)) if tag else None})
        return rows

    def build(self, row: dict, html: str) -> Vacancy:
        description = inner_html(html, "text-content")
        if description is None:
            raise AdapterError(f"FXBO: no description block on job {row['id']} (layout changed?)")
        return Vacancy(
            external_id=row["id"], title=row["title"], url=f"{BASE}/careers/{row['id']}",
            location=row["location"], work_mode=guess_work_mode(row["location"], row["title"]),
            department=row["department"] or None, description=html_to_text(description) or None,
        )

    async def fetch(self, client) -> list[Vacancy]:
        rows = self.parse_list(await get_html(client, self.url))

        async def one(row: dict) -> Optional[Vacancy]:
            return self.build(row, await get_html(client, f"{BASE}/careers/{row['id']}"))

        return await self.details(one, rows)

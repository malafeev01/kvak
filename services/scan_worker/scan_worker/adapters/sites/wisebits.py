from __future__ import annotations

import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from ..pages import get_html, next_data
from .base import SiteScraper

BASE = "https://wisebits.com"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,150}$")


class WisebitsSite(SiteScraper):
    """wisebits.com (Next.js pages router).

    Home page: __NEXT_DATA__ props.pageProps.vacancies = [{id, title, slug, status}] (no description).
    Job page /vacancies/{id}-{slug}: props.pageProps.vacancy.content (HTML). One extra request per
    vacancy (~20). No location in the data: the offices are Limassol and Barcelona.
    (robots.txt disallows /api/*, so the pages are read, not the API behind them.)
    """

    key = "wisebits"
    url = f"{BASE}/"

    def parse_list(self, html: str) -> list[dict]:
        rows = ((next_data(html).get("props") or {}).get("pageProps") or {}).get("vacancies")
        if not isinstance(rows, list):
            raise AdapterError("WiseBits: no vacancies list in __NEXT_DATA__ (layout changed?)")
        return [r for r in rows if isinstance(r, dict) and r.get("status") is not False
                and str(r.get("id", "")).isdigit() and (r.get("title") or "").strip()
                and _SLUG.match(str(r.get("slug") or ""))]

    def build(self, row: dict, html: str) -> Vacancy:
        vacancy = ((next_data(html).get("props") or {}).get("pageProps") or {}).get("vacancy") or {}
        title = " ".join(row["title"].split())
        return Vacancy(
            external_id=str(row["id"]), title=title, url=f"{BASE}/vacancies/{row['id']}-{row['slug']}",
            work_mode=guess_work_mode(title),
            description=html_to_text(vacancy.get("content")) or None,
        )

    async def fetch(self, client) -> list[Vacancy]:
        rows = self.parse_list(await get_html(client, self.url))

        async def one(row: dict) -> Optional[Vacancy]:
            return self.build(row, await get_html(client, f"{BASE}/vacancies/{row['id']}-{row['slug']}"))

        return await self.details(one, rows)

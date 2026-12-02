from __future__ import annotations

import re
from typing import Any, Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, get_json, guess_work_mode
from .base import SiteScraper

BASE = "https://www.nexters.com"
API = f"{BASE}/back/api/vacancies"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,150}$")


class NextersSite(SiteScraper):
    """Nexters (GDEV) JSON:API used by nexters.com/careers:
      GET /back/api/vacancies          -> data[] {id, attributes: {slug, title, category_name}}  (no description)
      GET /back/api/vacancies/{slug}   -> data.attributes.description (HTML)

    Job page: /careers/?vacancy={slug} (the careers page opens the role from the query string).
    One extra request per vacancy (~10). The API has no location: offices are Cyprus, Armenia,
    Kazakhstan or remote, as every description says.
    """

    key = "nexters"
    url = API

    def parse_list(self, payload: Any) -> list[dict]:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise AdapterError("Nexters: no 'data' list in the vacancies answer")
        rows = []
        for item in data:
            attrs = (item or {}).get("attributes") or {}
            if item.get("id") and (attrs.get("title") or "").strip() and _SLUG.match(str(attrs.get("slug") or "")):
                rows.append({"id": str(item["id"]), **attrs})
        return rows

    def build(self, row: dict, detail: Any) -> Vacancy:
        data = detail.get("data") if isinstance(detail, dict) else None
        attrs = (data.get("attributes") if isinstance(data, dict) else None) or {}
        title = row["title"].strip()
        return Vacancy(
            external_id=row["id"], title=title, url=f"{BASE}/careers/?vacancy={row['slug']}",
            work_mode=guess_work_mode(title),
            department=(row.get("category_name") or "").strip() or None,
            description=html_to_text(attrs.get("description")) or None,
        )

    async def fetch(self, client) -> list[Vacancy]:
        rows = self.parse_list(await get_json(client, API))

        async def one(row: dict) -> Optional[Vacancy]:
            return self.build(row, await get_json(client, f"{API}/{row['slug']}"))

        return await self.details(one, rows)

from __future__ import annotations

import json
import re
from typing import Any, Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError
from ..pages import get_html
from .base import SiteScraper

BASE = "https://careers.my.games"
_NUXT = re.compile(r'<script[^>]*\bid="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
# town_id -> place. The town names are loaded by the browser from a separate call; every job seen so far has
# town 398, and the job texts say "Work remotely from all around the world". A new town id gets no location
# (and "remote" only if the text says so), so it is visible in the data instead of being guessed.
_TOWNS = {398: "Remote"}
_REMOTE_TEXT = re.compile(r"\bwork remotely\b|\bremote\b", re.I)


def nuxt_records(html: str, required: set[str]) -> list[dict]:
    """Nuxt 3 serialises its state as one flat JSON array where objects hold indexes into that array.
    Returns every object that has all `required` keys, with its scalar fields resolved."""
    m = _NUXT.search(html)
    if not m:
        return []
    try:
        flat = json.loads(m.group(1))
    except ValueError:
        return []
    if not isinstance(flat, list):
        return []

    def scalar(ref: Any) -> Any:
        if isinstance(ref, int) and not isinstance(ref, bool) and 0 <= ref < len(flat):
            value = flat[ref]
            return value if not isinstance(value, (list, dict)) else None
        return None

    return [{k: scalar(ref) for k, ref in item.items()} for item in flat
            if isinstance(item, dict) and required <= item.keys()]


class MyGamesSite(SiteScraper):
    """careers.my.games (MY.GAMES: War Robots, Rush Royale; hubs in Cyprus, Armenia, UAE, Serbia), Nuxt.

    /all is server-rendered: its __NUXT_DATA__ holds every open job as {id, job_title, town_id,
    speciality_id}. The job page /<id> holds {id, job_title, header, body, requirements, conditions}
    (HTML), joined into the description. One extra request per job. careers.my.games has no robots.txt.
    """

    key = "mygames"
    url = f"{BASE}/all"

    def parse_list(self, html: str) -> list[dict]:
        rows = nuxt_records(html, {"id", "job_title", "town_id"})
        if not rows and "jobs-search-full-list" not in html:
            raise AdapterError("MY.GAMES: no job list on careers.my.games/all (layout changed?)")
        jobs: dict[int, dict] = {}
        for row in rows:
            if isinstance(row["id"], int) and isinstance(row["job_title"], str) and row["job_title"].strip():
                jobs.setdefault(row["id"], row)
        return list(jobs.values())

    def parse_job(self, html: str, job_id: int) -> Optional[dict]:
        for row in nuxt_records(html, {"id", "job_title", "body"}):
            if row["id"] == job_id:
                return row
        return None

    def build(self, row: dict, detail: Optional[dict]) -> Vacancy:
        detail = detail or {}
        parts = [html_to_text(detail.get(k) or "") for k in ("header", "body", "requirements", "conditions")]
        description = "\n\n".join(p for p in parts if p) or None
        place = _TOWNS.get(row.get("town_id"))
        remote = place == "Remote" or bool(description and _REMOTE_TEXT.search(description))
        return Vacancy(external_id=str(row["id"]), title=row["job_title"].strip(), url=f"{BASE}/{row['id']}",
                       location=place, work_mode="remote" if remote else None, description=description)

    async def fetch(self, client) -> list[Vacancy]:
        rows = self.parse_list(await get_html(client, self.url))

        async def one(row: dict) -> Vacancy:
            return self.build(row, self.parse_job(await get_html(client, f"{BASE}/{row['id']}"), row["id"]))

        return await self.details(one, rows)

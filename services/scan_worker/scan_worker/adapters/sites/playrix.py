from __future__ import annotations

import re
from typing import Any

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode, parse_dt, post_json
from .base import SiteScraper

BASE = "https://playrix.com"
API = f"{BASE}/api/v1/index.php"
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,150}$")    # e.g. "art-director-HS"
# (field, heading) in the order the job page shows them
_SECTIONS = (("roleAbout", None), ("detailText", None), ("responsibilities", "Responsibilities"),
             ("requirements", "Requirements"), ("preferred", "Nice to have"), ("ourStack", "Our stack"),
             ("weOffer", "We offer"))


class PlayrixSite(SiteScraper):
    """Playrix's own JSON API (the one playrix.com/job/open calls):
      POST /api/v1/index.php?action=job/getList        {"action": ..., "options": {"lang": "en"}}
      POST /api/v1/index.php?action=job/getSectionList  (department names)

    Plain GET on the same URL answers too, but with every description field empty, hence POST.
    Hidden postings (isHidden) are not shown on the site and are skipped. dateUpdate is the last
    edit, not the publication date; it is the only date the API has.
    """

    key = "playrix"
    url = f"{BASE}/job/open"

    async def _call(self, client, action: str) -> list:
        payload = await post_json(client, f"{API}?action={action}", {"action": action, "options": {"lang": "en"}})
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list) or payload.get("success") is not True:
            raise AdapterError(f"Playrix: unexpected answer to {action}")
        return items

    async def fetch(self, client) -> list[Vacancy]:
        jobs = await self._call(client, "job/getList")
        sections = await self._call(client, "job/getSectionList")
        return self.build(jobs, sections)

    def build(self, jobs: list, sections: list) -> list[Vacancy]:
        names = {s.get("id"): (s.get("name") or "").strip() for s in sections if isinstance(s, dict)}
        result = []
        for j in jobs:
            if not isinstance(j, dict) or j.get("isHidden"):
                continue
            code, title = str(j.get("code") or ""), (j.get("name") or "").strip()
            if j.get("id") is None or not title or not _CODE.match(code):
                continue
            parts = []
            for field, heading in _SECTIONS:
                text = html_to_text(j.get(field))
                if text:
                    parts.append(f"{heading}\n{text}" if heading else text)
            location = html_to_text(j.get("workFormat")).replace("\n", " ") or None
            result.append(Vacancy(
                external_id=str(j["id"]), title=title, url=f"{BASE}/job/open/{code}",
                location=location, work_mode=guess_work_mode(location, title),
                department=names.get(j.get("parentId")) or None,
                description="\n\n".join(parts) or None,
                posted_at=parse_dt(j.get("dateUpdate")),
            ))
        return result

    def parse(self, payload: Any) -> list[Vacancy]:
        raise NotImplementedError("Playrix uses its JSON API: use fetch()")

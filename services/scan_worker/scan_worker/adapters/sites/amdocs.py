from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, get_json, join_locations
from .base import SiteScraper

BASE = "https://jobs.amdocs.com"
SEARCH = f"{BASE}/api/pcsx/search?domain=amdocs.com&query=&location=Cyprus&start={{start}}"
DETAIL = f"{BASE}/api/pcsx/position_details?position_id={{id}}&domain=amdocs.com&hl=en"
MAX_PAGES = 10
_MODES = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}


class AmdocsCyprusSite(SiteScraper):
    """Amdocs careers (Eightfold), only the jobs its own search returns for location=Cyprus.

      GET /api/pcsx/search?domain=amdocs.com&location=Cyprus&start=N  -> data.positions[], data.count
      GET /api/pcsx/position_details?position_id=ID&domain=amdocs.com -> data.jobDescription (HTML)

    Both paths are allowed in jobs.amdocs.com/robots.txt (the older /api/apply/v2 answers 403).
    Amdocs has thousands of jobs worldwide, so the search is limited to Cyprus in code; the search
    includes "eligible remote" jobs, as on the site.
    """

    key = "amdocs-cyprus"
    url = SEARCH.format(start=0)

    def parse_page(self, payload: Any) -> tuple[list[dict], int]:
        data = payload.get("data") if isinstance(payload, dict) else None
        positions = data.get("positions") if isinstance(data, dict) else None
        if not isinstance(positions, list):
            raise AdapterError("Amdocs: no positions list in the search answer")
        rows = [p for p in positions if isinstance(p, dict) and str(p.get("id", "")).isdigit()
                and (p.get("name") or "").strip()]
        return rows, int(data.get("count") or 0)

    def build(self, row: dict, detail: Any) -> Vacancy:
        info = detail.get("data") if isinstance(detail, dict) else None
        info = info if isinstance(info, dict) else {}
        posted = row.get("postedTs")
        return Vacancy(
            external_id=str(row["id"]), title=row["name"].strip(),
            url=f"{BASE}/careers/job/{row['id']}",
            location=join_locations(row.get("locations") or []),
            work_mode=_MODES.get(str(row.get("workLocationOption") or "").lower()),
            department=(row.get("department") or "").strip() or None,
            description=html_to_text(info.get("jobDescription")) or None,
            posted_at=datetime.fromtimestamp(posted, tz=timezone.utc) if isinstance(posted, (int, float)) else None,
        )

    async def fetch(self, client) -> list[Vacancy]:
        rows: list[dict] = []
        seen: set[str] = set()
        start = 0
        for _ in range(MAX_PAGES):
            page, total = self.parse_page(await get_json(client, SEARCH.format(start=start)))
            rows.extend(r for r in page if str(r["id"]) not in seen)
            seen.update(str(r["id"]) for r in page)
            start += len(page)
            if not page or start >= total:
                break
        else:
            raise AdapterError(f"Amdocs: more than {MAX_PAGES} pages")

        async def one(row: dict) -> Optional[Vacancy]:
            return self.build(row, await get_json(client, DETAIL.format(id=row["id"])))

        return await self.details(one, rows)

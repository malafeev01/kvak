from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, NotFound, get_json, guess_work_mode, join_locations, map_limited,
                   parse_dt, validate_slug)
from .pages import get_html, next_data

HOST = "ats.rippling.com"
_MODES = {"REMOTE": "remote", "HYBRID": "hybrid", "ON_SITE": "onsite"}


def _place(loc: dict) -> str | None:
    city, country = (loc.get("city") or "").strip(), (loc.get("country") or "").strip()
    if city and country:
        return f"{city}, {country}"
    return (loc.get("name") or "").strip() or country or city or None


class RipplingAdapter(BaseAdapter):
    """https://ats.rippling.com/api/v2/board/{slug}/jobs   (board_token: the slug in ats.rippling.com/{slug}/jobs)

    The list is paginated and has no descriptions. A job with several locations comes as one item per location
    (same id), so items are merged by id. The description and creation date are only in the job page itself
    (Next.js __NEXT_DATA__ -> apiData.jobPost), hence one extra request per vacancy, like BambooHR.
    """

    ats_type = "rippling"
    page_size = 100
    max_pages = 20
    detail_concurrency = 5

    def candidate_urls(self, company: Company) -> list[str]:
        return [f"https://{HOST}/api/v2/board/{validate_slug(company.board_token)}/jobs"]

    @staticmethod
    def merge_items(items: list[dict]) -> list[dict]:
        """One entry per job id, with the locations of all its items (order of first appearance)."""
        merged: dict[str, dict] = {}
        for it in items:
            if not isinstance(it, dict) or not it.get("id") or not (it.get("name") or "").strip():
                continue
            job = merged.setdefault(str(it["id"]), {**it, "locations": []})
            for loc in it.get("locations") or []:
                if isinstance(loc, dict) and loc not in job["locations"]:
                    job["locations"].append(loc)
        return list(merged.values())

    @staticmethod
    def build(job: dict, page: dict | None) -> Vacancy:
        locs = job.get("locations") or []
        location = join_locations(_place(l) for l in locs)
        modes = {_MODES.get(l.get("workplaceType")) for l in locs} - {None}
        mode = modes.pop() if len(modes) == 1 else guess_work_mode(location, job.get("name"))
        dept = job.get("department")
        post = ((page or {}).get("props", {}).get("pageProps", {}).get("apiData", {}).get("jobPost")) or {}
        desc = post.get("description") if isinstance(post.get("description"), dict) else {}
        return Vacancy(
            external_id=str(job["id"]), title=job["name"].strip(), url=job["url"], location=location,
            work_mode=mode, department=(dept.get("name") if isinstance(dept, dict) else None) or None,
            description=html_to_text(desc.get("role")) or None, posted_at=parse_dt(post.get("createdOn")),
        )

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        base = self.candidate_urls(company)[0]
        items: list[dict] = []
        for page in range(self.max_pages):
            data = await get_json(client, f"{base}?page={page}&pageSize={self.page_size}")
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise AdapterError("unexpected Rippling payload: no 'items' list")
            items += data["items"]
            if page + 1 >= int(data.get("totalPages") or 1):
                break
        else:
            raise AdapterError(f"Rippling board has more than {self.max_pages} pages")
        jobs = self.merge_items(items)

        async def one(job: dict):
            url = job.get("url") or ""
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname != HOST:   # never follow a link to another host
                raise AdapterError(f"unexpected Rippling job url: {url!r}")
            try:
                page = next_data(await get_html(client, url))
            except NotFound:
                return None                 # closed between the two calls: the next run will notice
            if not page:
                raise AdapterError(f"no __NEXT_DATA__ in {url}")
            return self.build(job, page)

        built = await map_limited(one, jobs, self.detail_concurrency)
        return [v for v in built if v is not None]

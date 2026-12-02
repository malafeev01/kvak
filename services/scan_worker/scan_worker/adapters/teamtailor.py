from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlparse

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, get_json, guess_work_mode, host_from_token, join_locations, parse_dt

MAX_PAGES = 20
PAGE_SIZE = 50


class TeamtailorAdapter(BaseAdapter):
    """https://{company}.teamtailor.com/jobs.json   (JSON Feed 1.1 with a schema.org JobPosting per item)

    board_token is the subdomain ('capitalcom') or a custom career domain ('career.example.com').
    The feed is paginated through `next_url`. Remote/hybrid status exists only in /jobs.rss, so here the
    work mode comes from jobLocationType=TELECOMMUTE or from words in title/location.
    """

    ats_type = "teamtailor"

    def candidate_urls(self, company: Company) -> list[str]:
        host = host_from_token(company.board_token, "teamtailor.com")
        return [f"https://{host}/jobs.json?per_page={PAGE_SIZE}"]

    def parse(self, payload: Any) -> list[Vacancy]:
        return self.parse_page(payload)[0]

    def parse_page(self, payload: Any) -> tuple[list[Vacancy], Optional[str]]:
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise AdapterError("unexpected Teamtailor payload: no 'items' list")
        result = []
        for it in items:
            jp = it.get("_jobposting") or {}
            ident = (jp.get("identifier") or {}).get("value") or it.get("id")   # numeric id from the URL, else UUID
            title = (it.get("title") or "").strip()
            url = it.get("url")
            if not ident or not title or not url:
                continue
            raw_locs = jp.get("jobLocation") or []
            if isinstance(raw_locs, dict):
                raw_locs = [raw_locs]
            locations = []
            for jl in raw_locs:
                addr = (jl or {}).get("address") or {}
                locations.append(", ".join(p for p in (addr.get("addressLocality"), addr.get("addressCountry")) if p))
            location = join_locations(locations)
            mode = "remote" if jp.get("jobLocationType") == "TELECOMMUTE" else guess_work_mode(location, title)
            result.append(Vacancy(
                external_id=str(ident), title=title, url=url, location=location, work_mode=mode,
                description=html_to_text(it.get("content_html")) or None,
                posted_at=parse_dt(it.get("date_published") or jp.get("datePosted")),
            ))
        return result, payload.get("next_url")

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        url = self.candidate_urls(company)[0]
        host = urlparse(url).netloc.lower()
        allowed = {host}
        visited: set[str] = set()
        vacancies: list[Vacancy] = []
        for _ in range(MAX_PAGES):
            payload = await get_json(client, url)
            page, next_url = self.parse_page(payload)
            vacancies.extend(page)
            if not allowed - {host}:            # a custom domain may redirect: trust hosts the feed itself declares
                for key in ("feed_url", "home_page_url"):
                    declared = urlparse(payload.get(key) or "").netloc.lower()
                    if declared:
                        allowed.add(declared)
            if not next_url:
                return vacancies
            parsed = urlparse(next_url)
            if parsed.scheme != "https" or parsed.netloc.lower() not in allowed:
                raise AdapterError(f"next_url points outside the board host: {next_url}")
            if next_url in visited:
                raise AdapterError("pagination loop detected")
            visited.add(next_url)
            url = next_url
        raise AdapterError(f"more than {MAX_PAGES} pages")

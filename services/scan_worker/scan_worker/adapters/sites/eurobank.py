from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlsplit

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, post_json
from ..pages import get_html, inner_html
from .base import SiteScraper

HOST = "www.eurobank.cy"
API = f"https://{HOST}/api/Vacancies/VacanciesListFetchData"
PAGE_SIZE = 50
MAX_PAGES = 10


class EurobankCyprusSite(SiteScraper):
    """eurobank.cy (Eurobank Limited, formerly Hellenic Bank), Sitecore + a Vue widget.

    /en/group/open-vacancies renders an empty list; the widget POSTs {page, pageSize, departments,
    locations} to /api/Vacancies/VacanciesListFetchData and gets {hasError, data: {recordsCount,
    records: [{id, tag (department), title, hours, location (a Cyprus town), link: {url}}]}}.
    The API answers 500 without the session cookie (ASP.NET_SessionId) that the page sets, so the page
    is requested first; the client keeps the cookie. The date on a job page is the closing date, not the
    publication one, so posted_at stays empty. Description: <article class="b-article"> of the job page.
    """

    key = "eurobank-cyprus"
    url = f"https://{HOST}/en/group/open-vacancies"

    def parse_page(self, payload: Any) -> tuple[list[dict], int]:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or payload.get("hasError") or not isinstance(data.get("records"), list):
            raise AdapterError(f"Eurobank: unexpected vacancies answer: {str(payload)[:200]}")
        jobs = []
        for r in data["records"]:
            link = ((r.get("link") or {}).get("url") or "") if isinstance(r, dict) else ""
            parts = urlsplit(link)
            title = (r.get("title") or "").strip() if isinstance(r, dict) else ""
            if not title or not r.get("id") or parts.scheme != "https" or parts.hostname != HOST:
                continue                    # never follow a link to another host
            jobs.append({"id": str(r["id"]), "title": title, "url": link,
                         "location": (r.get("location") or "").strip() or None,
                         "department": (r.get("tag") or "").strip() or None})
        return jobs, int(data.get("recordsCount") or 0)

    def parse_description(self, html: str) -> Optional[str]:
        block = inner_html(html, "b-article", tag="article")
        return (html_to_text(block) or None) if block else None

    async def fetch(self, client) -> list[Vacancy]:
        if "vacanciesOpenData" not in await get_html(client, self.url):     # sets the session cookie
            raise AdapterError("Eurobank: no vacancies widget on the open-vacancies page (layout changed?)")
        jobs: dict[str, dict] = {}
        for page in range(1, MAX_PAGES + 1):
            body = {"page": page, "pageSize": PAGE_SIZE, "departments": [], "locations": []}
            records, total = self.parse_page(await post_json(client, API, body))
            for j in records:
                jobs.setdefault(j["id"], j)
            if not records or page * PAGE_SIZE >= total:
                break
        else:
            raise AdapterError(f"Eurobank: more than {MAX_PAGES} pages of vacancies")

        async def one(job: dict) -> Vacancy:
            return Vacancy(external_id=job["id"], title=job["title"], url=job["url"], location=job["location"],
                           department=job["department"],
                           description=self.parse_description(await get_html(client, job["url"])))

        return await self.details(one, list(jobs.values()))

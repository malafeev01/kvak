from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, guess_work_mode, parse_dt

GLOBAL_HOST = "https://boards-api.greenhouse.io"
EU_HOST = "https://boards-api.eu.greenhouse.io"


class GreenhouseAdapter(BaseAdapter):
    """https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"""

    ats_type = "greenhouse"

    def candidate_urls(self, company: Company) -> list[str]:
        hosts = [EU_HOST, GLOBAL_HOST] if company.ats_region == "eu" else [GLOBAL_HOST, EU_HOST]
        return [f"{h}/v1/boards/{company.board_token}/jobs?content=true" for h in hosts]

    def parse(self, payload: Any) -> list[Vacancy]:
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("unexpected Greenhouse payload: no 'jobs' list")
        result = []
        for j in jobs:
            title = (j.get("title") or "").strip()
            if not title or j.get("id") is None or not j.get("absolute_url"):
                continue    # skip malformed items instead of failing the whole board
            location = ((j.get("location") or {}).get("name") or "").strip() or None
            departments = [d.get("name") for d in (j.get("departments") or []) if d.get("name")]
            result.append(Vacancy(
                external_id=str(j["id"]),
                title=title,
                url=j["absolute_url"],
                location=location,
                work_mode=guess_work_mode(location, title),
                department=departments[0] if departments else None,
                description=html_to_text(j.get("content")) or None,
                posted_at=parse_dt(j.get("first_published") or j.get("updated_at")),
            ))
        return result

from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, guess_work_mode, parse_dt

_MODES = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite"}


class AshbyAdapter(BaseAdapter):
    """https://api.ashbyhq.com/posting-api/job-board/{token}

    location = the primary location plus secondaryLocations, ';'-separated."""

    ats_type = "ashby"

    def candidate_urls(self, company: Company) -> list[str]:
        return [f"https://api.ashbyhq.com/posting-api/job-board/{company.board_token}"]

    def parse(self, payload: Any) -> list[Vacancy]:
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("unexpected Ashby payload: no 'jobs' list")
        result = []
        for j in jobs:
            title = (j.get("title") or "").strip()
            url = j.get("jobUrl") or j.get("applyUrl")
            if not title or not j.get("id") or not url:
                continue
            # the primary location and the extra ones (Kraken lists Cyprus only among the secondary locations)
            places = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []
                                            if isinstance(s, dict)]
            location = "; ".join(dict.fromkeys(p.strip() for p in places if isinstance(p, str) and p.strip())) or None
            mode = _MODES.get((j.get("workplaceType") or "").lower())
            if mode is None:
                mode = "remote" if j.get("isRemote") else guess_work_mode(location, title)
            description = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")) or None
            result.append(Vacancy(
                external_id=str(j["id"]), title=title, url=url, location=location,
                work_mode=mode, department=j.get("department") or j.get("team"),
                description=description, posted_at=parse_dt(j.get("publishedAt")),
            ))
        return result

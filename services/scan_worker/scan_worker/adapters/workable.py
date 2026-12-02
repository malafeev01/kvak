from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, guess_work_mode, join_locations, parse_dt,
                   validate_slug)


class WorkableAdapter(BaseAdapter):
    """https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true

    One response holds the whole board with descriptions. A job open in several locations
    comes back as several rows with the same shortcode: they are merged into one vacancy
    (locations sorted and joined) so the content hash stays stable between runs.
    The host is behind Cloudflare and may answer 429 to cloud IPs: that is retried later.
    """

    ats_type = "workable"

    def candidate_urls(self, company: Company) -> list[str]:
        token = validate_slug(company.board_token)
        return [f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true"]

    @staticmethod
    def _location(j: dict) -> str | None:
        parts = [(j.get(k) or "").strip() for k in ("city", "state", "country")]
        text = ", ".join(p for p in parts if p)
        if text:
            return text
        locs = j.get("locations") or []
        if locs and isinstance(locs[0], dict):
            parts = [(locs[0].get(k) or "").strip() for k in ("city", "region", "country")]
            return ", ".join(p for p in parts if p) or None
        return None

    def parse(self, payload: Any) -> list[Vacancy]:
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("unexpected Workable payload: no 'jobs' list")
        grouped: dict[str, dict] = {}
        for j in jobs:
            code = j.get("shortcode")
            title = (j.get("title") or "").strip()
            if not code or not title:
                continue
            entry = grouped.setdefault(str(code), {"job": j, "locations": []})
            entry["locations"].append(self._location(j))

        result = []
        for code, entry in grouped.items():
            j = entry["job"]
            url = j.get("url") or j.get("shortlink") or j.get("application_url")
            if not url:
                continue
            location = join_locations(entry["locations"])
            title = j["title"].strip()
            parts = [html_to_text(j.get(k)) for k in ("description", "requirements", "benefits")]
            result.append(Vacancy(
                external_id=code, title=title, url=url, location=location,
                work_mode="remote" if j.get("telecommuting") else guess_work_mode(location, title),
                department=j.get("department") or None,
                description="\n\n".join(p for p in parts if p) or None,
                posted_at=parse_dt(j.get("published_on") or j.get("created_at")),
            ))
        return result

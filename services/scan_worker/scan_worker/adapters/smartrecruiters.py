from __future__ import annotations

import re
from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, NotFound, get_json, guess_work_mode, map_limited,
                   parse_dt, validate_slug)

PAGE_SIZE = 100
MAX_PAGES = 50
_SECTIONS = ("jobDescription", "qualifications", "additionalInformation")   # companyDescription is boilerplate


class SmartRecruitersAdapter(BaseAdapter):
    """List:   https://api.smartrecruiters.com/v1/companies/{id}/postings?limit=100&offset=N
    Detail: https://api.smartrecruiters.com/v1/companies/{id}/postings/{postingId}   (jobAd.sections)

    board_token is the company identifier as in jobs.smartrecruiters.com/{identifier} (case-sensitive).
    The list is paginated and has no description, so every posting costs one extra request (N+1,
    capped concurrency). An unknown identifier answers 200 with zero results, not 404.
    """

    ats_type = "smartrecruiters"
    detail_concurrency = 5

    def candidate_urls(self, company: Company) -> list[str]:
        cid = validate_slug(company.board_token)
        return [f"https://api.smartrecruiters.com/v1/companies/{cid}/postings?limit={PAGE_SIZE}&offset=0"]

    def parse(self, payload: Any) -> list[Vacancy]:
        raise NotImplementedError("multi-request adapter: use fetch()")

    @staticmethod
    def _location(row: dict) -> str | None:
        loc = row.get("location") or {}
        if loc.get("fullLocation"):
            return str(loc["fullLocation"]).strip()
        parts = [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper() or None]
        return ", ".join(p for p in parts if p) or None

    def build(self, company_id: str, row: dict, detail: Any) -> Vacancy:
        detail = detail if isinstance(detail, dict) else {}
        sections = (detail.get("jobAd") or {}).get("sections") or {}
        parts = []
        for key in _SECTIONS:
            sec = sections.get(key) or {}
            text = html_to_text(sec.get("text"))
            if text:
                parts.append(f"{sec.get('title') or key}\n{text}")
        loc = row.get("location") or {}
        location = self._location(row)
        title = row["name"].strip()
        if loc.get("remote"):
            mode = "remote"
        elif loc.get("hybrid"):
            mode = "hybrid"
        else:
            mode = guess_work_mode(location, title)
        posting_id = str(row["id"])
        return Vacancy(
            external_id=posting_id, title=title,
            url=detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}",
            location=location, work_mode=mode,
            department=(row.get("department") or {}).get("label") or None,
            description="\n\n".join(parts) or None,
            posted_at=parse_dt(row.get("releasedDate") or detail.get("releasedDate")),
        )

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        cid = validate_slug(company.board_token)
        base = f"https://api.smartrecruiters.com/v1/companies/{cid}/postings"
        rows: list[dict] = []
        offset = 0
        for _ in range(MAX_PAGES):
            payload = await get_json(client, f"{base}?limit={PAGE_SIZE}&offset={offset}")
            content = payload.get("content") if isinstance(payload, dict) else None
            if not isinstance(content, list):
                raise AdapterError("unexpected SmartRecruiters payload: no 'content' list")
            rows.extend(r for r in content if r.get("name") and re.fullmatch(r"[A-Za-z0-9_-]+", str(r.get("id", ""))))
            offset += len(content)
            if not content or offset >= int(payload.get("totalFound") or 0):
                break
        else:
            raise AdapterError(f"more than {MAX_PAGES} pages")

        async def one(row: dict):
            try:
                detail = await get_json(client, f"{base}/{row['id']}")
            except NotFound:
                return None
            return self.build(cid, row, detail)

        built = await map_limited(one, rows, self.detail_concurrency)
        return [v for v in built if v is not None]

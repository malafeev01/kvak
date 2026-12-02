from __future__ import annotations

import re
from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, NotFound, get_json, guess_work_mode, host_from_token,
                   map_limited, parse_dt)


class BambooHRAdapter(BaseAdapter):
    """List:   https://{sub}.bamboohr.com/careers/list           (summaries only)
    Detail: https://{sub}.bamboohr.com/careers/{id}/detail     (description, posting date)

    It is the endpoint BambooHR's own careers widget calls: there is no documented REST API for
    postings, so the format may change without notice. One extra request per posting (N+1):
    concurrency is capped, and a posting that disappears between list and detail (404) is skipped.
    """

    ats_type = "bamboohr"
    detail_concurrency = 5

    def candidate_urls(self, company: Company) -> list[str]:
        host = host_from_token(company.board_token, "bamboohr.com", allow_custom_domain=False)
        return [f"https://{host}/careers/list"]

    def parse(self, payload: Any) -> list[Vacancy]:
        raise NotImplementedError("multi-request adapter: use fetch()")

    @staticmethod
    def parse_list(payload: Any) -> list[dict]:
        rows = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise AdapterError("unexpected BambooHR payload: no 'result' list")
        return [r for r in rows if re.fullmatch(r"\d+", str(r.get("id", ""))) and r.get("jobOpeningName")]

    @staticmethod
    def _location(row: dict, opening: dict) -> str | None:
        for src in (opening.get("location"), row.get("atsLocation"), row.get("location")):
            if isinstance(src, dict):
                parts = [(src.get(k) or "").strip() for k in ("city", "state", "province", "country", "addressCountry")]
                text = ", ".join(p for p in parts if p)
                if text:
                    return text
        return None

    def build(self, base_url: str, row: dict, detail: Any) -> Vacancy:
        result = detail.get("result") if isinstance(detail, dict) else None
        opening = (result or {}).get("jobOpening") or result or {}
        title = row["jobOpeningName"].strip()
        location = self._location(row, opening)
        mode = "remote" if row.get("isRemote") else guess_work_mode(location, title)
        return Vacancy(
            external_id=str(row["id"]), title=title, url=f"{base_url}/careers/{row['id']}",
            location=location, work_mode=mode, department=row.get("departmentLabel") or None,
            description=html_to_text(opening.get("description")) or None,
            posted_at=parse_dt(opening.get("datePosted")),
        )

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        list_url = self.candidate_urls(company)[0]
        base = list_url.rsplit("/careers/list", 1)[0]
        rows = self.parse_list(await get_json(client, list_url))

        async def one(row: dict):
            try:
                detail = await get_json(client, f"{base}/careers/{row['id']}/detail")
            except NotFound:
                return None             # closed between the two calls: the next run will notice
            return self.build(base, row, detail)

        built = await map_limited(one, rows, self.detail_concurrency)
        return [v for v in built if v is not None]

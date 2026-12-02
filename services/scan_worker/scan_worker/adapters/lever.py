from __future__ import annotations

from typing import Any

from kvak_common.models import WORK_MODES, Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, guess_work_mode, parse_dt

GLOBAL_HOST = "https://api.lever.co"
EU_HOST = "https://api.eu.lever.co"


class LeverAdapter(BaseAdapter):
    """https://api.lever.co/v0/postings/{slug}?mode=json  (EU boards: api.eu.lever.co)"""

    ats_type = "lever"

    def candidate_urls(self, company: Company) -> list[str]:
        hosts = [EU_HOST, GLOBAL_HOST] if company.ats_region == "eu" else [GLOBAL_HOST, EU_HOST]
        return [f"{h}/v0/postings/{company.board_token}?mode=json" for h in hosts]

    def parse(self, payload: Any) -> list[Vacancy]:
        if not isinstance(payload, list):
            raise AdapterError("unexpected Lever payload: list expected")
        result = []
        for p in payload:
            title = (p.get("text") or "").strip()
            if not title or not p.get("id") or not p.get("hostedUrl"):
                continue
            cats = p.get("categories") or {}
            location = (cats.get("location") or "").strip() or None
            wp = (p.get("workplaceType") or "").lower()
            mode = wp if wp in WORK_MODES else guess_work_mode(location, title)
            parts = [p.get("descriptionPlain") or html_to_text(p.get("description"))]
            for lst in p.get("lists") or []:
                parts.append(f'{lst.get("text", "")}\n{html_to_text(lst.get("content"))}')
            parts.append(p.get("additionalPlain") or html_to_text(p.get("additional")))
            description = "\n\n".join(x.strip() for x in parts if x and x.strip()) or None
            result.append(Vacancy(
                external_id=str(p["id"]), title=title, url=p["hostedUrl"],
                location=location, work_mode=mode,
                department=cats.get("team") or cats.get("department"),
                description=description, posted_at=parse_dt(p.get("createdAt")),
            ))
        return result

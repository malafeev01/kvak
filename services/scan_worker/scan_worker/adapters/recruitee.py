from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, guess_work_mode, host_from_token, parse_dt


class RecruiteeAdapter(BaseAdapter):
    """https://{company}.recruitee.com/api/offers/   (board_token: subdomain or custom career domain)

    NOTE: Recruitee announced that this endpoint will require an X-Careers-Sites-Token header
    from 10 Feb 2027 (a per-company token), after which unknown boards answer 401. The adapter then
    fails permanently with an explicit message. Their XML feed (/api/feeds/offers.xml) is not covered
    by the token and is the planned fallback.
    """

    ats_type = "recruitee"
    auth_hint = "Recruitee requires X-Careers-Sites-Token for this board (announced for 2027-02-10)"

    def candidate_urls(self, company: Company) -> list[str]:
        host = host_from_token(company.board_token, "recruitee.com")
        return [f"https://{host}/api/offers/"]

    def parse(self, payload: Any) -> list[Vacancy]:
        offers = payload.get("offers") if isinstance(payload, dict) else None
        if not isinstance(offers, list):
            raise AdapterError("unexpected Recruitee payload: no 'offers' list")
        result = []
        for o in offers:
            title = (o.get("title") or "").strip()
            url = o.get("careers_url")
            if not title or o.get("id") is None or not url:
                continue
            if o.get("status") not in (None, "published"):
                continue
            location = (o.get("location") or "").strip() or None
            if o.get("remote"):
                mode = "remote"
            elif o.get("hybrid"):
                mode = "hybrid"
            elif o.get("on_site"):
                mode = "onsite"
            else:
                mode = guess_work_mode(location, title)
            parts = [html_to_text(o.get("description")), html_to_text(o.get("requirements"))]
            result.append(Vacancy(
                external_id=str(o["id"]), title=title, url=url, location=location, work_mode=mode,
                department=o.get("department") or None,
                description="\n\n".join(p for p in parts if p) or None,
                posted_at=parse_dt(o.get("published_at") or o.get("created_at")),
            ))
        return result

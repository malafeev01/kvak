from __future__ import annotations

from typing import Any, Optional

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import (AdapterError, BaseAdapter, check_status, get_json, guess_work_mode, map_limited, parse_dt,
                   response_json, validate_slug)

PAGE = "Careers"            # the career page name every Zoho Recruit site starts with


class ZohoRecruitAdapter(BaseAdapter):
    """Zoho Recruit career sites: https://{token}.zohorecruit.{eu|com} (board_token: the subdomain;
    ats_region=eu for the EU data centre: the other one answers 403 ORG_NOT_FOUND).

    The career page widget (embed_jobs.js, also embedded on companies' own sites) reads
    /recruit/v2/public/Job_Openings?pagename=Careers&source=CareerSite: id, title, city, country, $url,
    no texts. Publish=false marks a filled position (the widget shows "Position filled"): skipped.
    /recruit/v2/public/Job_Openings/{id} (same query) adds Job_Description (HTML), Date_Opened and
    Job_Location_Options (Hybrid/Remote/...); a job that is gone answers 204 with no body.
    One request per company + one per open job.
    """

    ats_type = "zohorecruit"
    detail_concurrency = 3

    def base(self, company: Company) -> str:
        tld = "eu" if company.ats_region == "eu" else "com"
        return f"https://{validate_slug(company.board_token)}.zohorecruit.{tld}/recruit/v2/public/Job_Openings"

    def candidate_urls(self, company: Company) -> list[str]:
        return [f"{self.base(company)}?pagename={PAGE}&source=CareerSite"]

    @staticmethod
    def records(payload: Any) -> list[dict]:
        if not isinstance(payload, dict) or payload.get("code") != "success":
            raise AdapterError("unexpected Zoho Recruit payload: code is not 'success'")
        data = payload.get("data")
        if not isinstance(data, list):
            raise AdapterError("unexpected Zoho Recruit payload: no 'data' list")
        return [d for d in data if isinstance(d, dict)]

    def parse_list(self, payload: Any) -> list[dict]:
        """Open jobs of the list answer (ids are digits: they go into the detail URL)."""
        return [j for j in self.records(payload) if j.get("Publish") is not False and str(j.get("id") or "").isdigit()]

    def build(self, job: dict, detail: dict) -> Optional[Vacancy]:
        j = {**job, **detail}
        title = (j.get("Posting_Title") or j.get("Job_Opening_Name") or "").strip()
        url = job.get("$url") or ""
        if not title or not url.startswith("https://"):
            return None
        city, country = (j.get("City") or "").strip(), (j.get("Country") or "").strip()
        location = ", ".join(p for p in (city, country) if p) or None
        options = j.get("Job_Location_Options") if isinstance(j.get("Job_Location_Options"), list) else []
        mode = "remote" if j.get("Remote_Job") is True else guess_work_mode(" ".join(map(str, options)), location, title)
        return Vacancy(
            external_id=str(j["id"]), title=title, url=url, location=location, work_mode=mode,
            department=(j.get("Industry") or "").strip() or None,
            description=html_to_text(j.get("Job_Description")) or None, posted_at=parse_dt(j.get("Date_Opened")))

    def parse(self, payload: Any) -> list[Vacancy]:
        """The list answer alone (no descriptions)."""
        return [v for v in (self.build(j, {}) for j in self.parse_list(payload)) if v]

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        base = self.base(company)
        jobs = self.parse_list(await get_json(client, self.candidate_urls(company)[0]))

        async def one(job: dict) -> Optional[Vacancy]:
            url = f"{base}/{job['id']}?pagename={PAGE}&source=CareerSite"
            resp = await client.get(url)
            if resp.status_code in (204, 404):
                return None                 # closed between the two calls: the next run will notice
            check_status(resp, url)
            detail = self.records(response_json(resp, url))
            if not detail:
                return None
            return self.build(job, detail[0])

        return [v for v in await map_limited(one, jobs, self.detail_concurrency) if v is not None]

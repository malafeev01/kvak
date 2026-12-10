from __future__ import annotations

from typing import Any, Optional

from kvak_common.models import Company, Vacancy
from kvak_common.text import html_to_text

from .base import AdapterError, BaseAdapter, check_status, guess_work_mode, parse_dt, response_json, validate_slug

_MODES = {"remote": "remote", "hybrid": "hybrid", "on_site": "onsite", "onsite": "onsite"}
_NOT_A_PLACE = {"worldwide", "remote", "global", "anywhere"}
_SECTIONS = ("description", "responsibilities", "requirements", "benefits")


def _place(name: Optional[str], city: Optional[str], country: Optional[str]) -> Optional[str]:
    """'Limassol' + Cyprus -> 'Limassol, Cyprus'; 'Netherlands' and 'Worldwide' stay as they are."""
    name = (name or "").strip()
    country = (country or "").strip()
    if not name:
        return country or None
    if name.lower() in _NOT_A_PLACE or not country or country.lower() in name.lower():
        return name
    if city and city.strip().lower() == name.lower():
        return f"{name}, {country}"
    return name


class HiBobAdapter(BaseAdapter):
    """HiBob careers sites: https://{token}.careers.hibob.com (board_token: the subdomain).

    The careers app (an Angular page) reads GET /api/job-ad on the same host with the header
    `companyIdentifier: {token}`: every open job with its full text (description, responsibilities,
    requirements, benefits as HTML, with the section titles in sectionLabels), department, workspace
    type and postingLocations (what the page shows; the top-level site/country is used when it is empty).
    The job page is /jobs/{id}. One request per company.
    """

    ats_type = "hibob"

    def candidate_urls(self, company: Company) -> list[str]:
        return [f"https://{validate_slug(company.board_token)}.careers.hibob.com/api/job-ad"]

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        url = self.candidate_urls(company)[0]
        resp = await client.get(url, headers={"companyIdentifier": company.board_token})
        check_status(resp, url)
        return self.parse(response_json(resp, url), base=url.removesuffix("/api/job-ad"))

    def parse(self, payload: Any, base: str = "") -> list[Vacancy]:
        jobs = payload.get("jobAdDetails") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("unexpected HiBob payload: no 'jobAdDetails' list")
        result = []
        for j in jobs:
            if not isinstance(j, dict):
                continue
            title, ident = (j.get("title") or "").strip(), str(j.get("id") or "").strip()
            if not title or not ident:
                continue
            places = [_place(p.get("displayValue") or p.get("name"), p.get("city"), p.get("country"))
                      for p in j.get("postingLocations") or [] if isinstance(p, dict)]
            if not any(places) and not j.get("hideLocationInformation"):
                places = [_place(j.get("site"), j.get("site"), j.get("country"))]   # a site is a city or a country
            location = "; ".join(dict.fromkeys(p for p in places if p)) or None
            labels = j.get("sectionLabels") if isinstance(j.get("sectionLabels"), dict) else {}
            parts = []
            for key in _SECTIONS:
                text = html_to_text(j.get(key) or "")
                if text:
                    parts.append(f"{labels[key]}\n{text}" if labels.get(key) and key != "description" else text)
            result.append(Vacancy(
                external_id=ident, title=title, url=f"{base}/jobs/{ident}", location=location,
                work_mode=_MODES.get((j.get("workspaceTypeId") or "").lower()) or guess_work_mode(location, title),
                department=(j.get("department") or "").strip() or None,
                description="\n\n".join(parts) or None, posted_at=parse_dt(j.get("publishedAt"))))
        return result

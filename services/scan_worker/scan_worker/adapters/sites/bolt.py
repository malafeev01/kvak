from __future__ import annotations

import re

from kvak_common.models import Vacancy

from ..base import AdapterError, guess_work_mode, join_locations, parse_dt
from ..pages import json_values, next_flight_text, strip_flight_date
from .base import SiteScraper

BASE = "https://bolt.eu"
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class BoltSite(SiteScraper):
    """https://bolt.eu/en/careers/positions/   (Next.js app router)

    The HTML links only the first 20 roles, but the flight data carries the whole list as
    "parsedJobs": [{id, header: {roleTitle, parentTeamTitle, locations}, body: {description, jobPostedDate}}].
    The description there is a short summary; the full text is only on each role's page, which
    would cost ~200 extra requests per scan, so the summary is used.
    """

    key = "bolt"
    url = f"{BASE}/en/careers/positions/"

    def parse(self, html: str) -> list[Vacancy]:
        flight = next_flight_text(html)
        jobs = next((v for v in json_values(flight, "parsedJobs") if isinstance(v, list)), None)
        if jobs is None:
            raise AdapterError("Bolt: no 'parsedJobs' list in the page data (layout changed?)")
        result = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            ident = str(job.get("id") or "")
            header = job.get("header") or {}
            body = job.get("body") or {}
            title = (header.get("roleTitle") or "").strip()
            if not _UUID.match(ident) or not title:
                continue
            location = join_locations(
                ", ".join(p for p in (loc.get("city"), loc.get("country")) if p)
                for loc in header.get("locations") or [] if isinstance(loc, dict))
            result.append(Vacancy(
                external_id=ident, title=title,
                url=f"{BASE}/en/careers/positions/{ident}/",
                location=location, work_mode=guess_work_mode(location, title),
                department=(header.get("parentTeamTitle") or "").strip() or None,
                description=(body.get("description") or "").strip() or None,
                posted_at=parse_dt(strip_flight_date(body.get("jobPostedDate"))),
            ))
        return result

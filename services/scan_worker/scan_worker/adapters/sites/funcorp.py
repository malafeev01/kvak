from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from ..pages import nuxt_records, nuxt_state
from .base import SiteScraper

BASE = "https://funcorp.dev"


def _when(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class FunCorpSite(SiteScraper):
    """funcorp.dev (iFunny; office in Limassol), Nuxt with a Strapi CMS behind it.

    The home page's __NUXT_DATA__ holds the teams ({title, path, vacancies: [refs]}) and every open
    vacancy with its full text ({title, url, location, content}, plus published_at in the CMS copy),
    so one request is enough. The vacancy page is /vacancies/<url>; the url slug is the id, the team
    is the department. (/vacancies itself answers 404 to plain GET: the list lives on the home page.)
    """

    key = "funcorp"
    url = f"{BASE}/"

    def parse(self, html: str) -> list[Vacancy]:
        flat = nuxt_state(html)
        teams = nuxt_records(flat, {"title", "path", "vacancies"})
        if not teams:
            raise AdapterError("FunCorp: no teams in the home page data (layout changed?)")
        team_of: dict[int, str] = {}
        for team in teams:
            at = team["_refs"]["vacancies"]
            refs = flat[at] if isinstance(at, int) and 0 <= at < len(flat) else None
            for ref in refs if isinstance(refs, list) else []:
                team_of.setdefault(ref, team["title"])

        posted: dict[str, Optional[datetime]] = {}
        for row in nuxt_records(flat, {"title", "url", "published_at"}):
            if isinstance(row["url"], str):
                posted.setdefault(row["url"], _when(row["published_at"]))

        jobs: dict[str, Vacancy] = {}
        for row in nuxt_records(flat, {"title", "url", "location", "content"}):
            slug, title = row["url"], row["title"]
            if not isinstance(slug, str) or not slug.strip() or not isinstance(title, str) or not title.strip():
                continue
            team = team_of.get(row["_at"])
            if slug in jobs:                      # the same vacancy twice (team list and CMS copy): keep the team
                if team and not jobs[slug].department:
                    jobs[slug] = replace(jobs[slug], department=team)
                continue
            place = row["location"].strip() if isinstance(row["location"], str) and row["location"].strip() else None
            description = html_to_text(row["content"]) if isinstance(row["content"], str) else ""
            mode = guess_work_mode(place, title) or (None if place else guess_work_mode(description))
            jobs[slug] = Vacancy(
                external_id=slug, title=" ".join(title.split()), url=f"{BASE}/vacancies/{slug}",
                location=place, work_mode=mode,
                department=team, description=description or None, posted_at=posted.get(slug))
        return list(jobs.values())

from __future__ import annotations

import html as htmllib
import re

from kvak_common.models import Vacancy

from ..base import AdapterError, guess_work_mode, join_locations, map_limited
from ..pages import elements, get_html
from .base import SiteScraper

BASE = "https://jobs.g5.com"
_CITY = re.compile(r"<li class=\"city\" id=\"[a-z_]+\"><a href=\"/([a-z_]+)\">")
_LINK = re.compile(r"class=\"position_link\"\s+href=\"/([a-z_]+)/([a-z_]+)/(\d+)\"")
_NAME = re.compile(r"<span class=\"position_name\">(.*?)</span>", re.S)
_GEO = re.compile(r"<span class=\"geotag\">(.*?)</span>\s*</div>", re.S)
_SHORT = re.compile(r"class=\"descr_short\"\s+data-text=\"([^\"]*)\"")
_CATEGORY = re.compile(r"name=\"shuffle-filter\" value=\"([a-z_]+)\">\s*<span>\s*([^<]+?)\s*<")


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ").split())


class G5Site(SiteScraper):
    """jobs.g5.com (G5 Games), server-rendered, one page per location.

    The home page links the locations (<li class="city">: remote, cyprus, georgia, ...); each location
    page lists <li class="position_item"> with link /{location}/{category}/{id}, title, geotag and a
    short summary; a location with nothing open (e.g. /freelancers) shows <section class="no_vacancies">.
    The same job appears on every location it is open in, so jobs are merged by id and their
    locations joined. The summary (requirements digest) is used as description: the full
    text is on each job page, which would add one request per job.
    """

    key = "g5"
    url = f"{BASE}/"

    def parse_cities(self, html: str) -> list[str]:
        cities = list(dict.fromkeys(_CITY.findall(html)))
        if not cities:
            raise AdapterError("G5: no locations on jobs.g5.com (layout changed?)")
        return cities

    def parse_city(self, html: str) -> list[dict]:
        if "vacancies_list" not in html:
            if 'class="no_vacancies"' in html:   # a location with nothing open (e.g. /freelancers)
                return []
            raise AdapterError("G5: location page has no vacancies list (layout changed?)")
        labels = dict(_CATEGORY.findall(html))
        rows = []
        for card in elements(html, "position_item", tag="li"):
            link, name = _LINK.search(card), _NAME.search(card)
            if not link or not name or not _text(name.group(1)):
                continue
            geo, short = _GEO.search(card), _SHORT.search(card)
            city, category, ident = link.groups()
            rows.append({"id": ident, "title": _text(name.group(1)), "path": f"/{city}/{category}/{ident}",
                         "place": _text(geo.group(1)) if geo else city.title(),
                         "department": labels.get(category) or category.replace("_", " ").title(),
                         "summary": htmllib.unescape(short.group(1)).strip() if short else None})
        return rows

    def merge(self, pages: list[list[dict]]) -> list[Vacancy]:
        by_id: dict[str, dict] = {}
        places: dict[str, list[str]] = {}
        for rows in pages:
            for row in rows:
                by_id.setdefault(row["id"], row)          # first location page wins for url/summary
                places.setdefault(row["id"], []).append(row["place"])
        result = []
        for ident, row in by_id.items():
            location = join_locations(places[ident])
            result.append(Vacancy(
                external_id=ident, title=row["title"], url=f"{BASE}{row['path']}",
                location=location, work_mode=guess_work_mode(location, row["title"]),
                department=row["department"], description=row["summary"] or None,
            ))
        return result

    async def fetch(self, client) -> list[Vacancy]:
        cities = self.parse_cities(await get_html(client, self.url))

        async def city_page(city: str) -> list[dict]:
            return self.parse_city(await get_html(client, f"{BASE}/{city}"))

        return self.merge(await map_limited(city_page, cities, self.detail_concurrency))

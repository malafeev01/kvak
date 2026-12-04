from __future__ import annotations

import html as htmllib
import re
from datetime import datetime, timezone

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from .base import SiteScraper

BASE = "https://www-eu.albourne.com"
APPLY = "https://albournepartners.my.salesforce-sites.com/recruit/fRecruit__ApplyJob?vacancyNo="
_BOX = re.compile(r'(?=<div aria-label="[^"]*" class="job-container-box)')
_TITLE = re.compile(r'<div aria-label="([^"]*)" class="job-container-box')
_OFFICE = re.compile(r'<img src="([^"]*)"[^>]*?alt="[^"]*office country flag" title="([^"]*)"')
_FLAG = re.compile(r"flags/new-flags/([a-z]{2})\.svg$")   # some offices show the company logo instead
_TAG = re.compile(r'<div class="tags[^"]*">\s*(.*?)\s*</div>', re.S)
_VACANCY = re.compile(r"vacancyNo=(VN\d{1,10})\b")
_TOOLTIP = re.compile(r'<span class="bootstrap-tooltip[^"]*"[^>]*\btitle="([^"]*)"')
_CREATED = re.compile(r"Created:\s*(\d{1,2} [A-Z][a-z]{2} \d{4})")
_COUNTRIES = {"cy": "Cyprus", "gb": "United Kingdom", "gr": "Greece", "us": "United States", "ca": "Canada",
              "hk": "Hong Kong", "jp": "Japan", "au": "Australia", "sg": "Singapore"}


class AlbourneSite(SiteScraper):
    """Albourne Partners (investment advisory; offices in Nicosia, Athens, London, …), server-rendered.

    /albourne/workwithus lists <div class="job-container-box" aria-label="<title>"> with the office
    flag (title = office city, file name = country code), a department tag, a "View Job" link to the
    Salesforce application page (vacancyNo=VN…, the id) and an info tooltip: the start of the
    description and "Created: 03 Dec 2026". The full text is only on the Salesforce page, so the
    tooltip summary is the description (no extra requests).
    """

    key = "albourne"
    url = f"{BASE}/albourne/workwithus"

    def parse(self, html: str) -> list[Vacancy]:
        if "job-container-box" not in html:
            if "empty-job-listings" in html:   # the list container is there, with no positions in it
                return []
            raise AdapterError("Albourne: no job list on /workwithus (layout changed?)")
        jobs: dict[str, Vacancy] = {}
        for box in _BOX.split(html)[1:]:
            title, vacancy = _TITLE.match(box), _VACANCY.search(box)
            if not title or not vacancy:
                continue
            name = " ".join(htmllib.unescape(title.group(1)).split())
            office = _OFFICE.search(box)
            location = None
            if office:
                flag = _FLAG.search(office.group(1))
                country = _COUNTRIES.get(flag.group(1), flag.group(1).upper()) if flag else None
                city = htmllib.unescape(office.group(2)).strip()
                location = ", ".join(x for x in (city, country) if x and not (x == country and x in city)) or None
            tag = _TAG.search(box)
            tooltip = _TOOLTIP.search(box)
            summary, posted = None, None
            if tooltip:
                raw = htmllib.unescape(tooltip.group(1))
                created = _CREATED.search(raw)
                if created:
                    posted = datetime.strptime(created.group(1), "%d %b %Y").replace(tzinfo=timezone.utc)
                lines = [ln for ln in html_to_text(raw).splitlines()
                         if not ln.startswith(("Closing Date:", "Created:"))]
                summary = "\n".join(lines).strip() or None
            jobs.setdefault(vacancy.group(1), Vacancy(
                external_id=vacancy.group(1), title=name, url=APPLY + vacancy.group(1), location=location,
                department=" ".join(htmllib.unescape(tag.group(1)).split()) if tag else None,
                work_mode=guess_work_mode(name), description=summary, posted_at=posted))
        return list(jobs.values())

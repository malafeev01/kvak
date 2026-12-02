from __future__ import annotations

import html as htmllib
import re
from typing import Optional

from kvak_common.models import Vacancy
from kvak_common.text import html_to_text

from ..base import AdapterError, guess_work_mode
from ..pages import get_html, inner_html
from .base import SiteScraper

BASE = "https://careers.spotware.com"
_CARD = re.compile(r"<article\b[^>]*\bwire:key=\"vacancy-\d+\"[^>]*>(.*?)</article>", re.S)
_TITLE = re.compile(r"<h3\b[^>]*>\s*<a\s+href=\"https://careers\.spotware\.com/jobs/(\d+)\"[^>]*>(.*?)</a>", re.S)
_TEAM = re.compile(r"<span>(.*?)</span>", re.S)
_LIST_MARKER = 'wire:click="clearFilters"'     # the list's filter bar: present even when there are no roles


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


class SpotwareSite(SiteScraper):
    """careers.spotware.com (Spotware Systems, cTrader), server-rendered Laravel/Livewire.

    /jobs lists every role as <article wire:key="vacancy-N"> with title, link /jobs/{id} and team.
    The description is on the role page, in <div class="... prose ...">: one extra request per role (~10).
    Location is only in the text (almost always Limassol).
    """

    key = "spotware"
    url = f"{BASE}/jobs"

    def parse_list(self, html: str) -> list[dict]:
        if _LIST_MARKER not in html:
            raise AdapterError("Spotware: /jobs has no job list component (layout changed?)")
        rows = []
        for card in _CARD.findall(html):
            m = _TITLE.search(card)
            if not m or not _text(m.group(2)):
                continue
            team = _TEAM.search(card[m.end():])
            rows.append({"id": m.group(1), "title": _text(m.group(2)),
                         "team": _text(team.group(1)) if team else None})
        if not rows and re.search(r"careers\.spotware\.com/jobs/\d+", html):
            raise AdapterError("Spotware: job links present but no card could be parsed (layout changed?)")
        return rows

    def build(self, row: dict, html: str) -> Vacancy:
        description = inner_html(html, "prose")
        if description is None:
            raise AdapterError(f"Spotware: no description block on job {row['id']} (layout changed?)")
        return Vacancy(
            external_id=row["id"], title=row["title"], url=f"{BASE}/jobs/{row['id']}",
            work_mode=guess_work_mode(row["title"]), department=row["team"] or None,
            description=html_to_text(description) or None,
        )

    async def fetch(self, client) -> list[Vacancy]:
        rows = self.parse_list(await get_html(client, self.url))

        async def one(row: dict) -> Optional[Vacancy]:
            return self.build(row, await get_html(client, f"{BASE}/jobs/{row['id']}"))

        return await self.details(one, rows)

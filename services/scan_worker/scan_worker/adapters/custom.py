from __future__ import annotations

from typing import Any

from kvak_common.models import Company, Vacancy

from .base import BaseAdapter, PermanentAdapterError
from .sites import SITES, SiteScraper


class CustomSiteAdapter(BaseAdapter):
    """Companies with their own career page instead of an ATS.

    board_token names a scraper in adapters/sites (e.g. 'bolt'); every scraper knows its own URL.
    """

    ats_type = "custom"

    def site(self, company: Company) -> SiteScraper:
        site = SITES.get(company.board_token)
        if site is None:
            raise PermanentAdapterError(
                f"no scraper for site {company.board_token!r}; known: {', '.join(sorted(SITES))}")
        return site

    def candidate_urls(self, company: Company) -> list[str]:
        return [self.site(company).url]

    def parse(self, payload: Any) -> list[Vacancy]:
        raise NotImplementedError("custom sites parse HTML: use fetch()")

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        return await self.site(company).fetch(client)

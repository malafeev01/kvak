from __future__ import annotations

from typing import Awaitable, Callable, Optional, Sequence, TypeVar

from kvak_common.models import Vacancy

from ..base import NotFound, map_limited
from ..pages import get_html

T = TypeVar("T")


class SiteScraper:
    """One company's own career page.

    The host is fixed in code (never taken from the database), so a board_token cannot point the
    worker at an arbitrary URL. Single-page sites set `url` and implement the pure parse(html);
    sites with pagination or detail pages override fetch().
    """

    key: str = ""        # board_token value in the companies table
    url: str = ""        # page with the job list
    detail_concurrency = 3

    def parse(self, html: str) -> list[Vacancy]:
        raise NotImplementedError

    async def fetch(self, client) -> list[Vacancy]:
        return self.parse(await get_html(client, self.url))

    async def details(self, func: Callable[[T], Awaitable[Optional[Vacancy]]], items: Sequence[T]) -> list[Vacancy]:
        """Run one detail request per item (capped concurrency). A posting that disappeared between the
        list and its page (404) is skipped; any other error fails the scan, so no vacancy loses its
        description and turns into a fake new version."""
        async def one(item: T) -> Optional[Vacancy]:
            try:
                return await func(item)
            except NotFound:
                return None

        return [v for v in await map_limited(one, items, self.detail_concurrency) if v is not None]

"""Adapter contract and shared helpers.

Single-request ATS (Greenhouse, Lever, Ashby, Workable, Recruitee) implement:
  candidate_urls(company)  pure: which URLs to try
  parse(payload)           pure: ATS JSON -> list[Vacancy]
and inherit fetch().

Multi-request ATS (Teamtailor: pagination; BambooHR, SmartRecruiters: pagination + a detail call
per posting) override fetch() and keep the parsing in pure methods that are unit-tested on fixtures.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional, Sequence, TypeVar

from kvak_common.models import Company, Vacancy

T = TypeVar("T")
R = TypeVar("R")


class AdapterError(Exception):
    """Temporary or unexpected problem: worth retrying."""


class PermanentAdapterError(AdapterError):
    """Retrying will not help (unknown board, unsupported ATS, auth required, bad token)."""


class NotFound(PermanentAdapterError):
    pass


class RateLimited(AdapterError):
    """HTTP 429. Retryable: the retry queue delays the message."""


# --------------------------------------------------------------------------- validation
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_HOST = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")


def validate_slug(token: Any) -> str:
    """For tokens used as a URL path segment (Workable, SmartRecruiters, ...)."""
    if not isinstance(token, str) or not _SLUG.match(token):
        raise PermanentAdapterError(f"invalid board token: {token!r}")
    return token


def host_from_token(token: Any, suffix: str, *, allow_custom_domain: bool = True) -> str:
    """'acme' -> 'acme.<suffix>'; 'careers.acme.com' -> used as is (custom domain).

    Tokens end up in a host name, where '/', '@', ':', '?' or '#' would silently retarget the
    request to another server (SSRF), so anything but plain DNS labels is rejected.
    """
    if not isinstance(token, str) or not token:
        raise PermanentAdapterError(f"invalid board token: {token!r}")
    if "." in token:
        if not allow_custom_domain or not _HOST.match(token):
            raise PermanentAdapterError(f"invalid board host: {token!r}")
        return token.lower()
    if not _LABEL.match(token):
        raise PermanentAdapterError(f"invalid board token: {token!r}")
    return f"{token.lower()}.{suffix}"


# --------------------------------------------------------------------------- small helpers
def guess_work_mode(*texts: Optional[str]) -> Optional[str]:
    t = " ".join(x for x in texts if x).lower()
    if "hybrid" in t:
        return "hybrid"
    if "remote" in t:
        return "remote"
    if "on-site" in t or "onsite" in t or "on site" in t:
        return "onsite"
    return None


def parse_dt(value: Any) -> Optional[datetime]:
    """ISO-8601 (also '2026-10-28 13:21:58 UTC'), date-only, or epoch milliseconds -> aware datetime."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        s = str(value).strip().replace("Z", "+00:00")
        if s.endswith(" UTC"):
            s = s[:-4] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def join_locations(values: Iterable[Optional[str]]) -> Optional[str]:
    """Deterministic multi-location string (sorted, unique), so the content hash is stable."""
    uniq = sorted({v.strip() for v in values if v and v.strip()})
    return "; ".join(uniq) or None


async def map_limited(func: Callable[[T], Awaitable[R]], items: Sequence[T], limit: int = 5) -> list[R]:
    """asyncio.gather with a concurrency cap; keeps the input order; first error propagates."""
    sem = asyncio.Semaphore(limit)

    async def run(item: T) -> R:
        async with sem:
            return await func(item)

    return list(await asyncio.gather(*(run(i) for i in items)))


def check_status(resp, url: str, hint: str = "") -> None:
    """Status handling shared by all adapters: 404 / 429 / auth errors / other HTTP errors."""
    code = resp.status_code
    if code == 404:
        raise NotFound(f"404 for {url}")
    if code == 429:
        raise RateLimited(f"429 (rate limited) for {url}")
    if code in (401, 403):
        raise PermanentAdapterError(f"HTTP {code} for {url}" + (f": {hint}" if hint else ""))
    resp.raise_for_status()


def response_json(resp, url: str) -> Any:
    try:
        return resp.json()
    except ValueError as e:
        raise AdapterError(f"response from {url} is not JSON") from e


async def get_json(client, url: str, *, hint: str = "") -> Any:
    """GET + status handling shared by all adapters."""
    resp = await client.get(url)
    check_status(resp, url, hint)
    return response_json(resp, url)


async def post_json(client, url: str, body: Any, *, hint: str = "") -> Any:
    """POST a JSON body, for read-only endpoints that the site's own front end calls with POST."""
    resp = await client.post(url, json=body)
    check_status(resp, url, hint)
    return response_json(resp, url)


# --------------------------------------------------------------------------- base class
class BaseAdapter:
    ats_type: str = ""
    auth_hint: str = ""

    def candidate_urls(self, company: Company) -> list[str]:
        raise NotImplementedError

    def parse(self, payload: Any) -> list[Vacancy]:
        raise NotImplementedError

    async def fetch(self, client, company: Company) -> list[Vacancy]:
        """Try candidate URLs; only 404 moves on to the next one (e.g. EU vs global host)."""
        not_found: Optional[NotFound] = None
        for url in self.candidate_urls(company):
            try:
                payload = await get_json(client, url, hint=self.auth_hint)
            except NotFound as e:
                not_found = e
                continue
            return self.parse(payload)
        raise not_found or NotFound("no candidate urls")

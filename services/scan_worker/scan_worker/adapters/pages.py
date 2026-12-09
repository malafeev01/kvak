"""Helpers for scraping companies' own career pages (plain GET, server-rendered HTML).

Most modern career sites ship their job list as data inside the HTML, so a scraper rarely has to
parse markup. Look for, in this order:
  json_ld(html)            schema.org JobPosting blocks (made for Google Jobs, the most stable format)
  next_data(html)          Next.js pages router: <script id="__NEXT_DATA__">{...}</script>
  next_flight_text(html)   Next.js app router: self.__next_f.push([1,"..."]) chunks, joined into one text
  json_values(text, key)   every JSON value that follows "key": in a text (for flight data, inline JS state)
Server-rendered markup without data:
  elements(html, cls)      outer HTML of every element with that CSS class (nesting-aware), e.g. job cards
  inner_html(html, cls)    inner HTML of the first such element, e.g. the description block of a job page

Pure functions, stdlib only; tested on fixtures.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator

from .base import AdapterError, PermanentAdapterError, check_status


class BlockedByBotProtection(PermanentAdapterError):
    """The site answers with a JavaScript challenge (Cloudflare and the like).

    Plain GET cannot pass it, and retrying does not help, so the scan gives up at once.
    """


_DECODER = json.JSONDecoder()


def is_bot_challenge(status: int, headers: Any, body: str) -> bool:
    if (headers.get("cf-mitigated") or "").lower() == "challenge":
        return True
    if status in (403, 429, 503):
        return "/cdn-cgi/challenge-platform/" in body or "_cf_chl_opt" in body
    return False


async def get_html(client, url: str) -> str:
    """GET a page; same status handling as get_json(), plus bot-challenge detection."""
    resp = await client.get(url)
    code = resp.status_code
    body = resp.text or ""
    if is_bot_challenge(code, resp.headers, body):
        raise BlockedByBotProtection(f"{url} answers with a JavaScript bot challenge (HTTP {code}); "
                                     "it cannot be scraped with plain GET")
    check_status(resp, url)
    return body


# --------------------------------------------------------------------------- extractors
_SCRIPT = r"<script\b[^>]*?{attr}[^>]*>(.*?)</script>"
_JSON_LD = re.compile(_SCRIPT.format(attr=r"type=[\"']application/ld\+json[\"']"), re.S | re.I)
_NEXT_DATA = re.compile(_SCRIPT.format(attr=r"id=[\"']__NEXT_DATA__[\"']"), re.S | re.I)
_NUXT_DATA = re.compile(_SCRIPT.format(attr=r"id=[\"']__NUXT_DATA__[\"']"), re.S | re.I)
_NEXT_FLIGHT = re.compile(r"self\.__next_f\.push\(\[1,(\"(?:[^\"\\]|\\.)*\")\]\)", re.S)


def json_ld(html: str, type_: str | None = None) -> list[dict]:
    """All JSON-LD objects in the page (lists and @graph flattened); optionally only one @type."""
    found: list[dict] = []

    def add(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                add(n)
        elif isinstance(node, dict):
            if "@graph" in node:
                add(node["@graph"])
            else:
                found.append(node)

    for raw in _JSON_LD.findall(html):
        try:
            add(json.loads(raw.strip()))
        except ValueError:
            continue                    # one broken block must not hide the others
    if type_ is None:
        return found
    return [n for n in found if type_ in (n.get("@type") if isinstance(n.get("@type"), list) else [n.get("@type")])]


def next_data(html: str) -> dict:
    m = _NEXT_DATA.search(html)
    if not m:
        raise AdapterError("no __NEXT_DATA__ on the page (layout changed?)")
    try:
        return json.loads(m.group(1))
    except ValueError as e:
        raise AdapterError("__NEXT_DATA__ is not valid JSON") from e


def nuxt_state(html: str) -> list:
    """Nuxt 3 state (__NUXT_DATA__): one flat JSON array in which objects and lists hold indexes into the
    array. Empty when the page has none or it is broken: callers decide whether that is an error."""
    m = _NUXT_DATA.search(html)
    if not m:
        return []
    try:
        flat = json.loads(m.group(1))
    except ValueError:
        return []
    return flat if isinstance(flat, list) else []


def nuxt_scalar(flat: list, ref: Any) -> Any:
    """The scalar an index points to (None for objects, lists and bad indexes)."""
    if isinstance(ref, int) and not isinstance(ref, bool) and 0 <= ref < len(flat):
        value = flat[ref]
        return value if not isinstance(value, (list, dict)) else None
    return None


def nuxt_records(flat: list, required: set[str]) -> list[dict]:
    """Every object in a Nuxt state that has all `required` keys, with its scalar fields resolved;
    the raw indexes stay under "_refs" (to follow lists of other objects) and the object's own index under "_at"."""
    return [{**{k: nuxt_scalar(flat, ref) for k, ref in item.items()}, "_refs": item, "_at": at}
            for at, item in enumerate(flat) if isinstance(item, dict) and required <= item.keys()]


def next_flight_text(html: str) -> str:
    """Join Next.js app-router flight chunks. Data may be split across chunks at any point."""
    parts = []
    for literal in _NEXT_FLIGHT.findall(html):
        try:
            parts.append(json.loads(literal))
        except ValueError as e:
            raise AdapterError("cannot decode a Next.js flight chunk") from e
    if not parts:
        raise AdapterError("no Next.js flight data on the page (layout changed?)")
    return "".join(parts)


def json_values(text: str, key: str) -> Iterator[Any]:
    """Yield every JSON value that follows '"key":' in text (skips spots that do not decode)."""
    needle = json.dumps(key) + ":"
    pos = text.find(needle)
    while pos != -1:
        try:
            value, _ = _DECODER.raw_decode(text, pos + len(needle))
        except ValueError:
            pass
        else:
            yield value
        pos = text.find(needle, pos + 1)


def strip_flight_date(value: Any) -> Any:
    """Next.js flight encodes dates as '$D2026-09-25T00:00:00.000Z'."""
    if isinstance(value, str) and value.startswith("$D"):
        return value[2:]
    return value


# --------------------------------------------------------------------------- markup
_ATTRS = r"""(?:[^>"']|"[^"]*"|'[^']*')*?"""      # attribute values may contain '>' (Alpine.js, Vue)
_TAG = re.compile(rf"<(/?)([a-zA-Z][a-zA-Z0-9-]*)\b{_ATTRS}(/?)>")


def _class_start(cls: str, tag: str) -> re.Pattern:
    return re.compile(rf"<{tag}\b{_ATTRS}\sclass=([\"'])(?:[^\"']*\s)?{re.escape(cls)}(?:\s[^\"']*)?\1{_ATTRS}>", re.I)


def _element_end(html: str, tag: str, start: int) -> tuple[int, int]:
    """(inner_end, outer_end) of the element whose start tag ends at `start`; counts nested same-name tags."""
    depth = 1
    for m in _TAG.finditer(html, start):
        if m.group(2).lower() != tag or m.group(3):
            continue
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.start(), m.end()
    raise AdapterError(f"unclosed <{tag}> element (layout changed?)")


def elements(html: str, cls: str, tag: str = "div") -> list[str]:
    """Outer HTML of every <tag class="... cls ..."> (not nested in a previous match)."""
    found, pos, start_re = [], 0, _class_start(cls, tag)
    while (m := start_re.search(html, pos)):
        _, outer_end = _element_end(html, tag.lower(), m.end())
        found.append(html[m.start():outer_end])
        pos = outer_end
    return found


def inner_html(html: str, cls: str, tag: str = "div") -> str | None:
    m = _class_start(cls, tag).search(html)
    if not m:
        return None
    inner_end, _ = _element_end(html, tag.lower(), m.end())
    return html[m.end():inner_end]
